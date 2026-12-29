# SPDX-License-Identifier: Apache-2.0
"""V5–V7, ADRs 0001/0002/0004: top pins, uninterrupted raster, invalid front."""

import csv
from pathlib import Path
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

import rgbi
from display_bus import CONTROL, IDLE, RAM_B, Controller, DisplayBus, Frame
from test import (GATES, KEY, PERIOD_PS, PIXEL_HZ, REFRESH, change, check_picture,
                  symbols)
from test_flash import check_edges


FOLDER = Path('sim_build') / ('gl' if GATES else 'rtl')


class Writer:
    """Times are pixel edges from the first (0,0) after the BEGIN hold."""

    def __init__(self, dut, log):
        self.dut = dut
        self.bus = DisplayBus(dut)
        self.bus.a.mode = self.bus.b.mode = 'qpi'
        self.bus.source = 'graphics'  # physical front A is invalid
        self.log = csv.writer(log)
        self.log.writerow(('trial', 'qualified_T', 'issue_T', 'retired_T', 'delay_T',
                           'line_y', 'chip', 'opcode', 'address', 'data', 'clocks'))
        self.trial = 0
        self.delays = []
        self.clock = Clock(dut.clk, PERIOD_PS, unit='ps', impl='gpi')
        self.clock.start(start_high=False)

    async def reset(self, initial=0):
        dut = self.dut
        dut.check_hex.value = 0
        dut.ena.value = 1
        dut.rst_n.value = 0
        dut.ui_in.value = initial
        for _ in range(3):
            row = await self.bus.tick()
            assert (row.vga, row.out, row.oe) == (0x88, IDLE, CONTROL)
        await FallingEdge(dut.clk)
        dut.rst_n.value = 1
        await Timer(1, unit='ns')
        dut.check_hex.value = 1

    async def begin(self):
        dut = self.dut
        await self.reset()
        await check_picture(dut, 0, *symbols(*KEY, 0x90))
        await check_picture(dut, None)  # black, idle; BEGIN held >20 ms
        self.mark_origin()

    def mark_origin(self):
        # Recovery may take more refreshes than an ordinary BEGIN.
        self.origin = int(self.dut.hex_clocks.value)
        assert self.origin % REFRESH == 0
        self.pos = 0
        self.trial += 1

    async def idle(self, end, *events):
        # Drive before E, consume at E+5. The falling-edge pin checker covers
        # every intervening pixel, including opportunities with no transfer.
        changes = [change(edge - 5 - self.pos, level) for edge, level in events]
        await check_picture(self.dut, None, *changes, clocks=end - self.pos)
        self.pos = end

    async def write(self, address, value, qualified, *, interrupt=None, reset_x=None):
        """Expect a write at the first strictly later x652. Optional (x, token)
        qualifies in the issue line; reset_x instead truncates the transaction.
        """
        dut, bus = self.dut, self.bus
        line = (qualified + 800 - 652) // 800
        issue = line * 800 + 652
        events = [(qualified - 52, 0xA0 | (value >> 4)), (qualified, 0xB0 | (value & 15))]
        if interrupt and interrupt[0] - 5 < 652:
            events.append((line * 800 + interrupt[0], interrupt[1]))
        await self.idle(issue, *events)

        # F1.2: 2 opcode + 6 address + 0 dummy + 2 data. Compare the
        # transmitter waveform AND decode independently from resolved pins.
        payload = b'\x38' + address.to_bytes(3, 'big') + bytes([value])
        levels, _, _ = Controller.waveform(RAM_B, payload, quad=True)
        assert len(levels) == 24
        levels.append((IDLE, CONTROL))
        before = len(bus.retired)
        dut.checking_write.value = 1
        for x, expected in enumerate(levels, 652):
            if interrupt and x == interrupt[0] - 5:
                dut.ui_in.value = interrupt[1]
            if reset_x == x:
                dut.rst_n.value = 0
            row = await bus.tick()
            if reset_x == x:
                assert (row.vga, row.out, row.oe) == (0x88, IDLE, CONTROL)
                assert len(bus.retired) == len(bus.frames) == before
                await FallingEdge(dut.clk)
                dut.checking_write.value = 0
                return
            assert (row.out, row.oe) == expected, (line, x, row, expected)
            assert len(bus.retired) == len(bus.frames) == before + (x == 676)
            await FallingEdge(dut.clk)
            await Timer(1, unit='ns')  # past the VGA monitor, before next E
        dut.checking_write.value = 0
        assert not dut.first_error.value, (line, dut.failed_pins.value)
        self.pos = issue + len(levels)
        frame = bus.frames[-1]
        assert frame == Frame(RAM_B, 0x38, address, 10)
        assert bus.retired[-1] == (RAM_B, address, value)
        # Measure CE# release against the independent testbench pixel count.
        retired = int(dut.hex_clocks.value) - self.origin - 1
        assert retired == self.pos - 1
        delay = retired - qualified
        self.delays.append(delay)
        self.log.writerow((self.trial, qualified, issue, retired, delay, line % 525,
                           f'{frame.chip:02X}', f'{frame.opcode:02X}', f'{frame.address:06X}',
                           f'{bus.retired[-1][2]:02X}', frame.clocks))
        return delay


def check_budget(dut, delays):
    # F3.2/F4.4: conditional on <1T spread and the 7T settled-pin model.
    # The hold is at B's pins, not nominal OUT spacing at A. Derive the
    # limiting slow-B frequency instead of assuming a board tolerance.
    assert (min(delays), max(delays)) == (25, 824)
    worst = max(delays) + 7
    assert worst * 1_000_000 <= 40 * PIXEL_HZ
    assert worst * 1_000_000 <= 40 * 21_000_350  # F4.4 all-symbol dwell floor
    dut._log.info('service %d..%dT; settled pins <=%dT = %.6f us nominal; '
                  '40 us requires B >= %d Hz before further uncertainty',
                  min(delays), max(delays), worst, worst * 1e6 / PIXEL_HZ, worst * 25_000)


@cocotb.test()
async def test_back_service(dut):
    """Cutoff, every opportunity, locked transactions and replacement."""
    with (FOLDER / 'back_service.csv').open('w', newline='') as log:
        w = Writer(dut, log)
        for x, delay in ((651, 25), (652, 824), (653, 823)):
            await w.begin()
            assert await w.write(0, 0x1B, x) == delay
            await w.write(1, 0x1B, x + 1600)  # A1 BB A1 BB
        check_budget(dut, w.delays)

        # Deliberately faster than software: exercise consecutive opportunities,
        # including blanking, with a fresh pair only after the prior retirement.
        await w.begin()
        edges = cocotb.start_soon(check_edges(dut))
        for y in range(525):
            await w.write(128 * (y // 80) + y % 80, y & 255, y * 800 + 620)
        await w.idle(REFRESH)
        edges.cancel()

        # Deliberately early BEGIN, EXIT or busy An. A pre-issue abort/fault
        # leaves CE# high; after issue it cannot alter even one address/data bit.
        for x in (651, 652, 653):
            for token in (0x90, 0x00, 0xAF):
                await w.begin()
                await w.write(0, 0x12, 300)
                if x <= 652:
                    await w.idle(2400, (1948, 0xA5), (2000, 0xBA), (1600 + x, token))
                else:
                    await w.write(1, 0x5A, 2000, interrupt=(x, token))
                # No replay, including a fresh complete pair in fault lock.
                await w.idle(5000, (3400, 0xA6), (3460, 0xB7))
                if token == 0:
                    await w.idle(REFRESH)
                    await check_picture(dut, 0)  # EXIT -> extended hex
                else:
                    recover = [(5500, 0x90)] if token == 0xAF else []
                    await w.idle(2 * REFRESH, *recover)
                    await w.write(0, 0xDE, 2 * REFRESH + 200)

        # Old busy is still true on retirement. At 677 an ordinary high tag
        # is legal again. These timings intentionally violate the Bn hold.
        for x in (675, 676, 677):
            await w.begin()
            await w.write(0, 0x24, 450, interrupt=(x, 0xAE))
            if x == 677:
                await w.write(1, 0xEF, 800)  # same held AE, no second event
            else:
                await w.idle(3200, (729, 0xBF), (1800, 0xA1), (1860, 0xBB))

        # Sample reset at issue, in opcode/address/data, and after the last
        # rise. A device may already have changed; that is NOT a retirement.
        for x in (652, 656, 664, 673, 675):
            await w.begin()
            await w.write(0, 0xCA, 400, reset_x=x)
        await w.begin()
        await w.write(0, 0xFE, 400)
        dut.check_hex.value = 0


@cocotb.test()
async def test_full_fill(dut):
    """One paced physical B replacement, through the sentinel and overflow."""
    rng = random.Random(0x3808)
    front, back = (rng.randbytes(120 * 128) for _ in range(2))
    pixels = bytes(rng.randrange(16) for _ in range(160 * 120))
    golden = rgbi.pack_ram(pixels, back)
    payload = rgbi.ram_payload(golden)
    assert len(payload) == 9600
    with (FOLDER / 'full_fill.csv').open('w', newline='') as log:
        w = Writer(dut, log)
        w.bus.a.image.update(enumerate(front))
        w.bus.b.image.update(enumerate(back))
        await w.begin()
        # 52T for An, 1009T for Bn (1008T just misses 40 us at 1 ps
        # simulator resolution). Coprime with 800: visit every cutoff phase.
        assert 52 * PERIOD_PS >= 2_000_000 and 1009 * PERIOD_PS >= 40_000_000
        try:
            for i, value in enumerate(payload):
                if i in (81, 9519):
                    dut.bulk_hex.value = int(i == 81)  # keep first/last rows
                row, col = divmod(i, 80)
                await w.write(128 * row + col, value, 651 + 1061 * i)
            assert len(w.bus.retired) == 9600
            assert w.bus.retired[-1] == (RAM_B, 0x003BCF, payload[-1])
            # First leave the completed fill alone; then try byte 9,601.
            # Neither a sentinel write nor a wrap to address zero is legal.
            end = w.pos + 2400
            await w.idle(end)
            await w.idle(end + 2400, (end + 100, 0xA1), (end + 152, 0xBB))
            assert w.bus.a.image == dict(enumerate(front))
            assert w.bus.b.image == dict(enumerate(golden))  # includes 48 untouched bytes/row
            assert set(w.delays) == set(range(25, 825))
            check_budget(dut, w.delays)
        finally:
            # A failing pin assertion may have left us in ReadOnly.
            await FallingEdge(dut.clk)
            dut.bulk_hex.value = 0
            dut.check_hex.value = 0
            dut.checking_write.value = 0

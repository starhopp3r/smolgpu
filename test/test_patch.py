# SPDX-License-Identifier: Apache-2.0
"""V6, ADR 0002: paced top-pin updates and independent physical page histories."""

import csv
from hashlib import sha256
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

import rgbi
from display_bus import CONTROL, IDLE, RAM_A, RAM_B, DisplayBus, Frame
from test import COMMIT, GATES, KEY, PERIOD_PS, REFRESH
from test_front import PREFETCH, scan_refresh, upload_b
from test_writes import FOLDER, Writer


SEED = 0x9210
BLACK = bytes(160 * 120)
# Round up at the simulator's 1 ps precision, not just at nominal 25.2 MHz.
ORDINARY, LOW, BOUNDARY = 52, 1009, 504010


def schedule(start, chip, stream, payload):
    """Times from first B origin. Addresses come from the fixture, not the tags."""
    events, writes = {}, {}
    t = start
    assert stream[-1] == 0x91
    for symbol in stream:
        events[t] = symbol  # first capture E, qualified on E+5
        if symbol >> 4 == 0xB:
            issue = (t + 5 + 800 - 652) // 800 * 800 + 652
            address, value = payload[len(writes)]
            assert issue not in writes
            writes[issue] = chip, address, value
            t += LOW
        elif symbol == 0x91:
            t += BOUNDARY
        else:
            t += ORDINARY
    assert len(writes) == len(payload)
    swap_refresh = (t - BOUNDARY + 5 + REFRESH - COMMIT) // REFRESH
    return events, writes, swap_refresh, t


async def exercise(dut, name, patches):
    """Prime B then A from the pins. Check every scan through the last swap."""
    assert ORDINARY * PERIOD_PS >= 2_000_000 and LOW * PERIOD_PS >= 40_000_000
    assert BOUNDARY * PERIOD_PS >= 20_000_000_000
    rng = random.Random(SEED)
    with (FOLDER / f'{name}-prime-b.csv').open('w', newline='') as prime, \
            (FOLDER / f'{name}-reads.csv').open('w', newline='') as reads, \
            (FOLDER / f'{name}-writes.csv').open('w', newline='') as writes_log, \
            (FOLDER / f'{name}-pages.csv').open('w', newline='') as pages:
        w = Writer(dut, prime)
        bus = w.bus
        shadow = {chip: bytearray(rng.randbytes(rgbi.PAGE_BYTES)) for chip in (RAM_A, RAM_B)}
        for chip, page in shadow.items():
            bus.chips[chip].image.update(enumerate(page))
        trace, retired, compared = map(csv.writer, (reads, writes_log, pages))
        trace.writerow(('refresh', 'target_y', 'group', 'chip', 'opcode', 'address', 'clocks', 'release_x'))
        retired.writerow(('refresh', 'retired_T', 'chip', 'address', 'data'))
        compared.writerow(('refresh', 'visible', 'chip', 'expected_sha256', 'observed_sha256'))
        try:
            dut.bulk_hex.value = 1
            await w.begin()
            commit = await upload_b(w, BLACK, spacing=ORDINARY + LOW)
            shadow[RAM_B][:] = rgbi.pack_ram(BLACK, shadow[RAM_B])
            present = w.pos + LOW
            assert present + 5 < commit
            dut.bulk_hex.value = 1
            await w.idle(commit - COMMIT + PREFETCH, (present + 5, 0x91))
            dut.check_hex.value = 0
            bus.front = RAM_B
            start = present + BOUNDARY - (commit - COMMIT + REFRESH)
            refresh = 0
            prime_a = (RAM_A, b'\xa0\xb0' * 9600 + b'\x91',
                       [(128*y + col, 0) for y in range(120) for col in range(80)], BLACK)
            for step, (chip, stream, payload, picture) in enumerate([prime_a, *patches]):
                assert chip != bus.front and start >= refresh * REFRESH
                events, writes, swap, start = schedule(start, chip, stream, payload)
                visible = rgbi.decode_ram(shadow[bus.front])
                if step == 1:
                    # Retain the PATCH waveform, not millions of black priming pixels.
                    await FallingEdge(dut.clk)
                    dut.bulk_hex.value = 0
                while refresh <= swap:
                    before = len(bus.retired)
                    await scan_refresh(bus, refresh, visible, events, writes, trace, trace=name)
                    expected = [(t, data) for t, data in writes.items() if t // REFRESH == refresh]
                    actual = bus.retired[before:]
                    assert actual == [data for _, data in expected]
                    for (t, (_, address, value)), (ram, addr, byte) in zip(expected, actual):
                        shadow[chip][address] = value
                        retired.writerow((refresh, t + 24, f'{ram:02X}', f'{addr:06X}', f'{byte:02X}'))
                    for ram, page in shadow.items():
                        image = bus.chips[ram].image
                        observed = bytes(image[i] for i in range(rgbi.PAGE_BYTES))
                        compared.writerow((refresh, f'{bus.front:02X}', f'{ram:02X}',
                                           sha256(page).hexdigest(), sha256(observed).hexdigest()))
                        assert len(image) == rgbi.PAGE_BYTES and observed == page, (refresh, ram)
                    refresh += 1
                assert rgbi.decode_ram(shadow[chip]) == picture
                bus.front = chip
                dut._log.info('%s swap %d: front %02X after %d writes, both pages match',
                              name, step + 2, chip, len(payload))
            await scan_refresh(bus, refresh, picture, {}, {}, trace, trace=name)
        finally:
            await FallingEdge(dut.clk)
            dut.bulk_hex.value = dut.check_hex.value = dut.checking_write.value = 0
            dut.ram_a_oe.value = dut.ram_b_oe.value = 0


@cocotb.test()
async def test_patch_vectors(dut):
    """Literal V6 streams, independent byte addresses and unpaired target pixels."""
    white, tail = bytearray(BLACK), bytearray(BLACK)
    white[160*45 + 35] = 15  # x=43 (partner) and x=36 (neighbor) remain black
    tail[160*119 + 151], tail[160*119 + 159] = 1, 2
    await exercise(dut, 'vectors', [
        (RAM_B, bytes.fromhex('92 C2 DD E1 F3 AF B0 91'), [(0x1693, 0xF0)], white),
        (RAM_A, bytes.fromhex('92 C7 D7 E4 FF A1 B2 91'), [(0x3BCF, 0x12)], tail),
        (RAM_B, bytes.fromhex('92 C2 DD E1 F3 A0 B0 91'), [(0x1693, 0)], BLACK),
    ])


@cocotb.test()
async def test_page_history(dut):
    """Restore the back's old object, not the front's. Check every intermediate write."""
    patches = []
    previous = {}
    rows = range(48, 64)
    for group, chip in enumerate((RAM_B, RAM_A, RAM_B, RAM_A)):
        runs = []
        if chip in previous:
            runs.extend((y, 8 * previous[chip], bytes(8)) for y in rows)
        runs.extend((y, 8 * group, b'\xff' * 8) for y in rows)
        previous[chip] = group
        # Redraw the expected scene from scratch, independently of the erase commands.
        picture = bytearray(BLACK)
        for y in rows:
            start = 160 * y + 16 * group
            picture[start:start+16] = b'\x0f' * 16
        patches.append((chip, runs, picture))

    # Finish a run at 79, seek back to the same address and erase it. Then
    # overlap two 32-wide objects on B, covering its former x=32 square.
    rng = random.Random(SEED + 1)
    runs = [(119, 78, b'\x12\x34'), (119, 78, bytes(2))]
    picture = bytearray(BLACK)
    for y in reversed(rows):
        under, over = rng.sample(range(1, 16), 2)
        runs.extend(((y, 8, bytes([17 * under]) * 16), (y, 16, bytes([17 * over]) * 16)))
        picture[160*y+16:160*y+64] = bytes([under]) * 16 + bytes([over]) * 32
    patches.append((RAM_B, runs, picture))

    updates = []
    for chip, runs, picture in patches:
        payload = [(128*y + col + i, byte) for y, col, data in runs for i, byte in enumerate(data)]
        updates.append((chip, rgbi.encode_patch(runs), payload, picture))
    assert [len(payload) for _, _, payload, _ in updates] == [128, 128, 256, 256, 516]
    await exercise(dut, 'history', updates)


if not GATES:
    @cocotb.test()
    async def test_patch_limits(dut):
        """Diagnostic display DUT: compress blank time, never force parser or page state."""
        bus = DisplayBus(dut)
        bus.a.mode = bus.b.mode = 'qpi'
        bus.source = 'graphics'

        async def send(*symbols):
            # Eight clocks per change, ending just before a blank-line opportunity.
            # Deliberately not a host pacing test. Jump only while the bus is idle.
            await FallingEdge(dut.clk)
            dut.wrap_pos.value = 500 * 800 + 652 - 8 * len(symbols)
            for i, symbol in enumerate(symbols):
                if i:
                    await FallingEdge(dut.clk)
                dut.ui_in.value = symbol
                for _ in range(8):
                    row = await bus.tick()
                    assert (row.out, row.oe) == (IDLE, CONTROL)

        async def opportunity(expected=None):
            before = len(bus.retired)
            for _ in range(25):  # actual x652..676, through CE# release
                row = await bus.tick()
                if expected is None:
                    assert (row.out, row.oe) == (IDLE, CONTROL)
            assert bus.retired[before:] == ([] if expected is None else [expected])

        async def commit(front):
            await FallingEdge(dut.clk)
            dut.wrap_pos.value = COMMIT
            row = await bus.tick()
            assert (row.out, row.oe) == (IDLE, CONTROL)
            await FallingEdge(dut.clk)
            dut.wrap_pos.value = PREFETCH
            if front is not None:
                bus.front = front
            before = len(bus.frames)
            for _ in range(61):
                await bus.tick()
            assert bus.frames[before:] == ([] if front is None else [Frame(front, 0x0B, 0, 28)])

        dut.accelerated.value = dut.bulk_hex.value = 1
        dut.ena.value = 1
        dut.rst_n.value = dut.ui_in.value = 0
        Clock(dut.clk, PERIOD_PS, unit='ps', impl='gpi').start(start_high=False)
        try:
            for _ in range(3):
                await bus.tick()
            await FallingEdge(dut.clk)
            dut.rst_n.value = 1
            await send(0, *KEY, 0x90)
            await commit(None)
            valid = '92 C0 D0 E0 F0 AF B0'
            await send(*bytes.fromhex(valid))  # neither page valid
            await opportunity()
            await send(0x91)
            await commit(None)

            front = None
            for label, bad in (
                ('only B valid', valid),
                ('row 120', '92 C7 D8 E0 F0 AF B0'),
                ('row 128', '92 C8 D0 E0 F0 AF B0'),
                ('column 80', '92 C0 D0 E5 F0 AF B0'),
                ('column 128', '92 C0 D0 E8 F0 AF B0'),
                ('wrong order', '92 C0 E0 D0 F0 AF B0'),
                ('empty run', '92 C0 D0 E0 F0 C0 D1 E0 F1 AF B0'),
                ('row overrun', 'A1 B2'),
                ('page overrun', 'A1 B2'),
                ('trailing seek', 'C0 D0 E0 F0'),
                ('restart PATCH', valid),
            ):
                # Faults invalidate the back. Recover via an actual replacement
                # and swap; in particular, never deposit a test-only valid bit.
                await send(0x90)
                await commit(front)
                back = RAM_A if front == RAM_B else RAM_B
                for i in range(9600):
                    await send(0xA0, 0xB0)
                    await opportunity((back, 128 * (i // 80) + i % 80, 0))
                await send(0x91)
                front = back
                await commit(front)
                if label in ('row overrun', 'page overrun', 'trailing seek', 'restart PATCH'):
                    # Row 45 has a legal successor; row 119 ends the page.
                    row = 45 if label == 'row overrun' else 119
                    await send(0x92, 0xC0 | (row >> 4), 0xD0 | (row & 15), 0xE4, 0xFF, 0xA3, 0xB4)
                    await opportunity((RAM_A if front == RAM_B else RAM_B, 128 * row + 79, 0x34))
                await send(*bytes.fromhex(bad))
                await opportunity()
                await send(0x91)
                await commit(front)  # same physical read select; no partial swap
                dut._log.info('rejected %s; still front %02X', label, front)
        finally:
            await FallingEdge(dut.clk)
            dut.accelerated.value = dut.bulk_hex.value = 0
            dut.ram_a_oe.value = dut.ram_b_oe.value = 0

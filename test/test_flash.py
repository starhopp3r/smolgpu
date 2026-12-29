# SPDX-License-Identifier: Apache-2.0
"""V3/V4, ADR 0004: paused slot zero, observed only at the project pins."""

import csv
from pathlib import Path
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer, ValueChange
from cocotb.utils import get_sim_time

import rgbi
from display_bus import Controller, DisplayBus, FLASH, Frame
from test import COMMIT, GATES, KEY, PERIOD_PS, REFRESH, check_bus, check_picture, expected_vga, symbols


# Tiny VGA bytes including inactive sync, in RGBI order (not the packer's LUT).
VGA = bytes.fromhex('88 F8 8C FC 8A FA 8E FE 89 F9 8D FD 8B FB 8F FF')
PREFETCH = 524 * 800 + 708
SEED = 0x6B84


def fixture():
    rng = random.Random(SEED)
    pixels = bytearray(rng.randrange(16) for _ in range(160 * 120))
    for start in range(0, len(pixels), 160):
        # Nonblack ends, different from each other, their neighbours and padding.
        pixels[start:start+2] = b'\x01\x0e'
        pixels[start+158:start+160] = b'\x04\x0b'
    pixels[16:32] = bytes(range(16))
    return bytes(pixels)


async def enter_flash(bus, visible, *levels, control=0x84):
    """At the falling edge before (0,0), check hex up to the first select."""
    dut = bus.dut
    await Timer(1, unit='ns')  # Past the falling-edge hex checker.
    dut.check_hex.value = 1
    await check_picture(dut, visible, *symbols(*levels, control), clocks=PREFETCH)
    dut.check_hex.value = 0
    bus.source = 'video'


async def reset_and_unlock(bus, control=0x84):
    dut = bus.dut
    dut.ui_in.value = 0
    dut.rst_n.value = 0
    dut.ena.value = 1
    for _ in range(3):
        row = await bus.tick()
        assert (row.vga, row.out, row.oe) == (0x88, 0xC1, 0xC9)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await enter_flash(bus, 0, *KEY, control=control)


async def check_edges(dut):
    # Pixel samples alone could miss an extra sub-cycle SCK pulse. Check every
    # resolved control transition, including the change of rate under CS#.
    previous = None
    while True:
        await ValueChange(dut.controls)
        now = get_sim_time(unit='ps')
        if previous is not None:
            assert now > previous and (now - previous) % PERIOD_PS == 0, 'runt pulse'
        previous = now


async def scan_line(bus, y, codes, *, slot=0, probe=False):
    """One 800T window: prior x708 through target x707, including the idle tail."""
    address = 16384 * slot + 128 * (y // 4)
    header = b'\x6b' + address.to_bytes(3, 'big')
    # Controller is an independent transmitter oracle; only the ASIC drives.
    levels, first, half = Controller.waveform(FLASH, header, dummy=8, returns=160)
    assert (first, half, len(levels)) == (88, 2, 730)
    levels.extend([(0xC1, 0xC9)] * (800 - len(levels)))
    captured = []
    rendered = bytearray()
    missing = not bus.flash.present
    for t, expected in enumerate(levels):
        x = (708 + t) % 800
        active = x < 640
        row = await bus.tick(sync_only=missing and active)
        assert (row.out, row.oe) == expected, (
            f'target {y}, x={x}: out/OE {row.out:02X}/{row.oe:02X}, '
            f'expected {expected[0]:02X}/{expected[1]:02X}')
        if active and not missing:
            assert row.vga == VGA[codes[x // 4]], (x, y, row.vga, codes[x // 4])
            if x % 4 == 0:
                rendered.append(VGA.index(row.vga))
        else:
            # All lines in this window have inactive VS, including prior 524.
            assert row.vga == (0x08 if 656 <= x <= 751 else 0x88), (x, y)

        # F1.4/F5.2: compare the resolved PRE-edge sample, not the DQ driven
        # by the next fall. First x799, then x3..635, even across raster wrap.
        if x == 799 or (x <= 635 and x % 4 == 3):
            code = codes[len(captured)]
            assert row.pre_dq == ('ZZZZ' if missing else f'{code:04b}'), (x, y, row)
            captured.append(row.pre_dq)
        if probe and x in (796, 798, 799, 632, 634, 635):
            # Diagnostic only: narrow the first/last data eyes to one rising
            # pixel edge. A capture a clock early or late sees the inverse.
            await FallingEdge(bus.dut.clk)
            code = codes[0 if x >= 796 else -1]
            bus.dut.flash_data.value = code if x in (798, 634) else code ^ 15

    assert len(captured) == 160
    assert bus.frames[-1] == Frame(FLASH, 0x6B, address, 200)
    return rendered, captured[0], captured[-1]


async def blank(bus, end, *, coincident=None):
    # After target 479 x707: no prefetch for any blank target, even when paused.
    for pos in range(479 * 800 + 708, end):
        if coincident is not None and pos == COMMIT - 5:  # capture E, qualify E+5
            await FallingEdge(bus.dut.clk)
            bus.dut.ui_in.value = coincident
        y, x = divmod(pos, 800)
        row = await bus.tick()
        assert (row.vga, row.out, row.oe) == (expected_vga(x, y), 0xC1, 0xC9), (x, y)


@cocotb.test()
async def test_flash_scanout(dut):
    """Paused 84: complete pictures, missing/corrupt data, hex and aborted reads."""
    clock = Clock(dut.clk, PERIOD_PS, unit='ps', impl='gpi')
    clock.start(start_high=False)
    bus = DisplayBus(dut)
    bus.flash.qe = True
    golden = fixture()
    bus.flash.image.update(enumerate(rgbi.pack_slot(golden)))
    await reset_and_unlock(bus)

    folder = Path('sim_build') / ('gl' if GATES else 'rtl')
    edges = cocotb.start_soon(check_edges(dut))
    with (folder / 'flash.csv').open('w', newline='') as log:
        writer = csv.writer(log)
        writer.writerow(('refresh', 'target_y', 'chip', 'opcode', 'address', 'clocks',
                         'pre_dq_799', 'pre_dq_635'))
        for refresh in range(2):
            image = bytearray()
            for y in range(480):
                start = (y // 4) * 160
                codes = golden[start:start+160]
                # Second pass: missing, corrupt, diagnostic capture window,
                # then unmodified data. No reset or change to the schedule.
                bus.flash.present = not (refresh and y == 0)
                if refresh and y == 1:
                    bus.flash.image[0] ^= 0xFF
                    codes = bytes([codes[0] ^ 15, codes[1] ^ 15]) + codes[2:]
                if refresh and y == 3:
                    await FallingEdge(dut.clk)
                    dut.ui_in.value = 0x2A  # Must not cut short the visible video.
                rendered, first, last = await scan_line(bus, y, codes, probe=refresh and y == 2)
                if refresh and y == 1:
                    bus.flash.image[0] ^= 0xFF
                if y % 4 == 0:
                    image.extend(rendered)
                frame = bus.frames[-1]
                writer.writerow((refresh, y, f'{frame.chip:02X}', f'{frame.opcode:02X}',
                                 f'{frame.address:06X}', frame.clocks, first, last))
            await blank(bus, REFRESH if refresh else PREFETCH)
            assert len(bus.frames) == (refresh + 1) * 480 and not bus.retired
            if not refresh:
                assert image == golden and set(image) == set(range(16))
                (folder / 'flash.ppm').write_bytes(rgbi.preview(image))
            dut._log.info('84 refresh %d: 480 reads 6B 000000..003B80, 40+160 SCK, '
                          '160 captures/line; seed %04X', refresh, SEED)
    edges.cancel()

    # Literal 2A is visible throughout the next active raster, with no reads.
    await FallingEdge(dut.clk)
    await enter_flash(bus, 0x2A)
    for stop in (717, 753, 789, 802):  # high SCK in opcode, address, dummy, return
        for deselect in (False, True):
            for _ in range(708, stop + 1):
                row = await bus.tick()
            assert row.out & 0x09 == 0x08
            await FallingEdge(dut.clk)
            if deselect:
                clock.stop()
                dut.ena.value = 0
                await Timer(1, unit='ns')
                check_bus(dut, oe=0)
                assert dut.uo_out.value == 0x88
                clock.start(start_high=False)
                await bus.tick()  # Release the device model before reselection.
                await FallingEdge(dut.clk)
            if (stop, deselect) != (802, True):
                await reset_and_unlock(bus)
    assert len(bus.frames) == 960  # No partial transfer counted on either abort.

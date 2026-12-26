# SPDX-License-Identifier: Apache-2.0
"""V4/V8: compare independently decoded flash reads and frame-numbered VGA."""

import csv
from pathlib import Path
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

import rgbi
from display_bus import CONTROL, IDLE, RAM_B, Controller, DisplayBus
from test import COMMIT, GATES, PERIOD_PS, REFRESH, at_commit, change, check_picture, symbols
from test_flash import PREFETCH, blank, enter_flash, reset_and_unlock, scan_line


SEED = 0x6B07
FOLDER = Path('sim_build') / ('gl' if GATES else 'rtl')


class Playback:
    def __init__(self, dut, log, slots):
        self.dut = dut
        self.bus = DisplayBus(dut)
        self.bus.flash.qe = True
        self.golden = {}
        for slot in slots:
            # Keep the #5 marker at x=1..3. Distinguish even the last byte
            # from padding and from the otherwise common bottom-right corner.
            pixels = bytearray(rgbi.pattern(slot))
            rng = random.Random(SEED + slot)
            pixels[-2:] = bytes(rng.randrange(1, 16) for _ in range(2))
            self.golden[slot] = pixels
            self.bus.flash.image.update(enumerate(rgbi.pack_slot(pixels), slot * 16384))
        self.trace = Path(log.name).stem
        self.log = csv.writer(log)
        self.log.writerow(('refresh', 'target_y', 'opcode', 'address', 'clocks', 'vga_slot'))
        self.seen = []

    def preload_markers(self):
        # Sparse image for the accelerated trials: only the first line is
        # fetched away from the wrap. Keep complete slots on both sides.
        for slot in range(1024):
            if slot not in self.golden:
                pixels = rgbi.pattern(slot)
                self.golden[slot] = pixels[:160]
                self.bus.flash.image.update(enumerate(rgbi.pack_slot(pixels)[:80], slot * 16384))

    async def show(self, slot, *requests, leaving=False, first_only=False, coincident=None):
        """Check from prior x708. Requests affect only the NEXT picture."""
        bus, dut = self.bus, self.dut
        pixels = self.golden[slot]
        start = len(bus.frames)
        image = bytearray()
        lines = 1 if first_only else 480
        for y in range(lines):
            if 240 <= y < 240 + len(requests):
                await FallingEdge(dut.clk)
                dut.ui_in.value = requests[y - 240]
            offset = 160 * (y // 4)
            line, _, _ = await scan_line(bus, y, pixels[offset:offset+160], slot=slot)
            if y % 4 == 0:
                image.extend(line)
        if not first_only:
            await blank(bus, REFRESH if leaving else PREFETCH, coincident=coincident)
        frames = bus.frames[start:]
        assert len(frames) == lines and not bus.retired
        # Decode the rendered marker separately from the serial addresses.
        marker = (image[1] << 8) | (image[2] << 4) | image[3]
        assert marker == slot and image == (pixels[:160] if first_only else pixels)
        refresh = len(self.seen)
        for y, frame in enumerate(frames):
            assert frame.address // 16384 == marker
            self.log.writerow((refresh, y, f'{frame.opcode:02X}',
                               f'{frame.address:06X}', frame.clocks, marker))
        self.seen.append(marker)
        if first_only:
            return
        # Retain the observed VGA pixels, not the fixture or flash contents.
        (FOLDER / f'{self.trace}-{refresh:04d}.ppm').write_bytes(rgbi.preview(image))
        first = frames[0].address
        last = frames[-1].address + (frames[-1].clocks - 40) // 2 - 1
        if slot in (1, 256):
            assert first == {1: 0x004000, 256: 0x400000}[slot]
        if slot == 1023:
            assert last == 0xFFFBCF
        tail = image[-2] * 16 + image[-1]
        dut._log.info('refresh %d: VGA slot %d, 480 reads %06X..%06X, final byte %02X',
                      refresh, marker, first, last, tail)


@cocotb.test()
async def test_playback_controls(dut):
    """Ordinary top pins, continuous raster. No internal state or accelerated commits."""
    Clock(dut.clk, PERIOD_PS, unit='ps', impl='gpi').start(start_high=False)
    with (FOLDER / 'playback.csv').open('w', newline='') as log:
        p = Playback(dut, log, (0, 1, 256, 257, 512, 513, 768))
        await reset_and_unlock(p.bus, 0x80)
        # No more host activity through the first advance. A short literal
        # and return to 80 are superseded; only a displayed 2A restarts it.
        for _ in range(4):
            await p.show(0)
        await p.show(1, 0x2A, 0x80)
        await p.show(1, 0x2A, leaving=True)
        await FallingEdge(dut.clk)
        await enter_flash(p.bus, 0x2A, control=0x80)
        # Qualify 82 exactly at (0,480): too late for this snapshot.
        await p.show(0, coincident=0x82)
        await p.show(0)

        # Bank 2: pause at phase 1 for two commits, then at phase 3. Resume
        # from phase 3 must advance immediately; resetting or ticking fails.
        for request in (0x82, 0x86, 0x86, 0x82, 0x82, 0x86, 0x82):
            await p.show(512, request)
        await p.show(513, 0x85)

        # Enter bank 1 paused, resume at phase zero, then change again.
        for _ in range(4):
            await p.show(256, 0x81)
        await p.show(257, 0x87)
        await p.show(768, 0x83)
        await p.show(768, 0x87)
        # Paused -> paused at slot 768, phase 1. Full span must reset BOTH
        # slot and phase even with nonzero (ignored) bank bits in 8D.
        await p.show(768, 0x8D)

        # Vary ignored bits while paused and playing. After the advance,
        # switching to paused bank zero must restart despite the same base.
        for request in (0x8C, 0x88, 0x89, 0x8A, 0x8B):
            await p.show(0, request)
        await p.show(1, 0x8E)
        await p.show(1, 0x8F)
        await p.show(1, 0x84)
        await p.show(0, 0x90, leaving=True)

        # BEGIN must suppress even line-zero prefetch. A video byte inside
        # graphics cannot undo that. EXIT restores extended interpretation.
        await FallingEdge(dut.clk)
        await Timer(1, unit='ns')
        dut.check_hex.value = 1
        await check_picture(dut, None, *symbols(0x82))
        await check_picture(dut, None, *symbols(0))
        dut.check_hex.value = 0
        await enter_flash(p.bus, 0, control=0x83)
        await p.show(768)
        # Reset during the next quad return, then unlock into a paused bank.
        for _ in range(100):
            await p.bus.tick()
        await FallingEdge(dut.clk)
        await reset_and_unlock(p.bus, 0x86)
        await p.show(512)
        dut._log.info('top pins, fixture seed %04X + slot: %s', SEED, p.seen)


@cocotb.test()
async def test_mode_handoff(dut):
    """V4/V5/V7: nonzero slot -> stalled fill -> ignored video -> fresh bank."""
    Clock(dut.clk, PERIOD_PS, unit='ps', impl='gpi').start(start_high=False)
    with (FOLDER / 'handoff.csv').open('w', newline='') as log:
        p = Playback(dut, log, (512, 768))
        bus = p.bus
        bus.a.mode = bus.b.mode = 'qpi'
        await reset_and_unlock(bus, 0x83)
        await p.show(768, 0x90, leaving=True)
        await FallingEdge(dut.clk)
        await Timer(1, unit='ns')
        bus.source = 'graphics'
        dut.check_hex.value = 1
        try:
            # Hold each high tag across an ordinary commit. Neither the byte
            # nor the next address may be overwritten by a refresh snapshot.
            start = 0
            for address, value in enumerate((0xDE, 0x12)):
                await check_picture(dut, None, change(1400, 0xA0 | (value >> 4)),
                                    clocks=REFRESH - start)
                await check_picture(dut, None, *symbols(0xB0 | (value & 15)), clocks=652)
                payload = b'\x38' + address.to_bytes(3, 'big') + bytes([value])
                levels, _, _ = Controller.waveform(RAM_B, payload, quad=True)
                dut.checking_write.value = 1
                for x, expected in enumerate([*levels, (IDLE, CONTROL)], 652):
                    row = await bus.tick()
                    assert (row.out, row.oe) == expected, (x, row)
                    assert row.vga == (0x88 if x < 656 else 0x08), (x, row)
                await FallingEdge(dut.clk)
                await Timer(1, unit='ns')
                dut.checking_write.value = 0
                assert bus.retired[-1] == (RAM_B, address, value)
                start = 677
            assert len(bus.retired) == 2
            # EXIT owns its commit, including the coincident bank request.
            # The ignored 82 must not start reading even at a later commit.
            await check_picture(dut, None, change(1400, 0), at_commit(-start, 0x82),
                                clocks=REFRESH - start)
            await check_picture(dut, 0)
            await check_picture(dut, 0, at_commit(0, 0x2A))
            await check_picture(dut, 0)
            await check_picture(dut, 0x2A, *symbols(0x82), clocks=PREFETCH)
        finally:
            await Timer(1, unit='ps')  # also leave ReadOnly on a failed pin check
            dut.checking_write.value = dut.check_hex.value = 0
        bus.source = 'video'
        await scan_line(bus, 0, p.golden[512][:160], slot=512)


if not GATES:
    @cocotb.test()
    async def test_playback_wrap(dut):
        """Accelerated display DUT: skip raster time, never playback state."""
        Clock(dut.clk, PERIOD_PS, unit='ps', impl='gpi').start(start_high=False)
        dut.accelerated.value = 1
        try:
            with (FOLDER / 'wrap.csv').open('w', newline='') as log:
                p = Playback(dut, log, (0, 256, 511, 1023))
                p.preload_markers()
                for control, base, size in ((0x81, 256, 256), (0x88, 0, 1024)):
                    await reset_and_unlock(p.bus, control)
                    # First commit is in reset_and_unlock. Check a complete
                    # read and the rendered slot marker after EVERY commit.
                    for refresh in range(4 * size):
                        if refresh:
                            # The first transaction has ended (x707, y0).
                            # Jump to the next commit, then line-zero prefetch.
                            await FallingEdge(dut.clk)
                            dut.wrap_pos.value = COMMIT
                            row = await p.bus.tick()
                            assert (row.vga, row.out, row.oe) == (0x88, 0xC1, 0xC9)
                            await FallingEdge(dut.clk)
                            dut.wrap_pos.value = PREFETCH
                        await p.show(base + refresh // 4, first_only=refresh < 4 * size - 1)
                    # The last picture ran through the wrap commit normally.
                    # No coordinate jumps between these two complete frames.
                    await p.show(base)
                    dut._log.info('accelerated %02X: %d slots x4; wrap %s',
                                  control, size, p.seen[-5:])
                    await FallingEdge(dut.clk)
        finally:
            await FallingEdge(dut.clk)
            dut.accelerated.value = 0

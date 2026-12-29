# SPDX-License-Identifier: Apache-2.0
"""V3/V5–V7: accelerated edge trials, distinct from continuous top-pin runs."""

from contextlib import asynccontextmanager

import cocotb
from cocotb.handle import Force, Release
from cocotb.triggers import FallingEdge, Timer

import rgbi
from display_bus import RAM_A, RAM_B, Controller, Frame
from fault_bus import HEX_ZERO, IDLE_PINS, FaultBus
from test import COMMIT, GATES, check_bus, expected_vga
from test_flash import PREFETCH as FLASH_PREFETCH, VGA, scan_line
from test_front import PREFETCH


async def ram_line(b, y, codes, *, missing=False, blackout=False):
    """V3, F3.1: external Z leaves RGB unconstrained; a known miss does not."""
    chip = b.front
    levels = [IDLE_PINS] * 800
    for group in range(10):
        addr = 128 * (y // 4) + 8 * group
        header = b'\x0b' + addr.to_bytes(3, 'big')
        burst = Controller.waveform(chip, header, quad=True, dummy=4, returns=16)[0]
        levels[64 * group:64 * group + 60] = burst
    start = len(b.bus.frames)
    for t, expected in enumerate(levels):
        x = t - 30
        active = 0 <= x < 640
        row = await b.bus.tick(sync_only=missing and active)
        assert (row.out, row.oe) == expected, (y, x, row, expected)
        if active:
            assert row.vga == (0x88 if missing or blackout else VGA[codes[x // 4]]), (y, x, row)
        else:
            assert row.vga == expected_vga(x % 800, y)
        g, offset = divmod(t, 64)
        if g < 10 and 28 <= offset <= 58 and offset % 2 == 0:
            k = (offset - 28) // 2
            code = codes[16 * g + k // 2 + 8 * (k % 2)]
            assert row.pre_dq == ('ZZZZ' if missing else f'{code:04b}')
    assert b.bus.frames[start:] == [Frame(chip, 0x0B, 128 * (y // 4) + 8 * g, 28) for g in range(10)]


async def interrupt(b, deselect):
    """Interrupt an active frame, then require re-selection under reset."""
    dut = b.dut
    assert b.bus.active is not None
    counts = len(b.bus.frames), len(b.bus.retired)
    if deselect:
        await FallingEdge(dut.clk)
        b.clock.stop()
        try:
            dut.ena.value = 0
            await Timer(1, unit='ns')
            check_bus(dut, oe=0)
            assert dut.uo_out.value == 0x88
        finally:
            b.clock.start(start_high=False)  # cleanup also needs a falling edge
        await b.bus.tick()  # device releases before reselection
    await b.reset()
    assert counts == (len(b.bus.frames), len(b.bus.retired))
    await b.send(0x90)
    await b.commit(None)  # no prefetch or old front after reset


@asynccontextmanager
async def force_low(dut, signal):
    # Diagnostic DUT only. Never force parser, page, pixel or raster state.
    await FallingEdge(dut.clk)
    signal.value = Force(0)
    try:
        yield
    finally:
        await FallingEdge(dut.clk)
        signal.value = Release()


if not GATES:
    @cocotb.test()
    async def test_fault_lock(dut):
        """Reject malformed work, then require BEGIN and an entire new page."""
        async with FaultBus(dut, 'fault-lock', 0xFA11) as b:
            await b.send(0x90)
            await b.commit(None)
            # A6 B7 is legal full-fill data if 92 is silently ignored. Do not
            # send an address first: that would independently fault a fill.
            for front in (None, RAM_B):
                b.trial = 'neither valid' if front is None else 'only B valid'
                if front == RAM_B:
                    await b.replace()
                assert b.front == front
                await b.send(0x92, 0xA6, 0xB7)
                await b.opportunity()
                await b.locked()

            # After premature PRESENT, try the exact missing suffix. Merely
            # ignoring 91 instead of locking would let that write through.
            for label, stream in (
                ('empty PATCH', '92 91 C2 DD E1 F3 A1 B3'),
                ('incomplete row', '92 C2 91 DD E1 F3 A1 B3'),
                ('incomplete column', '92 C2 DD E1 91 F3 A1 B3'),
                ('missing low', '92 C2 DD E1 F3 A1 91 B3'),
                ('changed duplicate high', '92 C2 DD E1 F3 A1 A2 B3'),
                ('low alone', '92 C2 DD E1 F3 B3'),
                ('data before seek', '92 A1 B3'),
                ('video inside graphics', '82'),
                ('seek during implicit full', 'A1 C0 D0 E0 F0 A2 B3'),
            ):
                b.trial = label
                await b.replace()
                await b.send(*bytes.fromhex(stream))
                await b.opportunity()
                await b.locked()

            # Hold each field across commit and present a legal single byte.
            # Re-driving each symbol (including B0) must not create another event.
            b.trial = 'stalls and repeats'
            await b.replace()
            front, back = b.front, b.back
            for token in bytes.fromhex('92 C2 DD E1 F3 AF'):
                await b.send(token, token)
                await b.opportunity()
                await b.commit(front)
            await b.send(0xB0, 0xB0)
            await b.opportunity((back, 0x1693, 0xF0))
            await b.send(0xB0)
            await b.opportunity()
            await b.send(0x91)
            await b.commit(back)
            await b.commit(back)
            assert b.front == RAM_A and (b.faults, b.flips) == (11, 12)

    @cocotb.test()
    async def test_event_priorities(dut):
        """E+5 collisions. Run each adversarial change as a separate trial."""
        async with FaultBus(dut, 'priorities', 0x0652) as b:
            await b.send(0)
            await b.commit(HEX_ZERO)
            for delta in (-1, 0, 1):
                b.trial = f'free boundaries {delta:+d}'
                await b.commit(None if delta < 0 else HEX_ZERO, event=(delta, 0x90))
                await b.commit(None)
                await b.commit(HEX_ZERO if delta < 0 else None, event=(delta, 0))
                await b.commit(HEX_ZERO)

                b.trial = f'pending BEGIN {delta:+d}'
                await b.send(0x90)
                await b.commit(None, event=(delta, 0))
                await b.commit(HEX_ZERO if delta > 0 else None)
                # If ignored, zero is still the last qualified level. Make a
                # fresh change before testing EXIT with a coincident BEGIN.
                if delta > 0:
                    await b.send(0x90)
                    await b.commit(None)
                b.trial = f'pending EXIT {delta:+d}'
                await b.send(1, 0)
                await b.commit(HEX_ZERO, event=(delta, 0x90))
                await b.commit(None if delta > 0 else HEX_ZERO)
                await b.send(0)
                await b.commit(HEX_ZERO)

            # An ignored 01 must not poison the newly opened full fill.
            b.trial = 'held 01 during BEGIN'
            await b.send(0x90)
            await b.commit(None, event=(0, 1))
            await b.commit(None)
            await b.send(0xA3, 0xB4)
            await b.opportunity((RAM_B, 0, 0x34))

            for x in (651, 652, 653):
                for token in (0x90, 0, 0xA9, 0xB2, 0xCD, 0x92, 0x91):
                    b.trial = f'{token:02X} at x{x}'
                    await b.send(0x90)
                    await b.commit(None)
                    await b.send(0xA1, 0xB2)
                    await b.opportunity((RAM_B, 0, 0x12))
                    await b.send(0xA5, 0xBA)
                    expected = (RAM_B, 1, 0x5A) if x == 653 else None
                    await b.opportunity(expected, event=(x, token))
                    if token in (0, 0x90):
                        await b.commit(None if token else HEX_ZERO)
                    else:
                        await b.locked()

            # A one-byte PATCH is otherwise presentable. Busy PRESENT must
            # fault even if the original byte retires on that very edge.
            await b.replace()
            patch = bytes.fromhex('92 C2 DD E1 F3 AF B0')
            for x in (675, 676, 677):
                b.trial = f'PRESENT at x{x}'
                await b.replace()
                await b.send(*patch)
                await b.opportunity((b.back, 0x1693, 0xF0), event=(x, 0x91))
                await b.commit(b.back if x == 677 else b.front)
                if x != 677:
                    await b.locked()

            for delta in (-1, 0, 1):
                b.trial = f'free PRESENT {delta:+d}'
                for pending in (False, True):
                    front, back = b.front, b.back
                    await b.send(*patch)
                    await b.opportunity((back, 0x1693, 0xF0))
                    if pending:
                        b.trial = f'pending PRESENT {delta:+d}'
                        await b.send(0x91)
                        await b.commit(back, event=(delta, 0))
                        await b.commit(HEX_ZERO if delta > 0 else back)
                    else:
                        await b.commit(back if delta < 0 else front, event=(delta, 0x91))
                        await b.commit(back)
                        await b.commit(back)  # still held, no second flip
            assert (b.faults, b.flips) == (17, 11)

    @cocotb.test()
    async def test_bus_interruptions(dut):
        """Reset and stopped-clock deselection, then external return faults."""
        async with FaultBus(dut, 'interruptions', 0x0B38) as b:
            await b.send(0x90)
            await b.commit(None)
            for off in (False, True):
                for x in (655, 663, 673, 675):  # opcode, address, data, low tail
                    b.trial = f'write x{x} deselect={off}'
                    value = b.shadow[RAM_B][0] ^ 0xFF
                    await b.send(0xA0 | (value >> 4), 0xB0 | (value & 15))
                    for _ in range(638, x + 1):
                        await b.bus.tick()
                    assert b.bus.active is b.bus.b
                    if x >= 673:  # this model mutates before retirement
                        b.shadow[RAM_B][0] = value
                    await interrupt(b, off)
                for x in (-27, -19, -9, 1, 29):  # opcode, address, dummy, return, tail
                    b.trial = f'read X{x:+d} deselect={off}'
                    await b.replace()
                    await b.jump(PREFETCH)
                    for _ in range(-30, x + 1):
                        await b.bus.tick()
                    assert b.bus.active is b.bus.b
                    await interrupt(b, off)

            # Same address schedule, first floating, then the WRONG physical
            # image, then correct data. No CPU intervention between lines.
            b.trial = 'external returns'
            await b.replace()
            await b.jump(PREFETCH)
            codes = rgbi.decode_ram(b.shadow[RAM_B])[:160]
            wrong = rgbi.decode_ram(b.shadow[RAM_A])[:160]
            assert wrong != codes
            b.bus.b.present = False
            await ram_line(b, 0, codes, missing=True)
            b.bus.b.present = True
            original = b.bus.b.image
            b.bus.b.image = b.bus.a.image
            await ram_line(b, 1, wrong)
            b.bus.b.image = original
            await ram_line(b, 2, codes)
            await b.send(0xA1, 0xB2)
            await b.opportunity((RAM_A, 0, 0x12))
            await b.commit(RAM_B)

    @cocotb.test()
    async def test_internal_faults(dut):
        """Diagnostic injection only: unreachable busy commit and known misses."""
        async with FaultBus(dut, 'injection', 0x0B6B) as b:
            display = dut.wrap_dut
            await b.replace()
            await b.replace()
            b.trial = 'busy commit'
            await b.send(*bytes.fromhex('92 C2 DD E1 F3 AF B0'))
            await b.opportunity((RAM_B, 0x1693, 0xF0))
            await b.send(0x91)
            async with force_low(dut, display.bus_idle):
                await b.commit(RAM_A)
            await b.locked()
            await b.replace()
            assert b.front == RAM_B and (b.faults, b.flips) == (1, 3)

            # Deliver valid, nonblack nibbles even when internal RAM capture
            # validity is lost. Both halves must black out and then recover.
            b.trial = 'internal RAM miss'
            codes = rgbi.decode_ram(b.shadow[RAM_B])[:160]
            assert any(codes[:8]) and any(codes[8:16])
            await b.jump(PREFETCH)
            await ram_line(b, 0, codes)
            async with force_low(dut, display.reading):
                await ram_line(b, 1, codes, blackout=True)
            await ram_line(b, 2, codes)

            # EXIT before changing sources. Suppress a whole scheduled flash
            # fetch internally; an unplugged flash would still be selected.
            b.trial = 'internal flash miss'
            await b.send(0)
            await b.commit(HEX_ZERO)
            b.bus.flash.qe = True
            pixels = rgbi.pattern(0)
            b.bus.flash.image.update(enumerate(rgbi.pack_slot(pixels)))
            await b.send(0x84)
            await b.jump(COMMIT)
            await b.bus.tick()
            b.bus.source = 'video'
            await b.jump(FLASH_PREFETCH)
            await scan_line(b.bus, 0, pixels[:160])
            async with force_low(dut, display.select_flash):
                for t in range(800):
                    row = await b.bus.tick()
                    x = (708 + t) % 800
                    assert (row.out, row.oe) == IDLE_PINS
                    assert row.vga == (0x08 if 656 <= x <= 751 else 0x88)
            await scan_line(b.bus, 2, pixels[:160])

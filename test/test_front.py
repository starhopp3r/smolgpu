# SPDX-License-Identifier: Apache-2.0
"""V5–V7, ADRs 0002/0004. Observe the real top and resolved Pmod pins only."""

import csv
import random

import cocotb
from cocotb.triggers import FallingEdge

import rgbi
from display_bus import CONTROL, IDLE, RAM_A, RAM_B, Controller, Frame
from test import COMMIT, GATES, REFRESH, expected_vga
from test_flash import VGA, check_edges
from test_writes import FOLDER, Writer


SEED = 0x0B09
PREFETCH = REFRESH - 30  # (770,524)


def fixture(w):
    rng = random.Random(SEED)
    for ram in (w.bus.a, w.bus.b):
        ram.image.update(enumerate(rng.randbytes(rgbi.PAGE_BYTES)))
    pixels = bytearray(rng.randrange(16) for _ in range(160 * 120))
    pixels[:16] = bytes(range(16))
    pixels[-16:] = bytes(i ^ 9 for i in range(16))  # nonblack tail on both pages
    return bytes(pixels)


async def upload_b(w, pixels, count=9600, present_x=None, *, spacing=800):
    """Stress one opportunity per line by default; use 1061T for paced fills."""
    page = rgbi.pack_ram(pixels, bytes(w.bus.b.image[i] for i in range(rgbi.PAGE_BYTES)))
    payload = rgbi.ram_payload(page)[:count]
    before = len(w.bus.retired)
    a = w.bus.a.image.copy()
    for i, value in enumerate(payload):
        if i in (1, count - 1):
            w.dut.bulk_hex.value = int(i == 1)
        row, col = divmod(i, 80)
        interrupt = (present_x, 0x91) if i == count - 1 and present_x else None
        await w.write(row * 128 + col, value, spacing * i + 620, interrupt=interrupt)
    assert len(w.bus.retired) - before == count
    assert w.bus.a.image == a
    if count == 9600:
        assert w.bus.retired[-1] == (RAM_B, 0x003BCF, payload[-1])
        assert w.bus.b.image == dict(enumerate(page))
    return w.pos // REFRESH * REFRESH + COMMIT


@cocotb.test()
async def test_prime_and_present(dut):
    """No reads until a full, retired B; PRESENT is too early even at x676."""
    with (FOLDER / 'prime.csv').open('w', newline='') as log:
        w = Writer(dut, log)
        pixels = fixture(w)
        try:
            # Empty, incomplete pair and unissued byte. Each must stay black
            # across commit, discarding even subsequent complete pairs.
            for early in ((), (0xA1,), (0xA1, 0xB2)):
                await w.begin()
                events = [(64 * i, token) for i, token in enumerate(
                    (*early, 0x91, 0xA3, 0xB4), 1)]
                await w.idle(2 * REFRESH, *events)

            # All of these attempts must leave both selects high, including
            # the next line-zero prefetch. No reset between fill and verdict.
            if not GATES:
                for trial in ('short', 'overflow', 675, 676):
                    await w.begin()
                    count = 9599 if trial == 'short' else 9600
                    commit = await upload_b(w, pixels, count, trial if isinstance(trial, int) else None)
                    tokens = {'short': (0x91,), 'overflow': (0xAF, 0xBE, 0x91)}.get(trial, ())
                    await w.idle(commit + REFRESH, *[(w.pos + 64 * i, token)
                                 for i, token in enumerate(tokens, 1)])
                    dut._log.info('rejected PRESENT: %s, %d retired, no reads', trial, count)

            await w.begin()
            commit = await upload_b(w, pixels, present_x=677)
            # These changes must be consumed, including EXIT at commit.
            await w.idle(commit - COMMIT + PREFETCH, (w.pos + 64, 0xAF),
                         (w.pos + 128, 0xBE), (commit, 0))
            dut.check_hex.value = 0
            w.bus.front = RAM_B
            for t in range(61):
                row = await w.bus.tick()
                assert bool(row.out & RAM_B) == (t == 60), (t, row)
            assert w.bus.frames[-1] == Frame(RAM_B, 0x0B, 0, 28)
        finally:
            await FallingEdge(dut.clk)
            dut.bulk_hex.value = dut.check_hex.value = dut.checking_write.value = 0
            dut.ram_b_oe.value = 0


def queue_pair(events, writes, qualified, chip, address, value):
    # First pin capture E, event at E+5. Reserve the first strictly later x652.
    events[qualified - 52 - 5] = 0xA0 | (value >> 4)
    events[qualified - 5] = 0xB0 | (value & 15)
    issue = (qualified + 800 - 652) // 800 * 800 + 652
    assert issue not in writes
    writes[issue] = (chip, address, value)


async def scan_refresh(bus, refresh, pixels, events, writes, log, *, trace='front', probe=False):
    """Prior (770,524) through (769,524), no raster jumps or pin gaps."""
    chip = bus.front
    dut = bus.dut
    image = bytearray()
    reads = 0
    start = len(bus.frames)
    retired = len(bus.retired)
    for y in range(525):
        base = REFRESH * refresh + 800 * y
        levels = [(IDLE, CONTROL)] * 800
        if y < 480:
            line = 160 * (y // 4)
            for g in range(10):
                address = 128 * (y // 4) + 8 * g
                header = b'\x0b' + address.to_bytes(3, 'big')
                burst, first, half = Controller.waveform(chip, header, quad=True, dummy=4, returns=16)
                assert (len(burst), first, half) == (60, 26, 1)
                levels[64*g:64*g+60] = burst
        write = writes.get(base + 652)
        if write:
            back, address, value = write
            payload = b'\x38' + address.to_bytes(3, 'big') + bytes([value])
            levels[682:706] = Controller.waveform(back, payload, quad=True)[0]

        # F3.1/F5.2: t=0 selects group zero at prior x770. Check the pins
        # against an independent transmitter and the original unpaired pixels.
        for t, expected in enumerate(levels):
            x = t - 30
            if base + x in events:
                await FallingEdge(dut.clk)
                dut.ui_in.value = events[base + x]
            row = await bus.tick()
            assert (row.out, row.oe) == expected, (refresh, y, x, row, expected)
            if y < 480 and 0 <= x < 640:
                assert row.vga == VGA[pixels[line + x // 4]], (refresh, x, y, row.vga, pixels[line + x // 4])
                if x % 4 == y % 4 == 0:
                    image.append(VGA.index(row.vga))
            else:
                assert row.vga == expected_vga(x % 800, (y - (x < 0)) % 525), (x, y, row)

            if y < 480 and t < 640:
                group, offset = divmod(t, 64)
                if 28 <= offset <= 58 and offset % 2 == 0:
                    # Pre-edge samples at -2,+0,...,+28: high then low.
                    index = (offset - 28) // 2
                    code = pixels[line + 16 * group + index // 2 + 8 * (index % 2)]
                    assert row.pre_dq == f'{code:04b}', (x, y, index, row)
                if offset == 60:
                    frame = bus.frames[-1]
                    assert frame == Frame(chip, 0x0B, (y // 4) * 128 + group * 8, 28)
                    log.writerow((refresh, y, group, f'{frame.chip:02X}', f'{frame.opcode:02X}',
                                  f'{frame.address:06X}', frame.clocks, x))
                    reads += 1
                if probe and y == 0 and 26 <= t < 58:
                    # Diagnostic only: invert each nibble at 1T, restore for
                    # the 2T capture. The next fall launches a different code.
                    await FallingEdge(dut.clk)
                    dut.ram_b_data.value = int(row.dq, 2) ^ 15
            if write and x == 676:
                assert bus.retired[-1] == write
                assert bus.frames[-1] == Frame(back, 0x38, address, 10)

    assert reads == 4800 and image == pixels
    assert len(bus.frames) - start == reads + len(bus.retired) - retired
    assert frame.address == 0x003BC8 and frame.address + 7 == 0x003BCF
    (FOLDER / f'{trace}-{refresh:02d}.ppm').write_bytes(rgbi.preview(image))


@cocotb.test()
async def test_front_scanout(dut):
    """B stays visible through A's implicit fill; exchange once and preserve B."""
    with (FOLDER / 'front_b_fill.csv').open('w', newline='') as history, \
            (FOLDER / 'front.csv').open('w', newline='') as trace:
        log = csv.writer(trace)
        log.writerow(('refresh', 'target_y', 'group', 'chip', 'opcode', 'address', 'clocks', 'release_x'))
        w = Writer(dut, history)
        bus = w.bus
        b = fixture(w)
        a = bytes(code ^ 15 for code in b)  # every stale or mixed pixel differs
        assert set(a) == set(b) == set(range(16))
        page_a = rgbi.pack_ram(a, bytes(bus.a.image[i] for i in range(rgbi.PAGE_BYTES)))
        try:
            dut.bulk_hex.value = 1
            await w.begin()
            commit = await upload_b(w, b)
            page_b = bus.b.image.copy()
            # A free same-edge PRESENT waits one commit, then stays held
            # through another full refresh without presenting a second time.
            dut.bulk_hex.value = 1
            await w.idle(commit - COMMIT + REFRESH + PREFETCH, (commit, 0x91))
            dut.check_hex.value = dut.bulk_hex.value = 0
            bus.front = RAM_B
            events, writes = {}, {}
            for i, value in enumerate(rgbi.ram_payload(page_a)):
                row, col = divmod(i, 80)
                queue_pair(events, writes, REFRESH + 620 + i * 1061, RAM_A, row * 128 + col, value)
            final = max(writes) + 24
            last_b = final // REFRESH
            # Qualify PRESENT at x=15, mid-return on the visible B. Try to
            # modify A while frozen and qualify EXIT exactly at the swap.
            present = last_b * REFRESH + 240 * 800 + 15
            assert present - final > 1009
            events.update({present - 5: 0x91, present + 59: 0xAF, present + 123: 0xBE,
                           last_b * REFRESH + COMMIT - 5: 0})
            edges = cocotb.start_soon(check_edges(dut))
            for refresh in range(last_b + 1):
                await scan_refresh(bus, refresh, b, events, writes, log, probe=refresh == 0)
                if refresh == 0:
                    edges.cancel()
                    await FallingEdge(dut.clk)
                    dut.bulk_hex.value = 1
                if refresh == last_b - 1:
                    await FallingEdge(dut.clk)
                    dut.bulk_hex.value = 0
            assert len(bus.retired) == 19200 and bus.retired[9600:] == list(writes.values())
            assert bus.b.image == page_b and bus.a.image == dict(enumerate(page_a))
            bus.front = RAM_A
            await scan_refresh(bus, last_b + 1, a, events, writes, log)
            assert bus.b.image == page_b  # no copy or clear on swap

            # Abandon one new byte on B: premature PRESENT must leave A visible.
            when = (last_b + 2) * REFRESH + 620
            queue_pair(events, writes, when, RAM_B, 0, 0xDE)
            events[when + 1009 - 5] = 0x91
            await scan_refresh(bus, last_b + 2, a, events, writes, log)
            await scan_refresh(bus, last_b + 3, a, events, writes, log)
            page_b[0] = 0xDE
            assert bus.b.image == page_b and bus.a.image == dict(enumerate(page_a))
            assert len(bus.retired) == 19201
            dut._log.info('seed %04X: B x%d, A x3; 4800 reads/refresh, 9600 writes/prime', SEED, last_b + 1)
        finally:
            await FallingEdge(dut.clk)
            dut.bulk_hex.value = dut.check_hex.value = dut.checking_write.value = 0
            dut.ram_a_oe.value = dut.ram_b_oe.value = 0

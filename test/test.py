# SPDX-FileCopyrightText: © 2024 Tiny Tapeout
# SPDX-License-Identifier: Apache-2.0

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


PIXEL_HZ = 25_200_000
# Nearest symmetric clock at tb.v's 1 ps resolution.
HALF_PERIOD_PS = round(10**12 / (2 * PIXEL_HZ))

# Literal bitmap, independent of the hardware's segment decoder (spec V1, F5.3).
ZERO = (
    ".###.",
    "#...#",
    "#...#",
    "#...#",
    ".....",
    "#...#",
    "#...#",
    "#...#",
    ".###.",
)


def expected_vga(x, y):
    if x >= 640 or y >= 480:
        # Negative sync, all six color bits black throughout the porches too.
        hs = 0 if 656 <= x <= 751 else 0x80
        vs = 0 if 490 <= y <= 491 else 0x08
        return hs | vs
    if 96 <= y < 384:
        for left in (128, 352):
            if left <= x < left + 160:
                if ZERO[(y - 96) // 32][(x - left) // 32] == "#":
                    return 0xEE
    return 0x88


def check_bus(dut, oe=0xC9):
    # All selects high, SCK low, unused data zero, DQ never driven.
    assert dut.uio_out.value == 0xC1
    assert dut.uio_oe.value == oe


async def sample(dut):
    await RisingEdge(dut.clk)
    await ReadOnly()  # Inspect the pixel launched on this edge (research F5.2).
    check_bus(dut)
    return int(dut.uo_out.value)


async def reset(dut, clock=None):
    dut.rst_n.value = 0
    dut.ena.value = 1
    if clock is not None:
        clock.start(start_high=False)
    for _ in range(3):  # Two complete cycles even when the clock is running.
        assert await sample(dut) == 0x88
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1


@cocotb.test()
async def test_reset_refresh(dut):
    """V1: a complete reset picture, raster wrap and clock-independent release."""
    clock = Clock(dut.clk, 2 * HALF_PERIOD_PS, unit="ps")
    dut.ui_in.value = 0x2A  # Even a nonzero first CPU level must not tear the 00.
    dut.uio_in.value = 0
    await reset(dut, clock)

    clocks = active = hs_low = vs_low = 0
    cyan = [0, 0]
    for y in range(525):
        if y == 1:
            await FallingEdge(dut.clk)
            dut.ui_in.value = 0  # Keep 00 requested for the following refresh.
        for x in range(800):
            vga = await sample(dut)
            expected = expected_vga(x, y)
            assert vga == expected, f"({x},{y}): got {vga:02X}, expected {expected:02X}"
            clocks += 1
            hs_low += not (vga & 0x80)
            vs_low += not (vga & 0x08)
            if x < 640 and y < 480:
                active += 1
                if vga == 0xEE:
                    cyan[x >= 320] += 1

    assert (clocks, active) == (420_000, 307_200)
    assert (hs_low, vs_low) == (525 * 96, 2 * 800)
    assert cyan == [18_432, 18_432]  # 18 lit cells per digit, 32 x 32 each.

    # Origin is black. Check through the first lit pixel to detect a lost line
    # or an extra blanking clock at the 524 -> 0 wrap.
    for cycle in range(96 * 800 + 161):
        y, x = divmod(cycle, 800)
        assert await sample(dut) == expected_vga(x, y), f"wrap ({x},{y})"

    await FallingEdge(dut.clk)
    clock.stop()
    assert dut.uo_out.value == 0xEE
    dut.ena.value = 0
    await Timer(1, unit="ns")
    check_bus(dut, oe=0x00)
    assert dut.uo_out.value == 0x88

    # Reselect under reset. The first HS pulse must again start at x=656.
    await reset(dut, clock)
    for x in range(657):
        assert await sample(dut) == expected_vga(x, 0), f"reselect x={x}"
    await FallingEdge(dut.clk)
    dut.rst_n.value = 0
    await Timer(1, unit="ns")
    assert dut.uo_out.value == 0x08  # Unlike ena, reset waits for a rising edge.
    assert await sample(dut) == 0x88


# Spec V1 / F5.3. Draw the five distinct rows, not a copy of g..a masks.
GLYPHS = (
    ".###. #...# ..... #...# .###.",  # 0
    "..... ....# ..... ....# .....",
    ".###. ....# .###. #.... .###.",
    ".###. ....# .###. ....# .###.",
    "..... #...# .###. ....# .....",
    ".###. #.... .###. ....# .###.",
    ".###. #.... .###. #...# .###.",
    ".###. ....# ..... ....# .....",
    ".###. #...# .###. #...# .###.",
    ".###. #...# .###. ....# .###.",
    ".###. #...# .###. #...# .....",  # A
    "..... #.... .###. #...# .###.",  # b
    ".###. #.... ..... #.... .###.",  # C
    "..... ....# .###. #...# .###.",  # d
    ".###. #.... .###. #.... .###.",  # E
    ".###. #.... .###. #.... .....",  # F
)
PERIOD_PS = 2 * HALF_PERIOD_PS
REFRESH = 800 * 525
COMMIT = 800 * 480
GATES = os.getenv("GATES") == "yes"


def draw_hex(value):
    cells = 0
    for left, digit in ((128, value >> 4), (352, value & 15)):
        rows = GLYPHS[digit].split()
        for y, row in enumerate((0, 1, 1, 1, 2, 3, 3, 3, 4), 96 // 32):
            for x, cell in enumerate(rows[row], left // 32):
                if cell == "#":
                    cells |= 1 << (20 * y + x)
    return cells


async def start_hex(dut, initial):
    clock = Clock(dut.clk, PERIOD_PS, unit="ps", impl="gpi")
    await reset_hex(dut, initial, clock)


async def reset_hex(dut, initial, clock=None):
    dut.check_hex.value = 0
    dut.ui_in.value = initial
    dut.uio_in.value = 0
    await reset(dut, clock)
    await Timer(1, unit="ns")  # Past the falling-edge monitor, before pixel 0.
    dut.check_hex.value = 1


def change(edge, level, lead_ps=10_000):
    """Time relative to the start of a picture, lead before the named rise."""
    return edge * PERIOD_PS + HALF_PERIOD_PS - 1000 - lead_ps, level


async def check_picture(dut, visible, *changes):
    """None is an invalid front: no lit cells, still check sync and idle bus."""
    dut.picture.value = 0 if visible is None else draw_hex(visible)
    start = int(dut.hex_clocks.value)
    elapsed = 0
    for when, level in changes:
        await Timer(when - elapsed, unit="ps")
        dut.ui_in.value = level
        elapsed = when
    await Timer(REFRESH * PERIOD_PS - elapsed, unit="ps")
    assert int(dut.hex_clocks.value) == start + REFRESH
    error = int(dut.first_error.value)
    if error:
        y, x = divmod(error - 1 - start, 800)
        picture = "invalid front" if visible is None else f"hex {visible:02X}"
        raise AssertionError(
            f"{picture} ({x},{y}): VGA/bus/OE {dut.failed_pins.value}, "
            f"expected {int(dut.failed_expected.value):02X}/C1/C9"
        )


@cocotb.test()
async def test_raw_hex(dut):
    """V1: idle 00, force raw with 01, then display every literal under lock."""
    await start_hex(dut, 0)
    # Deliberately phase-controlled, one request per refresh, changing during
    # the active picture. This tests commit, not the host's 20 ms guarantee.
    middle = 240 * 800
    await check_picture(dut, 0, change(middle, 1))
    directed = (1, 0x2A, 0x80, 0xBA, 0xFF)
    values = directed if GATES else range(1, 256)  # focused gates per V10
    try:
        for index, visible in enumerate(values):
            dut.bulk_hex.value = int(visible not in directed)
            following = values[index + 1] if index + 1 < len(values) else 0
            await check_picture(dut, visible, change(middle, following))
        await check_picture(dut, 0)  # real 00, not just the reset picture
    finally:
        dut.bulk_hex.value = 0
        dut.check_hex.value = 0


KEY = (0x25, 0x5A, 0x3C)  # Distinct changes after the first real 00.


def symbols(*levels):
    # 64 pixel periods per ordinary symbol (>2 us), starting after reset fill.
    return [change(64 * i, level) for i, level in enumerate(levels, 1)]


@cocotb.test()
async def test_startup_profile(dut):
    """V2 / ADR 0001: prove unlock at the pins, not by inspecting key state."""
    await start_hex(dut, 0)
    # Repeated OUTs are indistinguishable from a stall. Neither consumes a
    # key position, even across multiple commits. Each prefix stays literal.
    await check_picture(dut, 0, *symbols(0, 0x25, 0x25))
    await check_picture(dut, 0x25)
    await check_picture(dut, 0x25, *symbols(0x25, 0x5A, 0x5A))
    await check_picture(dut, 0x5A, *symbols(0x3C, 0x3C))
    await check_picture(dut, 0x3C, *symbols(0x90))
    await check_picture(dut, None)

    # Each failed attempt gets a *B* reset. Within the trial, an A-only
    # reset (wire returns to zero) and a perfect key must not re-arm B.
    for attempt in (
        KEY,                        # first real 25, not a reset-fill 00
        (0, 1),                     # forced lock
        (0, 0x26, 0x5A, 0x3C),      # wrong first change
        (0, 0x25, 0x5B, 0x3C),      # wrong middle
        (0, 0x25, 0x5A, 0x3D),      # wrong final
        (0, 0x25, 0, *KEY),         # zero mid-key
    ):
        await reset_hex(dut, attempt[0])
        await check_picture(dut, 0, *symbols(*attempt[1:], 0x90))
        await check_picture(dut, 0x90, *symbols(0, *KEY, 0x90))
        await check_picture(dut, 0x90)

    # A B reset unlocks another attempt. Check every extended literal in
    # the tag range at RTL, with a focused subset at gates (V10).
    await reset_hex(dut, 0)
    await check_picture(dut, 0, *symbols(*KEY, 0x91))
    tags = (0xC0, 0xFF) if GATES else range(0xC0, 0x100)
    literals = (0x91, 0x92, *tags)
    try:
        for visible, following in zip(literals, (*literals[1:], 0x90)):
            dut.bulk_hex.value = int(0xC0 < visible < 0xFF)
            await check_picture(dut, visible, *symbols(following))
        await check_picture(dut, None)  # still extended, not raw
    finally:
        dut.bulk_hex.value = 0
        dut.check_hex.value = 0


def at_commit(offset, level):
    # First capture at E, qualified change at E+5 (spec Host and commit timing).
    return change(COMMIT + offset - 5, level)


@cocotb.test()
async def test_graphics_entry_exit(dut):
    """V2/V7: deliberately early changes probe both sides of the cutoff."""
    await start_hex(dut, 0)
    # Free same-edge BEGIN waits. At its eventual commit an EXIT is consumed,
    # not queued. A repeated 00 cannot escape the resulting black session.
    await check_picture(dut, 0, *symbols(*KEY), at_commit(0, 0x90))
    await check_picture(dut, 0x3C, at_commit(0, 0))
    await check_picture(dut, None, *symbols(0))

    # ADR 0001 / F4.3 recovery from held 00: drain >20 ms, force a change,
    # then EXIT. The coincident BEGIN is also consumed, not replayed.
    await check_picture(dut, None, change(100_000, 1), change(100_064, 0),
                        at_commit(0, 0x90))
    await check_picture(dut, 0)
    await check_picture(dut, 0, *symbols(0x90, 0x91))
    await check_picture(dut, 0x91, at_commit(-1, 0x90))

    # A free same-edge EXIT waits too. A literal arriving while it waits
    # must not replace the 00, even when held across another commit.
    await check_picture(dut, None, at_commit(0, 0))
    await check_picture(dut, None, *symbols(0x2A))
    await check_picture(dut, 0)
    await check_picture(dut, 0, at_commit(1, 0x90))
    await check_picture(dut, 0, at_commit(-1, 0))
    await check_picture(dut, None)

    # A fresh BEGIN inside graphics also freezes its request. Ignore early
    # EXIT, then recover with 01 already held and a fresh EXIT at commit-1.
    await check_picture(dut, None, *symbols(1, 0x90, 0))
    await check_picture(dut, None, *symbols(1))
    await check_picture(dut, None, *symbols(1), at_commit(-1, 0))
    # At commit+1 the new session accepts EXIT, unlike the coincident case.
    await check_picture(dut, 0, *symbols(0x90), at_commit(1, 0))
    await check_picture(dut, None)
    await check_picture(dut, 0, at_commit(1, 0x90))

    # Reset B with BEGIN outstanding, then with EXIT outstanding. The next
    # complete picture is 00 and a first real 90 must again be literal.
    await reset_hex(dut, 0x90)
    await check_picture(dut, 0)
    await check_picture(dut, 0x90)
    await reset_hex(dut, 0)
    await check_picture(dut, 0, *symbols(*KEY, 0x90))
    await check_picture(dut, None, at_commit(1, 0))
    await reset_hex(dut, 0x90)
    await check_picture(dut, 0)
    await check_picture(dut, 0x90)

    # ADR 0001: deliberately lose a symbol during BEGIN, then follow normal
    # software pacing. Drain, EXIT and re-entry each get nearly two refreshes
    # (>33 ms); neutral 01 gets at least 64 clocks (>2 us), even if repeated.
    for held in (0x00, 0x01):
        await reset_hex(dut, 0)
        await check_picture(dut, 0, *symbols(*KEY, 0x90, held))
        await check_picture(dut, None)
        await check_picture(dut, None, *symbols(0x01, 0x00))
        await check_picture(dut, 0)
        await check_picture(dut, 0, *symbols(0x90))
        await check_picture(dut, None)
    dut.check_hex.value = 0


@cocotb.test()
async def test_cpu_qualification(dut):
    """V2 / F4.4: pin timing relative to the free (0,480) commit."""
    await start_hex(dut, 0x2A)  # First real level is nonzero.
    await check_picture(dut, 0)

    # First sampled at E, consumed at E+5. Only the first of these three
    # changes is early enough for the commit in its own refresh.
    await check_picture(dut, 0x2A, change(COMMIT - 6, 0x80, 1_500))
    await check_picture(dut, 0x80, change(COMMIT - 5, 0xBA, 17_000))
    await check_picture(dut, 0x80)
    await check_picture(dut, 0xBA, change(COMMIT - 4, 0xFF, 3_500))
    await check_picture(dut, 0xBA)

    # Deliberately short pulses: a premature acceptance could reach this
    # commit, but a newly qualified return to FF could not hide it.
    for width in (1, 2, 3):
        await check_picture(dut, 0xFF, change(COMMIT - 2 - width, 0x33),
                            change(COMMIT - 2, 0xFF))
    # Split the transition around a sample by <1T. The temporary 0F must
    # not qualify by itself or contribute samples to the whole-byte 00.
    await check_picture(dut, 0xFF, change(COMMIT - 6, 0x0F, 12_000),
                        change(COMMIT - 6, 0x00, -12_000))
    await check_picture(dut, 0xFF)

    # Exactly four samples of 11, then replacement already on the wires.
    await check_picture(dut, 0, change(COMMIT - 6, 0x11), change(COMMIT - 2, 0x2A))
    await check_picture(dut, 0x11)
    # Several ordinary symbols (>2 us each) supersede one another; a held
    # result and repeated writes of that level survive multiple commits.
    await check_picture(dut, 0x2A, change(100, 0x12), change(152, 0x34),
                        change(204, 0x56), change(256, 0x56))
    for _ in range(3):
        await check_picture(dut, 0x56)
    dut.check_hex.value = 0


if not GATES:
    @cocotb.test()
    async def test_qualified_events(dut):
        """V2: count consumer pulses that would leave an identical VGA image."""
        dut.ena.value = 1
        dut.rst_n.value = 0
        dut.ui_in.value = 0
        dut.uio_in.value = 0
        clock = Clock(dut.clk, PERIOD_PS, unit="ps")
        clock.start(start_high=False)
        for first in (0, 0x25, 0):
            # Reset fill is not a sample even if it equals the first level.
            # A glitch then a return to the accepted value is not a change.
            # The final two words are first captured at E=27 and E=31.
            levels = ([first] * 16 + [first ^ 0xFF] * 3 + [first] * 8
                      + [0x12] * 4 + [0x34] * 16)
            events = {5: first, 32: 0x12, 36: 0x34}
            for edge in range(-3, len(levels)):
                await FallingEdge(dut.clk)
                dut.rst_n.value = int(edge >= 0)
                dut.ui_in.value = levels[edge] if edge >= 0 else 0
                assert await sample(dut) == 0x88
                assert dut.consumed.value == int(edge in events), (
                    f"first={first:02X}, edge={edge}: unexpected event timing"
                )
                if edge in events:
                    assert dut.consumed_byte.value == events[edge]

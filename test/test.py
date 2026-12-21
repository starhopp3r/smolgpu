# SPDX-FileCopyrightText: © 2024 Tiny Tapeout
# SPDX-License-Identifier: Apache-2.0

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


async def reset(dut, clock):
    dut.rst_n.value = 0
    dut.ena.value = 1
    clock.start(start_high=False)
    for _ in range(2):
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

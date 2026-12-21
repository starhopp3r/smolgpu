# SPDX-License-Identifier: Apache-2.0
"""Spec V3: independent preselection traffic; the ASIC is not the programmer."""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer
import pytest

from display_bus import (BusError, Controller, DisplayBus, FLASH, RAM_A, RAM_B,
                         check_access, check_drive, check_overlap, pixel_index)
from test import PERIOD_PS, check_bus


async def start_deselected(dut):
    for pin in (dut.mcu_oe, dut.aux_oe, dut.flash_oe, dut.ram_a_oe, dut.ram_b_oe):
        pin.value = 0
    dut.ui_in.value = 0
    dut.rst_n.value = 0
    dut.ena.value = 0
    Clock(dut.clk, PERIOD_PS, unit="ps").start(start_high=False)
    for _ in range(3):
        await FallingEdge(dut.clk)
    check_bus(dut, oe=0)
    # Pull-ups on CS#/CE#, low SCK bias, undriven DQ on the shared input.
    assert str(dut.uio_in.value).upper() == "11ZZ0ZZ1"


async def reject(mcu, reason, *args, **kwargs):
    with pytest.raises(BusError, match=reason):
        await mcu.send(*args, **kwargs)
    await mcu.bus.abort()


def nibbles(data):
    return [f"{int(digit, 16):04b}" for digit in data.hex()]


@cocotb.test()
async def test_display_bus_models(dut):
    """V3 / ADR 0003: cold SPI, independent memories and recovery."""
    await start_deselected(dut)
    bus = DisplayBus(dut)
    mcu = Controller(bus)
    await reject(mcu, "cold restart", RAM_A, b"\x66")
    await bus.cold()
    await reject(mcu, "invalid SPI", RAM_B, b"\x99")
    await reject(mcu, "clock count", RAM_A, b"\x66\x99")
    await mcu.send(RAM_A, b"\x66")
    await reject(mcu, "reset guard", RAM_A, b"\x99")
    await reject(mcu, "invalid SPI", RAM_A, b"\x35")
    await mcu.send(RAM_A, b"\x99")
    await mcu.reset_ram(RAM_B)
    assert bus.frames == [(chip, cmd, None, 8) for chip in (RAM_A, RAM_B)
                          for cmd in (0x66, 0x99)]

    # Verify provisioned SPI-with-QE, including the full serial address and
    # high-first returns. The host does not use the RAM QPI command here.
    await reject(mcu, "QE", FLASH, b"\x6b")
    bus.flash.qe = True
    await reject(mcu, "read-only", FLASH, b"\x38")
    line = bytes.fromhex("0f 81 24 18 42 5a c3 e7") * 10
    bus.flash.image.update(enumerate(line, 0xFFFB80))
    assert await mcu.read(FLASH, 0xFFFB80) == nibbles(line)
    assert bus.frames[-1] == (FLASH, 0x6B, 0xFFFB80, 200)
    assert mcu.trace[87].dq == "ZZZZ" and mcu.trace[88].dq == "0000"
    assert mcu.trace[91].pre_dq == "0000" and mcu.trace[92].dq == "1111"
    await reject(mcu, "clock count", FLASH, b"\x6b\xff\xfb\x80", dummy=7, returns=160)

    await mcu.send(RAM_A, b"\x35")
    assert (bus.a.mode, bus.b.mode) == ("qpi", "reset")
    await mcu.send(RAM_B, b"\x35")
    assert bus.frames[-2:] == [(RAM_A, 0x35, None, 8), (RAM_B, 0x35, None, 8)]
    await reject(mcu, "invalid QPI", RAM_A, b"\x35", quad=True)

    # Equal scratch addresses outside both pages; unequal contents. The
    # expected per-chip byte shadows are never populated from decoded writes.
    scratch = 0x123450
    golden = {RAM_A: bytes.fromhex("a5 01 02 04 08 10 20 40"),
              RAM_B: bytes.fromhex("3c 80 40 20 10 08 04 02")}
    expected_writes = []
    for chip, pattern in golden.items():
        for i, value in enumerate(pattern):
            address = scratch + i
            payload = b"\x38" + address.to_bytes(3, "big") + bytes([value])
            await mcu.send(chip, payload, quad=True, hold=True)
            assert bus.chips[chip].image[address] == value
            assert bus.retired == expected_writes  # still CE# low
            await mcu.idle()
            expected_writes.append((chip, address, value))
            assert bus.retired == expected_writes
            assert bus.frames[-1] == (chip, 0x38, address, 10)

    for chip, pattern in golden.items():
        assert bus.chips[chip].image == dict(enumerate(pattern, scratch))
        assert await mcu.read(chip, scratch) == nibbles(pattern)
        assert bus.frames[-1] == (chip, 0x0B, scratch, 28)
        assert mcu.trace[25].dq == "ZZZZ" and mcu.trace[26].dq == nibbles(pattern)[0]
        # Capture on the edge scheduling a new fall: old and new must differ.
        row = mcu.trace[28]
        assert [row.pre_dq, row.dq] == nibbles(pattern[:1])
        assert (row.vga, row.out, row.oe) == (0x88, 0xC1, 0)
        dut._log.info("CE mask %02X: pre DQ=%s; settled DQ=%s VGA=%02X out=%02X OE=%02X",
                      chip, *row)
    await reject(mcu, "clock count", RAM_A, b"\x0b\x12\x34\x50", quad=True,
                 dummy=5, returns=16)

    # Interrupt after physical data but before a clean retirement.
    await mcu.send(RAM_B, b"\x38\x12\x34\x50\xde", quad=True, hold=True)
    await bus.abort()
    assert bus.b.image[scratch] == 0xDE and bus.retired == expected_writes
    for chip in (RAM_B, RAM_A):
        await mcu.send(chip, b"\xf5", quad=True)
        assert bus.chips[chip].mode == "spi" and bus.frames[-1] == (chip, 0xF5, None, 2)
        await mcu.reset_ram(chip)
        await mcu.send(chip, b"\x35")
    bus.b.mode = "unknown"  # do not guess F5 after loss of mode knowledge
    await reject(mcu, "cold restart", RAM_B, b"\xf5", quad=True)
    await bus.cold()
    assert (bus.a.mode, bus.b.mode) == ("spi", "spi")
    assert not bus.a.image and not bus.b.image
    await bus.tick()  # release all controller pins
    check_bus(dut, oe=0)


async def switch_drivers(dut, release, acquire, expect_overlap):
    # Sample after both changes, including sub-pixel overlaps. Each event is
    # (time in ps, enable signal, new mask), relative to the same boundary.
    elapsed = 0
    for index, (when, pin, value) in enumerate(sorted((release, acquire))):
        if when > elapsed:
            await Timer(when - elapsed, unit="ps")
        pin.value = value
        await Timer(1, unit="ps")
        elapsed = when + 1
        if expect_overlap and index == 0:
            with pytest.raises(BusError, match="overlap"):
                check_overlap(dut)
        else:
            check_overlap(dut)


async def sweep_turnaround(dut, device, gap):
    """Replay OE boundaries alone, not a transfer. All times in ps (F1.7).

    Device turn-on relative to the first data fall, MCU release skew relative
    to the final address fall. Then stress re-drive 4T after deselection.
    Out-of-window delays are fault injections, not part specifications.
    """
    mask = 0xCB if device.chip == FLASH else 0xFF
    select = 0xC1 ^ device.chip
    for enable, skew, disable, bad_on, bad_off in (
        (0, 0, 5_500, False, False),
        (-1_500, 3_000, 7_000, False, False),
        (-2_000, gap - 1_000, 0, True, False),
        (2_000, 0, 4 * PERIOD_PS + 500, False, True),
    ):
        await FallingEdge(dut.clk)
        dut.mcu_out.value = select
        dut.mcu_oe.value = mask
        device.data.value = 0
        await Timer(1, unit="ps")
        check_overlap(dut)
        await switch_drivers(dut, (skew, dut.mcu_oe, 0xC9),
                             (gap + enable, device.oe, 1), bad_on)
        dut.mcu_out.value = 0xC1
        await switch_drivers(dut, (disable, device.oe, 0),
                             (4 * PERIOD_PS, dut.mcu_oe, mask), bad_off)
        dut.mcu_oe.value = 0
        await Timer(1, unit="ps")


async def check_faults(bus):
    dut = bus.dut
    for phase, right in (("off", 0), ("idle", 0xC9), ("serial", 0xCB),
                         ("quad", 0xFF), ("dummy", 0xC9), ("return", 0xC9)):
        for mask in (0, 0xC9, 0xCB, 0xFF):
            if mask != right:
                with pytest.raises(BusError, match=f"{phase} OE"):
                    check_drive(0xC1, mask, phase)

    for out, mask, reason in ((0xC9, 0xC9, "idle SCK"), (0x01, 0xFF, "multiple selects"),
                              (0xC0, 0xFF, "serial OE"), (0x81, 0xCB, "quad OE")):
        with pytest.raises(BusError, match=reason):
            await bus.tick(out, mask)
        await bus.abort()
    await bus.tick(0x81, 0xFF)
    with pytest.raises(BusError, match="without idle"):
        await bus.tick(0x41, 0xFF)
    await bus.abort()

    # DQ0 changes on the sampling rise instead of being set up while low.
    for select, mask in ((0xC0, 0xCB), (0x81, 0xFF)):
        await bus.tick(select, mask)
        with pytest.raises(BusError, match="DQ changed on SCK rise"):
            await bus.tick(select | 0x08 | 0x02, mask)
        await bus.abort()

    # Re-drive DQ for one cycle during dummy or return, or make the memory
    # start in a released dummy interval (no contention to give it away).
    levels, _, _ = Controller.waveform(RAM_A, b"\x0b\x00\x00\x00", quad=True,
                                       dummy=4, returns=16)
    for stop, mask, reason in ((18, 0xFF, "dummy OE"), (20, 0xC9, "early drive"),
                               (26, 0xFF, "return OE")):
        for level in levels[:stop]:
            await bus.tick(*level)
        if stop == 20:
            await FallingEdge(dut.clk)
            dut.ram_a_oe.value = 1
        with pytest.raises(BusError, match=reason):
            await bus.tick(levels[stop][0], mask)
        await bus.abort()
    await FallingEdge(dut.clk)
    dut.flash_oe.value = 1
    with pytest.raises(BusError, match="late release"):
        await bus.tick(0xC1, 0xC9)
    await bus.abort()

    # Directly probe all four physical pins, not merely an encode/decode loop.
    for nibble, pin in ((8, 5), (4, 4), (2, 2), (1, 1)):
        await FallingEdge(dut.clk)
        dut.ram_b_data.value = nibble
        dut.ram_b_oe.value = 1
        await Timer(1, unit="ps")
        assert int(dut.uio_in.value) == 0xC1 | (1 << pin)
    for value, resolved in ((1, "0001"), (14, "XXXX")):
        dut.flash_data.value = value
        dut.flash_oe.value = 1
        await Timer(1, unit="ps")
        assert str(dut.dq.value).upper() == resolved
        with pytest.raises(BusError, match="overlap on 36"):
            check_overlap(dut)
    await bus.abort()
    await sweep_turnaround(dut, bus.a, 8 * PERIOD_PS)
    await sweep_turnaround(dut, bus.flash, 16 * PERIOD_PS)

    # Simultaneous owner changes can violate break-before-make without a
    # sampled conflict. A separate negative case omits selection reset.
    await bus.tick(0xC1, 0xC9)
    await FallingEdge(dut.clk)
    dut.mcu_oe.value = 0
    dut.ena.value = 1
    with pytest.raises(BusError, match="no released interval"):
        await bus.tick()
    await FallingEdge(dut.clk)
    dut.ena.value = 0
    await bus.tick()
    # After a clean break, an external MCU can reassert even an identical
    # idle value at selection. tick() must not erase that evidence.
    await FallingEdge(dut.clk)
    dut.mcu_out.value = 0xC1
    dut.mcu_oe.value = 0xC9
    dut.ena.value = 1
    with pytest.raises(BusError, match="overlap on C9"):
        await bus.tick()
    await FallingEdge(dut.clk)
    dut.mcu_oe.value = 0
    dut.ena.value = 0
    await bus.tick()
    await FallingEdge(dut.clk)
    dut.ena.value = 1
    dut.rst_n.value = 1
    with pytest.raises(BusError, match="without reset"):
        await bus.tick()
    await FallingEdge(dut.clk)
    dut.ena.value = 0
    dut.rst_n.value = 0
    await bus.tick()


@cocotb.test()
async def test_handoff_monitor(dut):
    """V3: ownership faults must be caught without relying on resolved X."""
    await start_deselected(dut)
    bus = DisplayBus(dut)
    mcu = Controller(bus)
    # Fault injections use a disposable prepared bus. Start cold again for
    # the positive handoff; never rely on the state after malformed traffic.
    await bus.cold()
    for chip in (RAM_A, RAM_B):
        await mcu.reset_ram(chip)
        await mcu.send(chip, b"\x35")
    bus.flash.qe = True
    await check_faults(bus)
    for device in (bus.flash, bus.a, bus.b):
        device.present = False
        returned = await mcu.read(device.chip, 0)
        assert set(returned) == {"ZZZZ"}
        assert pixel_index(returned[0], fetch_valid=True) is None  # not black by fiat
        device.present = True
    assert pixel_index("1101", fetch_valid=True) == 13
    assert pixel_index("1101", fetch_valid=False) == 0  # oracle only, not a DUT miss

    await bus.cold()
    for chip in (RAM_A, RAM_B):
        await mcu.reset_ram(chip)
    bus.flash.image[0] = 0x91
    assert (await mcu.read(FLASH, 0))[:2] == ["1001", "0001"]
    for chip, value in ((RAM_A, 0x5A), (RAM_B, 0xA5)):
        await mcu.send(chip, b"\x35")
        await mcu.send(chip, b"\x38\x00\x40\x00" + bytes([value]), quad=True)
    for chip, value in ((RAM_A, 0x5A), (RAM_B, 0xA5)):
        assert (await mcu.read(chip, 0x4000))[:2] == nibbles(bytes([value]))

    for front, back in ((RAM_A, RAM_B), (RAM_B, RAM_A)):
        check_access("graphics", front, back, 0x38)
        check_access("graphics", front, front, 0x0B)
        for chip in (front, FLASH):
            with pytest.raises(BusError, match="illegal"):
                check_access("graphics", front, chip, 0x38)

    # Break before make. This part observes the real DUT, not proxy levels.
    await mcu.idle()
    await bus.tick()
    assert str(dut.uio_in.value).upper() == "11ZZ0ZZ1"
    await FallingEdge(dut.clk)
    dut.ena.value = 1
    for _ in range(3):
        row = await bus.tick()
        assert (row.vga, row.out, row.oe) == (0x88, 0xC1, 0xC9)
    assert bus.a.mode == bus.b.mode == "qpi"  # B reset is not a memory reset
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    for _ in range(16):
        row = await bus.tick()
        assert (row.vga, row.out, row.oe) == (0x88, 0xC1, 0xC9)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 0
    await bus.tick()
    for equal in (True, False):
        await FallingEdge(dut.clk)
        dut.aux_out.value = 0xC1 if equal else 0
        dut.aux_oe.value = 0xC9
        with pytest.raises(BusError, match="overlap on C9"):
            await bus.tick()
        dut.aux_oe.value = 0
    with pytest.raises(BusError, match="overlap on C9"):
        await mcu.idle()  # even the same C1 is unsafe
    await bus.abort()
    await FallingEdge(dut.clk)
    dut.ena.value = 0
    await bus.tick()
    check_bus(dut, oe=0)
    await mcu.send(RAM_A, b"\xf5", quad=True)
    assert bus.a.mode == "spi" and bus.b.mode == "qpi"
    await bus.tick()

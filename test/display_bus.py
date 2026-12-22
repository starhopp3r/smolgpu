# SPDX-License-Identifier: Apache-2.0
"""Pin-side display Pmod subset, not an ASIC initialization sequence.

ADR 0003 and research F1.2-7/F5.1-2: mode 0, MSB first, launch on falls.
Only the project's burst sizes are checked. Sparse, preloaded images and
simulated guards do not establish power-up, electrical margins, or vendor
support for these bursts or the flash clock change.
"""

from typing import NamedTuple

from cocotb.triggers import ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time


FLASH, RAM_A, RAM_B = 0x01, 0x40, 0x80
IDLE, SCK, DQ = 0xC1, 0x08, 0x36
CONTROL, SERIAL, QUAD = 0xC9, 0xCB, 0xFF


class BusError(AssertionError):
    """A protocol or ownership violation, including deliberate test faults."""


class Frame(NamedTuple):
    chip: int
    opcode: int
    address: int | None
    clocks: int


class Sample(NamedTuple):
    pre_dq: str                 # Capture input, BEFORE the pixel edge
    dq: str                     # Settled pins, AFTER outputs/device response
    vga: int
    out: int
    oe: int


def pixel_index(pre_dq, *, fetch_valid):
    """Renderer oracle: only internal invalidity mandates black (spec V3)."""
    if not fetch_valid:
        return 0
    return None if set(pre_dq) - {"0", "1"} else int(pre_dq, 2)


def check_overlap(dut):
    # Resolution alone misses two drivers outputting the SAME bit value.
    driven = 0
    hosts = (dut.uio_oe, dut.mcu_oe, dut.aux_oe)
    memories = (dut.flash_oe, dut.ram_a_oe, dut.ram_b_oe)
    masks = [int(pin.value) for pin in hosts]
    masks.extend(DQ for pin in memories if pin.value)
    for enabled in masks:
        if driven & enabled:
            raise BusError(f"driver overlap on {driven & enabled:02X}")
        driven |= enabled


def check_drive(out, oe, phase):
    expected = {"off": 0, "idle": CONTROL, "serial": SERIAL, "quad": QUAD,
                "dummy": CONTROL, "return": CONTROL, "cold": QUAD}[phase]
    if oe != expected:
        raise BusError(f"{phase} OE {oe:02X}, expected {expected:02X}")
    if phase in ("off", "idle", "cold") and out != IDLE:
        raise BusError(f"{phase} output {out:02X}, expected C1")
    if phase != "off" and out & DQ & ~oe:
        raise BusError("unused output bits not zero")


def check_access(source, front, chip, opcode):
    """Expected visible state is supplied by the pin test, not by the DUT."""
    if source == "video" and chip == FLASH and opcode == 0x6B:
        return
    if source == "graphics" and chip in (RAM_A, RAM_B):
        if opcode == (0x0B if chip == front else 0x38):
            return
    raise BusError(f"illegal {source} access: select {chip:02X} opcode {opcode:02X}")


class Memory:
    """Decode only selected pin traffic; the stimulus never supplies a frame."""

    def __init__(self, chip, data, oe):
        self.chip, self.data, self.oe = chip, data, oe
        self.image = {}
        self.present = True
        self.guard_until = 0

    def select(self):
        if get_sim_time(unit="ps") < self.guard_until:
            raise BusError("reset guard shorter than 100 ns")
        self.count = self.word = 0
        self.opcode = self.address = self.read_at = None

    def rise(self, pre_dq, dq):
        # Header and write data must precede the rising SCK edge. Dummy and
        # external return data are not part of this transmitter check.
        if (self.address is None or self.opcode == 0x38) and pre_dq != dq:
            raise BusError("DQ changed on SCK rise")
        self.count += 1
        if self.address is None:
            if self.quad:
                self.word = (self.word << 4) | int(dq)
            else:
                self.word = (self.word << 1) | int(dq[0])
            bits = self.count * (4 if self.quad else 1)
            if bits == 8:
                self.opcode = self.word
                self.command()
            if bits == 32:
                self.address = self.word & 0xFFFFFF
        elif self.opcode == 0x38:
            self.word = (self.word << 4) | int(dq)
            if self.count == 10 and self.present:
                # Physical mutation can survive an abort. Not a retirement.
                self.image[self.address] = self.word & 255

    def fall(self):
        if self.read_at is not None and self.count >= self.read_at and self.present:
            index = self.count - self.read_at
            byte = self.image.get(self.address + index // 2, 0)
            self.data.value = byte & 15 if index % 2 else byte >> 4
            self.oe.value = 1

    def finish(self):
        if self.opcode is None or self.count != self.length:
            raise BusError(f"wrong clock count: {self.count} for {self.opcode!r}")
        return Frame(self.chip, self.opcode, self.address, self.count)


class Flash(Memory):
    # SPI command mode. QE is a provisioning input, never an ASIC command.
    quad = False
    qe = False

    def command(self):
        if self.opcode != 0x6B:
            raise BusError("flash is read-only: expected SPI 6B")
        if not self.qe:
            raise BusError("flash QE not verified")
        self.read_at = 32 + 8
        self.length = self.read_at + 160


class Ram(Memory):
    mode = "unknown"

    @property
    def quad(self):
        return self.mode == "qpi"

    def command(self):
        if not self.quad:
            allowed = {"spi": (0x66,), "armed": (0x99,), "reset": (0x35, 0x66)}
            if self.opcode not in allowed[self.mode]:
                raise BusError(f"invalid SPI command {self.opcode:02X} in {self.mode}")
            self.length = 8
        elif self.opcode == 0xF5:
            self.length = 2
        elif self.opcode == 0x0B:
            self.read_at = 2 + 6 + 4
            self.length = self.read_at + 16
        elif self.opcode == 0x38:
            self.length = 10
        else:
            raise BusError(f"invalid QPI command {self.opcode:02X}")

    def finish(self):
        frame = super().finish()
        modes = {0x66: "armed", 0x99: "reset", 0x35: "qpi", 0xF5: "spi"}
        if self.opcode in modes:
            self.mode = modes[self.opcode]
        if self.opcode in (0x66, 0x99):
            self.guard_until = get_sim_time(unit="ps") + 100_000
        return frame


class DisplayBus:
    """Walk the resolved pins once per pixel, with or without an MCU driver."""

    def __init__(self, dut):
        self.dut = dut
        self.flash = Flash(FLASH, dut.flash_data, dut.flash_oe)
        self.a = Ram(RAM_A, dut.ram_a_data, dut.ram_a_oe)
        self.b = Ram(RAM_B, dut.ram_b_data, dut.ram_b_oe)
        self.chips = {device.chip: device for device in (self.flash, self.a, self.b)}
        self.active = None
        self.high = False
        self.frames = []
        self.retired = []
        self.owner = None
        self.source, self.front = "hex", RAM_A

    def monitor(self, controller, cold):
        dut = self.dut
        check_overlap(dut)
        ena = bool(dut.ena.value)
        owner = "asic" if ena else "mcu" if controller else None
        if self.owner and owner and self.owner != owner:
            raise BusError("no released interval between owners")
        if ena and self.owner != "asic" and dut.rst_n.value:
            raise BusError("ASIC selected without reset")
        if dut.aux_oe.value or (owner != "mcu" and dut.mcu_oe.value):
            raise BusError("host driver not released")
        if not ena:
            check_drive(int(dut.uio_out.value), int(dut.uio_oe.value), "off")
        # A sampled B reset or deselection can truncate even a high SCK.
        # Do not count the resulting CE# release as a successful retirement.
        if self.owner == "asic" and (not ena or not dut.rst_n.value):
            if self.active:
                self.active.oe.value = 0
                self.active = None
            self.high = False
        self.owner = owner
        pins = int(dut.controls.value)
        selected = IDLE & ~pins
        high = bool(pins & SCK)
        if selected and selected not in self.chips:
            raise BusError("multiple selects")
        if high and not selected:
            raise BusError("idle SCK high")
        if self.active and selected and self.active.chip != selected:
            raise BusError("select changed without idle")
        if bool(selected) != bool(self.active) and (high or self.high):
            raise BusError("select changed with SCK high")

        phase = "cold" if cold else "idle"
        if selected:
            device = self.chips[selected]
            if isinstance(device, Ram) and device.mode == "unknown":
                raise BusError("unknown RAM mode: cold restart required")
            phase = "quad" if device.quad else "serial"
            if self.active and device.opcode in (0x6B, 0x0B):
                header, waits = (32, 8) if selected == FLASH else (8, 4)
                if device.count >= header:
                    phase = "return" if device.count >= header + waits else "dummy"
        if ena:
            if not dut.rst_n.value:
                phase = "idle"
            check_drive(int(dut.uio_out.value), int(dut.uio_oe.value), phase)
        elif controller:
            check_drive(int(dut.mcu_out.value), int(dut.mcu_oe.value), phase)
        return selected, high

    def observe(self, selected, high):
        dut = self.dut
        if self.active is not None and not selected:
            device = self.active
            device.oe.value = 0
            self.active = None
            frame = device.finish()
            self.frames.append(frame)
            if frame.opcode == 0x38:
                self.retired.append((frame.chip, frame.address, device.word & 255))
        elif selected:
            if self.active is None:
                self.active = self.chips[selected]
                self.active.select()
            if high and not self.high:
                self.active.rise(dut.pre_dq.value, dut.dq.value)
                if self.owner == "asic" and self.active.opcode is not None:
                    check_access(self.source, self.front, selected, self.active.opcode)
            if self.high and not high:
                self.active.fall()
        self.high = high

    async def tick(self, out=None, oe=0, *, cold=False, sync_only=False):
        dut = self.dut
        await RisingEdge(dut.clk)
        # Do not race the Verilog pre_dq sampler with the controller's launch.
        await Timer(1, unit="ps")
        # Check the existing drivers BEFORE the next stimulus can clear a
        # stray MCU enable. monitor() checks again after the change settles.
        check_overlap(dut)
        if dut.ena.value and dut.mcu_oe.value:
            raise BusError("host driver not released")
        dut.mcu_out.value = out if out is not None else 0
        dut.mcu_oe.value = oe
        await Timer(1, unit="ps")  # settle continuous drivers after VPI writes
        selected, high = self.monitor(out is not None, cold)
        self.observe(selected, high)
        await ReadOnly()
        check_overlap(dut)
        for device in self.chips.values():
            if device.oe.value:
                start = 40 if device.chip == FLASH else 12
                if (self.active != device or device.opcode not in (0x6B, 0x0B)
                        or device.count - int(high) < start):
                    raise BusError("early drive or late release")
        # An absent device may leave RGB unresolved. Never mask either sync.
        vga = dut.uo_out.value
        pins = (int(vga[7]) << 7 | int(vga[3]) << 3) if sync_only else int(vga)
        return Sample(str(dut.pre_dq.value).upper(), str(dut.dq.value).upper(),
                      pins, int(dut.uio_out.value), int(dut.uio_oe.value))

    async def abort(self):
        """Discard an injected malformed frame, not any physical writes."""
        await RisingEdge(self.dut.clk)
        for device in self.chips.values():
            device.oe.value = 0
        self.dut.mcu_oe.value = 0
        self.active = self.owner = None
        self.high = False
        await ReadOnly()

    async def cold(self):
        # Model only the digital wait, not a supply ramp. No clock/select
        # transitions; DQ low here, not during flash SPI operation (F1.5).
        await self.tick(IDLE, QUAD, cold=True)
        assert self.dut.uio_in.value == IDLE
        await Timer(150, unit="us")
        for ram in (self.a, self.b):
            ram.mode = "spi"
            ram.image.clear()
        await self.tick(IDLE, CONTROL)


class Controller:
    """Independent preselection stimulus. No access to decoded device state."""

    def __init__(self, bus):
        self.bus = bus

    async def idle(self, cycles=1):
        for _ in range(cycles):
            await self.bus.tick(IDLE, CONTROL)

    async def reset_ram(self, chip):
        for opcode in (0x66, 0x99):
            await self.send(chip, bytes([opcode]))
            await self.idle(2)  # including CE# release: 3T > 100 ns

    @staticmethod
    def waveform(chip, payload, *, quad=False, dummy=0, returns=0):
        """Build controller (output, OE) pairs independently of the models."""
        select = IDLE ^ chip
        width = 4 if quad else 1
        oe = QUAD if quad else SERIAL
        levels = []
        if not payload:
            raise ValueError("expected at least an opcode")
        for byte in payload:
            for shift in range(8 - width, -1, -width):
                bits = (byte >> shift) & ((1 << width) - 1)
                low = select | ((bits & 12) << 2) | ((bits & 3) << 1)
                setup = 1 if levels else (9 if chip == FLASH else 3)
                levels.extend([(low, oe)] * setup)
                levels.append((low | SCK, oe))
        levels.extend([(select, CONTROL), (select | SCK, CONTROL)] * dummy)
        first = len(levels)
        half = 2 if chip == FLASH else 1
        levels.extend(([(select, CONTROL)] * half + [(select | SCK, CONTROL)] * half) * returns)
        levels.extend([(select, CONTROL) if returns else (low, oe)] * 2)
        return levels, first, half

    async def send(self, chip, payload, *, quad=False, dummy=0, returns=0, hold=False):
        """Send arbitrary bytes MSB first. Sample RAM at 2T, flash at 3T."""
        levels, first, half = self.waveform(chip, payload, quad=quad, dummy=dummy, returns=returns)
        self.trace = [await self.bus.tick(*level) for level in levels]
        if not hold:
            await self.idle()
        return [self.trace[first + half + 1 + i * 2 * half].pre_dq for i in range(returns)]

    async def read(self, chip, address):
        flash = chip == FLASH
        payload = bytes([0x6B if flash else 0x0B]) + address.to_bytes(3, "big")
        return await self.send(chip, payload, quad=not flash, dummy=8 if flash else 4,
                               returns=160 if flash else 16)

# SPDX-License-Identifier: Apache-2.0
"""Accelerated V5–V7 trials on tb.v's display DUT, not full raster evidence."""

import csv
from hashlib import sha256
import random

from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

import rgbi
from display_bus import CONTROL, IDLE, RAM_A, RAM_B, Controller, DisplayBus, Frame
from test import COMMIT, KEY, PERIOD_PS, expected_vga
from test_flash import VGA
from test_front import PREFETCH
from test_writes import FOLDER


IDLE_PINS = (IDLE, CONTROL)
HEX_ZERO = 'hex 00'  # None means graphics with no valid front.


class FaultBus:
    """Skip idle raster time, never the link, parser, writes or page priming."""

    def __init__(self, dut, name, seed):
        self.dut = dut
        self.bus = DisplayBus(dut)
        self.bus.a.mode = self.bus.b.mode = 'qpi'
        self.name, self.seed = name, seed
        self.rng = random.Random(seed)
        self.shadow = {}
        for chip in (RAM_A, RAM_B):
            page = bytearray(self.rng.randbytes(rgbi.PAGE_BYTES))
            self.shadow[chip] = page
            self.bus.chips[chip].image.update(enumerate(page))
        self.front = None
        self.flips = self.faults = 0
        self.trial = 'startup'
        self.clock = Clock(dut.clk, PERIOD_PS, unit='ps', impl='gpi')

    @property
    def back(self):
        return RAM_A if self.front == RAM_B else RAM_B

    async def __aenter__(self):
        self.file = (FOLDER / f'{self.name}.csv').open('w', newline='')
        self.log = csv.writer(self.file)
        self.log.writerow(('trial', 'event', 'chip', 'opcode', 'address', 'data', 'clocks',
                           'fault_trials', 'flips', 'sha256_A', 'sha256_B'))
        self.dut.accelerated.value = 1
        self.dut.ena.value = 1
        self.dut.rst_n.value = self.dut.ui_in.value = 0
        self.clock.start(start_high=False)
        await self.reset()
        return self

    async def __aexit__(self, *exc):
        self.file.close()
        await FallingEdge(self.dut.clk)
        self.dut.accelerated.value = self.dut.bulk_hex.value = 0
        self.dut.ram_a_oe.value = self.dut.ram_b_oe.value = self.dut.flash_oe.value = 0
        self.dut._log.info('%s accelerated, seed %04X: %d decoded writes, %d rejected trials, %d flips',
                           self.name, self.seed, len(self.bus.retired), self.faults, self.flips)

    async def reset(self):
        await FallingEdge(self.dut.clk)
        self.dut.ena.value = 1
        self.dut.rst_n.value = self.dut.ui_in.value = 0
        for _ in range(3):
            row = await self.bus.tick()
            assert (row.vga, row.out, row.oe) == (0x88, IDLE, CONTROL)
        await FallingEdge(self.dut.clk)
        self.dut.rst_n.value = 1
        self.front, self.bus.front = None, RAM_A
        self.bus.source = 'hex'
        await self.send(0, *KEY)

    async def jump(self, pos):
        assert self.bus.active is None
        await FallingEdge(self.dut.clk)
        self.dut.wrap_pos.value = pos

    async def send(self, *symbols):
        # Deliberate 8T stress changes, not normal software pacing. Finish
        # before x638 on a blank line, with room for a separate cutoff probe.
        await self.jump(500 * 800 + 638 - 8 * len(symbols))
        for i, symbol in enumerate(symbols):
            if i:
                await FallingEdge(self.dut.clk)
            self.dut.ui_in.value = symbol
            for _ in range(8):
                row = await self.bus.tick()
                assert (row.out, row.oe) == IDLE_PINS, (self.trial, symbol, row)

    async def opportunity(self, expected=None, *, event=None):
        """Immediately after send(). Qualify optional (x, token) at E+5."""
        levels = [IDLE_PINS] * 42  # x638..679, including the entire select
        if expected is not None:
            chip, address, value = expected
            assert chip == self.back and address % 128 < 80
            payload = b'\x38' + address.to_bytes(3, 'big') + bytes([value])
            levels[14:38] = Controller.waveform(chip, payload, quad=True)[0]
        before = len(self.bus.retired)
        for x, pins in enumerate(levels, 638):
            if event and x == event[0] - 5:
                await FallingEdge(self.dut.clk)
                self.dut.ui_in.value = event[1]
            row = await self.bus.tick()
            assert (row.out, row.oe) == pins, (self.trial, x, row, pins)
            assert row.vga == expected_vga(x, 500)
            assert len(self.bus.retired) == before + int(expected is not None and x >= 676)
        if expected is not None:
            actual = self.bus.retired[-1]
            frame = self.bus.frames[-1]
            self.log.writerow((self.trial, 'retire', f'{actual[0]:02X}', f'{frame.opcode:02X}',
                               f'{actual[1]:06X}', f'{actual[2]:02X}', frame.clocks))
            assert actual == expected and frame == Frame(chip, 0x38, address, 10)
            self.shadow[chip][address] = value

    async def commit(self, front, *, event=None):
        """Probe commit ±1, then identify the visible source from its pins."""
        await self.jump(COMMIT - 10)
        for offset in range(-10, 3):
            if event and offset == event[0] - 5:
                await FallingEdge(self.dut.clk)
                self.dut.ui_in.value = event[1]
            row = await self.bus.tick()
            assert (row.vga, row.out, row.oe) == (0x88, IDLE, CONTROL)
        await self.probe(front)

    async def probe(self, front):
        await self.jump(PREFETCH)
        valid = front in self.shadow
        self.bus.source = 'hex' if front == HEX_ZERO else 'graphics'
        self.bus.front = front if valid else RAM_A
        before = len(self.bus.frames)
        for x in range(-30, 31):
            row = await self.bus.tick()
            if not valid:
                assert (row.out, row.oe) == IDLE_PINS, (self.trial, x, row)
            code = self.shadow[front][x // 4] >> 4 if valid and x >= 0 else 0
            assert row.vga == VGA[code], (self.trial, x, row, code)
        expected = [Frame(front, 0x0B, 0, 28)] if valid else []
        assert self.bus.frames[before:] == expected, (self.trial, front)
        if not valid:
            # Distinguish hex 00 from an invalid front AND a leaked 90 or 01.
            for x, y in ((160, 96), (128, 256), (352, 256)):
                await self.jump(y * 800 + x)
                row = await self.bus.tick()
                assert (row.vga, row.out, row.oe) == (0xEE if front == HEX_ZERO else 0x88, IDLE, CONTROL)
        elif front != self.front:
            self.flips += 1
        self.front = front if valid else None
        hashes = []
        for chip, page in self.shadow.items():
            image = self.bus.chips[chip].image
            assert image == dict(enumerate(page)), (self.trial, chip)
            hashes.append(sha256(page).hexdigest())
        self.log.writerow((self.trial, 'probe', front, '', '', '', '', self.faults, self.flips, *hashes))

    async def replace(self):
        """BEGIN and retire an independently generated full replacement, then swap."""
        await self.send(0x90)
        await self.commit(self.front)
        chip = self.back
        data = self.rng.randbytes(9600)
        for i, value in enumerate(data):
            if i in (1, 9599):  # retain both ends and the adversarial windows
                await FallingEdge(self.dut.clk)
                self.dut.bulk_hex.value = int(i == 1)
            await self.send(0xA0 | value >> 4, 0xB0 | (value & 15))
            await self.opportunity((chip, 128 * (i // 80) + i % 80, value))
        await self.send(0x91)
        await self.commit(chip)

    async def locked(self):
        """A complete pair, new PATCH and PRESENT must not repair a fault."""
        await self.send(0xA6, 0xB7)
        await self.opportunity()
        await self.send(0x92, 0xC0, 0xD0, 0xE0, 0xF0, 0xAF, 0xBE)
        await self.opportunity()
        await self.send(0x91)
        self.faults += 1
        await self.commit(self.front)
        await self.commit(self.front)  # no delayed swap on a held request

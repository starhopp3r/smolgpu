# SPDX-License-Identifier: Apache-2.0
"""Offline spec V8 / ADR 0002 vectors, not RTL or gate-level tests."""

from hashlib import sha256
import json
from pathlib import Path
import random
import subprocess
from tempfile import TemporaryDirectory
import unittest

import pack_media
import rgbi


SEED = 0x52474249

# Literal RGB888 oracle, not the packer's palette (spec Image layouts / F5.3).
COLORS = [bytes.fromhex(c) for c in (
    '000000 555555 0000aa 5555ff 00aa00 55ff55 00aaaa 55ffff '
    'aa0000 ff5555 aa00aa ff55ff aaaa00 ffff55 aaaaaa ffffff'
).split()]


class Offline(unittest.TestCase):
    def test_rgbi_roundtrip(self):
        rng = random.Random(SEED)
        original = rng.randbytes(15360)
        frames = [rgbi.pattern(n) for n in (0, 1, 256, 1023)]
        frames.append(bytes(rng.randrange(16) for _ in range(19200)))
        for frame in frames:
            slot = rgbi.pack_slot(frame)
            page = rgbi.pack_ram(frame, original)
            self.assertEqual((len(slot), len(page)), (16384, 15360))
            # Walk every wire byte independently of the two decoders. Check
            # the unused tail of EVERY row, not just the last address.
            payload = bytearray()
            for y in range(120):
                row = frame[160*y:160*y+160]
                base = y * 128
                flash = bytes(a * 16 + b for a, b in zip(row[::2], row[1::2]))
                ram = bytes(16 * row[g+k] + row[g+k+8]
                            for g in range(0, 160, 16) for k in range(8))
                self.assertEqual(slot[base:base+128], flash + bytes(48))
                self.assertEqual(page[base:base+128], ram + original[base+80:base+128])
                payload.extend(ram)
            self.assertEqual(slot[15360:], bytes(1024))
            self.assertEqual(rgbi.ram_payload(page), payload)
            for decoded in (rgbi.decode_slot(slot), rgbi.decode_ram(page)):
                self.assertEqual(decoded, frame)
                self.assertEqual(rgbi.preview(decoded), b'P6\n160 120\n255\n' +
                                 b''.join(COLORS[p] for p in frame))

        ramp = bytes(range(16)) * 1200
        self.assertEqual(rgbi.pack_slot(ramp)[:8], bytes.fromhex('01 23 45 67 89 AB CD EF'))
        self.assertEqual(rgbi.pack_ram(ramp, original)[:8], bytes.fromhex('08 19 2A 3B 4C 5D 6E 7F'))
        raw = bytes.fromhex('0F 81') + bytes(16382)
        self.assertEqual(rgbi.decode_slot(raw)[:4], bytes([0, 15, 8, 1]))
        for bad in (ramp[:-1], ramp + b'\0', ramp[:-1] + b'\x10'):
            with self.assertRaises(ValueError):
                rgbi.pack_slot(bad)
            with self.assertRaises(ValueError):
                rgbi.pack_ram(bad, original)
        for decode in (rgbi.decode_ram, rgbi.decode_slot):
            with self.assertRaises(ValueError):
                decode(bytes(9600))

    def test_quantization(self):
        # Distance oracle enumerates all 16 literal colors. Exact ties at
        # (85,0,0) and (170,85,85) must resolve to 0 and 1, not 8 and 9.
        rng = random.Random(SEED)
        rgb = b''.join(COLORS) + bytes([85, 0, 0, 170, 85, 85]) + rng.randbytes(3*(19200-18))
        expected = bytearray()
        for pos in range(0, len(rgb), 3):
            r, g, b = rgb[pos:pos+3]
            errors = [(r-x)**2 + (g-y)**2 + (b-z)**2 for x, y, z in COLORS]
            expected.append(errors.index(min(errors)))
        self.assertEqual(expected[:18], bytes(range(16)) + bytes([0, 1]))
        self.assertEqual(rgbi.quantize(rgb), expected)
        self.assertEqual(rgbi.quantize(rgb, 'none'), expected)

        # Just below gray's midpoint: positive thresholds alone reach code 1.
        gray = bytes([42]) * 57600
        self.assertEqual(rgbi.quantize(gray), bytes(19200))
        checker = (bytes([0, 1])*80 + bytes([1, 0])*80)*60
        for _ in range(2):
            self.assertEqual(rgbi.quantize(gray, 'ordered'), checker)
        with self.assertRaises(ValueError):
            rgbi.quantize(rgb, 'random')

    def test_media_frames(self):
        def check(frames, expected):
            frames = list(frames)
            self.assertEqual(len(frames), len(expected))
            for i, frame in enumerate(frames):
                self.assertEqual(frame, expected[i], f'frame {i}')

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Four 30 fps video frames, pixels twice as wide as tall. The
            # display aspect is 2:1, not the 1:1 stored shape. Keep 0 and 2.
            movie = root / 'wide.y4m'
            movie.write_bytes(b'YUV4MPEG2 W4 H4 F30:1 Ip A2:1 C444\n' + b''.join(
                b'FRAME\n' + bytes([y])*16 + bytes([128])*32 for y in (235, 16, 89, 16)))
            bar = bytes(20 * 160)
            check(pack_media.media_frames(movie),
                  [bar + bytes([code])*12800 + bar for code in (15, 1)])

            # Numbered, square-pixel images at 5 fps need three copies each
            # and left/right bars. Reverse creation order deliberately.
            for number, gray in ((1, 255), (0, 42)):
                (root / f'{number}.ppm').write_bytes(b'P6\n2 2\n255\n' + bytes([gray])*12)
            frames = pack_media.media_frames(root / '%d.ppm', framerate=5, dither='ordered')
            white = bytes([15])*120
            checker = bytes([0, 1])*60

            def line(pixels):
                return bytes(20) + pixels + bytes(20)

            check(frames, [(line(checker) + line(checker[::-1]))*60]*3 + [line(white)*120]*3)

    def test_timestamp_rounding(self):
        # Matroska stores 15 fps as 0, 67, 133, 200, ... milliseconds.
        # A full bank must stay in order even when timestamps round up.
        with TemporaryDirectory() as tmp:
            movie = Path(tmp) / 'alternating.mkv'
            subprocess.run([
                'ffmpeg', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'gray',
                '-s', '4x3', '-framerate', '15', '-i', 'pipe:0', '-c:v', 'ffv1', movie,
            ], input=(bytes(12) + b'\xff'*12)*128, check=True)
            frames = list(pack_media.media_frames(movie, limit=256))
            self.assertEqual(len(frames), 256)
            for i, frame in enumerate(frames):
                self.assertEqual(frame, bytes([15 * (i % 2)])*19200, f'frame {i}')

    def test_flash_manifest(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / 'clips.json'
            frames = [rgbi.pattern(n) for n in (1, 2, 3)]
            # Start beyond image2's default search window (indices 0..4).
            for n, frame in enumerate(frames, 1001):
                (root / f'f{n}.ppm').write_bytes(rgbi.preview(frame))
            clip = {'source': 'f%d.ppm', 'framerate': 15, 'start_number': 1001}
            banks = {'0': clip, '1': dict(clip, fill='hold'), '3': clip}
            for mode, spec in [('banks', banks), ('span', clip)]:
                dest = root / mode
                manifest.write_text(json.dumps({mode: spec}))
                pack_media.pack_manifest(manifest, dest)
                image = (dest / 'flash.bin').read_bytes()
                self.assertEqual(len(image), 0x1000000)
                self.assertEqual(image[0x004000:0x004002], b'\x10\x02')
                # Repeating three frames crosses bank boundaries only in span.
                marker = 1 if mode == 'banks' else 2
                self.assertEqual(image[0x400000:0x400002], bytes([0x10, marker]))
                self.assertEqual(image[0xfffbcf], 0x2f)
                self.assertFalse(any(image[0xfffbd0:]))
                report = json.loads((dest / 'report.json').read_text())
                self.assertEqual((report['mode'], report['fps']), (mode, 15))
                self.assertEqual(report['sha256'], sha256(image).hexdigest())
                self.assertEqual(report['length_bytes'], 0x1000000)
                count = 256 if mode == 'banks' else 1024
                self.assertEqual(len(report['ranges']), 1024 // count)
                slots = [rgbi.pack_slot(frame) for frame in frames]
                for bank, region in enumerate(report['ranges']):
                    start, size = bank * 0x400000, count * 16384
                    fill = ('repeat', 'hold', 'black', 'repeat')[bank]
                    length = 0 if fill == 'black' else 3
                    self.assertEqual(region['first_slot'], bank * 256)
                    self.assertEqual(region['offset_bytes'], start)
                    self.assertEqual(region['length_bytes'], size)
                    self.assertEqual(region['slots'], count)
                    self.assertEqual(region['duration_s'], count / 15)
                    self.assertEqual(region['clip_frames'], length)
                    self.assertEqual(region['clip_duration_s'], length / 15)
                    self.assertEqual(region['fill'], fill)
                    self.assertEqual(region['sha256'], sha256(image[start:start+size]).hexdigest())
                    first = bytes(19200) if fill == 'black' else frames[0]
                    self.assertEqual((dest / region['preview']).read_bytes(), rgbi.preview(first))
                    for i in range(count):
                        pos = start + 16384*i
                        expected = bytes(16384) if fill == 'black' else slots[
                            min(i, 2) if fill == 'hold' else i % 3]
                        self.assertEqual(image[pos:pos+16384], expected, f'{mode} slot {i}')

            # Detect a single excess frame *after* conversion, before writing.
            for mode, capacity in [('banks', 256), ('span', 1024)]:
                (root / 'long.y4m').write_bytes(b'YUV4MPEG2 W2 H2 F15:1 Ip A1:1 C444\n' +
                                               (b'FRAME\n' + bytes([128])*12)*(capacity+1))
                long_clip = {'source': 'long.y4m'}
                spec = {'0': long_clip} if mode == 'banks' else long_clip
                manifest.write_text(json.dumps({mode: spec}))
                with self.assertRaisesRegex(ValueError, str(capacity)):
                    pack_media.pack_manifest(manifest, root / 'overflow')
                self.assertFalse((root / 'overflow' / 'flash.bin').exists())

    def test_patch_encoding(self):
        # Spec directed PATCH sequence, two physical pages, B/A/B.
        for row, col, value, symbols in (
            (45, 19, 0xf0, '92 C2 DD E1 F3 AF B0 91'),
            (119, 79, 0x12, '92 C7 D7 E4 FF A1 B2 91'),
            (45, 19, 0x00, '92 C2 DD E1 F3 A0 B0 91'),
        ):
            self.assertEqual(rgbi.encode_patch([(row, col, bytes([value]))]),
                             bytes.fromhex(symbols))
        # Ending exactly at column 79, backward seek, repeated bytes, rewrite.
        runs = [(1, 78, b'\x1b\x1b'), (0, 0, b'\xff'), (1, 79, b'\x81')]
        self.assertEqual(rgbi.encode_patch(runs), bytes.fromhex(
            '92 C0 D1 E4 FE A1 BB A1 BB C0 D0 E0 F0 AF BF C0 D1 E4 FF A8 B1 91'))
        self.assertEqual(len(rgbi.encode_patch([(0, 0, bytes(80))])), 166)
        for row, col in ((-1, 0), (120, 0), (128, 1), (256, 0),
                         (0, -1), (0, 80), (2, 128), (0, 256)):
            with self.subTest(row=row, col=col), self.assertRaises(ValueError):
                rgbi.encode_patch([(row, col, b'\x00')])
        for bad in ([], [(0, 0, b'')], runs + [(9, 9, b'')],
                    [(0, 0, bytes(81))], [(1, 79, bytes(2))]):
            with self.assertRaises(ValueError):
                rgbi.encode_patch(bad)

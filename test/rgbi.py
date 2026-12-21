# SPDX-License-Identifier: Apache-2.0
"""Offline RGBI fixtures. Frames are 160x120 row-major bytes, one code per pixel."""

from functools import lru_cache
from struct import iter_unpack


WIDTH, HEIGHT = 160, 120
STRIDE, USED = 128, 80
PAGE_BYTES = HEIGHT * STRIDE
SLOT_BYTES = 16 * 1024


def pattern(slot):
    """Slot marker, color ramp, moving diagonals and alternating background."""
    if not 0 <= slot < 1024:
        raise ValueError('slot must be 0..1023')
    pixels = bytearray(b'\x02\x0d' * (WIDTH * HEIGHT // 2))
    for y in range(1, HEIGHT - 1):
        pixels[y * WIDTH + (y + slot) % WIDTH] = 15
        pixels[y * WIDTH + (WIDTH - 1 - y - slot) % WIDTH] = 0
    pixels[0], pixels[WIDTH - 1], pixels[-WIDTH], pixels[-1] = 1, 4, 8, 15
    pixels[1:4] = bytes([slot >> 8, (slot >> 4) & 15, slot & 15])
    pixels[16:32] = bytes(range(16))
    return bytes(pixels)


def _check_frame(frame):
    if len(frame) != WIDTH * HEIGHT or not 0 <= min(frame) <= max(frame) <= 15:
        raise ValueError('expected 160x120 RGBI codes in 0..15')


def pack_slot(frame):
    """One headerless flash slot, adjacent pixels, zero row and slot tails."""
    _check_frame(frame)
    slot = bytearray(SLOT_BYTES)
    for y in range(HEIGHT):
        src, dst = y * WIDTH, y * STRIDE
        for col in range(USED):
            slot[dst + col] = frame[src] << 4 | frame[src + 1]
            src += 2
    return bytes(slot)


def pack_ram(frame, page):
    """Replace the visible bytes in a copy of this physical PSRAM page."""
    _check_frame(frame)
    if len(page) != PAGE_BYTES:
        raise ValueError('expected a 15360-byte page')
    result = bytearray(page)
    for start in range(0, len(frame), 16):
        y, x = divmod(start, WIDTH)
        dst = y * STRIDE + x // 2
        high, low = frame[start:start+8], frame[start+8:start+16]
        result[dst:dst+8] = bytes(a << 4 | b for a, b in zip(high, low))
    return bytes(result)


def ram_payload(page):
    """The 9600 bytes to upload in order, excluding all padding."""
    if len(page) != PAGE_BYTES:
        raise ValueError('expected a 15360-byte page')
    return b''.join(page[i:i+USED] for i in range(0, PAGE_BYTES, STRIDE))


def encode_patch(runs):
    """Encode (row, byte column, packed bytes) runs from PATCH through PRESENT."""
    tokens = bytearray([0x92])
    for row, col, data in runs:
        # Check the caller's full integers before extracting either nibble.
        if type(row) is not int or not 0 <= row < HEIGHT:
            raise ValueError('row must be 0..119')
        if type(col) is not int or not 0 <= col < USED:
            raise ValueError('byte column must be 0..79')
        if not isinstance(data, (bytes, bytearray)) or not 1 <= len(data) <= USED - col:
            raise ValueError('expected a nonempty byte run ending within this row')
        tokens.extend((0xc0 | row >> 4, 0xd0 | (row & 15),
                       0xe0 | col >> 4, 0xf0 | (col & 15)))
        for value in data:
            tokens.extend((0xa0 | value >> 4, 0xb0 | (value & 15)))
    if len(tokens) == 1:
        raise ValueError('empty PATCH')
    tokens.append(0x91)
    return bytes(tokens)


# Decode as random-access scanout, not by reversing the packing loops.
# No address or nibble helpers shared with the encoders (ADR 0002).
def decode_slot(slot):
    if len(slot) != SLOT_BYTES:
        raise ValueError('expected a 16 KiB slot')
    return bytes((slot[y * STRIDE + x // 2] >> (0 if x & 1 else 4)) & 15
                 for y in range(HEIGHT) for x in range(WIDTH))


def decode_ram(page):
    if len(page) != PAGE_BYTES:
        raise ValueError('expected a 15360-byte page')
    return bytes((page[y * STRIDE + 8 * (x // 16) + x % 8] >> (0 if x & 8 else 4)) & 15
                 for y in range(HEIGHT) for x in range(WIDTH))


PALETTE = tuple(bytes(85 * (2 * bool(code & bit) + (code & 1)) for bit in (8, 4, 2))
                for code in range(16))


@lru_cache(maxsize=65536)
def _nearest(r, g, b):
    # At fixed intensity the channels are independent. Only two candidates
    # can win: nearest in {0,170} and nearest in {85,255}. Strict > at each
    # midpoint picks the lower bit. Compare (error, code) for the final tie.
    def candidate(i):
        cutoff = 85 + 85 * i
        code = (r > cutoff) * 8 + (g > cutoff) * 4 + (b > cutoff) * 2 + i
        x, y, z = PALETTE[code]
        return (r-x)**2 + (g-y)**2 + (b-z)**2, code

    return min(candidate(0), candidate(1))[1]


BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))


def quantize(rgb, dither='none'):
    """Convert one fitted RGB24 frame to RGBI."""
    if len(rgb) != WIDTH * HEIGHT * 3:
        raise ValueError('expected one 160x120 RGB24 frame')
    pixels = iter_unpack('BBB', rgb)
    if dither == 'none':
        return bytes(_nearest(r, g, b) for r, g, b in pixels)
    if dither != 'ordered':
        raise ValueError('dither must be none or ordered')
    result = bytearray(WIDTH * HEIGHT)
    for pos, pixel in enumerate(pixels):
        y, x = divmod(pos, WIDTH)
        offset = 4 * BAYER[y % 4][x % 4] - 30
        result[pos] = _nearest(*(max(0, min(255, c + offset)) for c in pixel))
    return bytes(result)


def preview(frame):
    """Binary PPM (P6) at logical resolution, from decoded RGBI codes."""
    _check_frame(frame)
    return b'P6\n160 120\n255\n' + b''.join(PALETTE[code] for code in frame)

# SPDX-License-Identifier: Apache-2.0
"""Pack ordered media for the smolgpu display flash (spec V8)."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import rgbi


FPS = 15
BANK_SLOTS = 256
TOTAL_SLOTS = 4 * BANK_SLOTS
RGB_BYTES = rgbi.WIDTH * rgbi.HEIGHT * 3


def media_frames(source, *, framerate=None, start_number=None, dither='none', limit=TOTAL_SLOTS):
    """Read a video or numbered image sequence as ordered RGBI frames."""
    if not 1 <= limit <= TOTAL_SLOTS:
        raise ValueError('invalid clip capacity')
    # Round timestamps to the nearest slot: 67 ms in a 15 fps Matroska
    # stream belongs to slot 1, not 2. Fit by display aspect, then pad in RGB.
    filters = (f'setpts=PTS-STARTPTS,fps={FPS}:round=near,'
               'scale=160:120:force_original_aspect_ratio=decrease:reset_sar=1,'
               'format=rgb24,pad=160:120:(ow-iw)/2:(oh-ih)/2:black')
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror']
    if framerate is not None:
        cmd += ['-f', 'image2', '-framerate', str(framerate)]
    if start_number is not None:
        if framerate is None or type(start_number) is not int or start_number < 0:
            raise ValueError('start_number needs an image framerate and a nonnegative index')
        cmd += ['-start_number', str(start_number), '-start_number_range', '1']
    # One extra converted frame detects overflow without decoding an
    # unbounded input into memory. Never yield a truncated clip.
    cmd += ['-i', str(Path(source).resolve()), '-map', '0:v:0', '-vf', filters,
            '-frames:v', str(limit + 1), '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1']
    data = subprocess.run(cmd, stdout=subprocess.PIPE, check=True).stdout
    if not data or len(data) % RGB_BYTES:
        raise ValueError('empty or incomplete RGB24 clip')
    if len(data) > limit * RGB_BYTES:
        raise ValueError(f'clip exceeds {limit} slots at {FPS} fps')
    for pos in range(0, len(data), RGB_BYTES):
        yield rgbi.quantize(data[pos:pos+RGB_BYTES], dither)


def _write_clip(region, root, clip):
    """Fill exactly one zero-initialized bank or the full span."""
    if not isinstance(clip, dict) or not isinstance(clip.get('source'), str):
        raise ValueError('each clip needs a source path')
    if set(clip) - {'source', 'framerate', 'start_number', 'fill', 'dither'}:
        raise ValueError('unknown clip option')
    fill = clip.get('fill', 'repeat')
    if fill not in ('repeat', 'hold'):
        raise ValueError('fill must be repeat or hold')
    size = rgbi.SLOT_BYTES
    capacity = len(region) // size
    frames = media_frames(root / clip['source'], framerate=clip.get('framerate'),
                          start_number=clip.get('start_number'),
                          dither=clip.get('dither', 'none'), limit=capacity)
    length = 0
    for frame in frames:
        region[length*size:(length+1)*size] = rgbi.pack_slot(frame)
        length += 1
    for i in range(length, capacity):
        copy = i % length if fill == 'repeat' else length - 1
        region[i*size:(i+1)*size] = region[copy*size:(copy+1)*size]
    return length, fill


def pack_manifest(manifest, dest):
    """Create a new output directory only after validating all input clips."""
    manifest, dest = Path(manifest), Path(dest)
    spec = json.loads(manifest.read_text())
    if not isinstance(spec, dict) or set(spec) not in ({'span'}, {'banks'}):
        raise ValueError('specify either span or banks')
    mode = next(iter(spec))
    if mode == 'span':
        clips, count = {'0': spec['span']}, TOTAL_SLOTS
    else:
        clips, count = spec['banks'], BANK_SLOTS
        if not isinstance(clips, dict) or set(clips) - {'0', '1', '2', '3'}:
            raise ValueError('bank keys must be 0..3')

    image = bytearray(TOTAL_SLOTS * rgbi.SLOT_BYTES)
    ranges = []
    for bank in range(TOTAL_SLOTS // count):
        first = bank * count
        start = first * rgbi.SLOT_BYTES
        region = memoryview(image)[start:start + count * rgbi.SLOT_BYTES]
        length, fill = 0, 'black'
        if str(bank) in clips:
            length, fill = _write_clip(region, manifest.parent, clips[str(bank)])
        ranges.append({
            'first_slot': first, 'offset_bytes': start, 'length_bytes': len(region),
            'slots': count, 'duration_s': count / FPS, 'fill': fill,
            'clip_frames': length, 'clip_duration_s': length / FPS,
            'sha256': sha256(region).hexdigest(), 'preview': f'slot-{first:04d}.ppm',
        })

    report = {'mode': mode, 'fps': FPS, 'length_bytes': len(image),
              'sha256': sha256(image).hexdigest(), 'ranges': ranges}
    dest.mkdir(parents=True)
    (dest / 'flash.bin').write_bytes(image)
    (dest / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    for entry in ranges:
        offset = entry['offset_bytes']
        frame = rgbi.decode_slot(image[offset:offset + rgbi.SLOT_BYTES])
        (dest / entry['preview']).write_bytes(rgbi.preview(frame))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path, help='JSON bank or span manifest')
    parser.add_argument('dest', type=Path, help='new directory for image, report and previews')
    args = parser.parse_args()
    try:
        pack_manifest(args.manifest, args.dest)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))

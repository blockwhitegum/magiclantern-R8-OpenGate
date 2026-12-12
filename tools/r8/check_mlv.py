# SPDX-License-Identifier: GPL-2.0-or-later
"""Check structural evidence for a selected R8 low-res MLV profile. Does NOT prove field of view."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import struct
import sys

# Pinned mlv_rec/mlv.h is packed little-endian; RAWI embeds 32-bit raw_info_t.
FILE = struct.Struct('<4sI8sQHHIHHIIII')
# Never infer a profile from file metadata. The latter two describe synthetic
# VIDF tests against the same R8.140 reference raster, not R8.160 modes.
PROFILES = {
    'legacy': (2008, 664, 56, 18),
    'fit-3x2': (1992, 664, 64, 18),
    'fit-4x3': (1760, 660, 176, 20),
}


def check(paths, *, profile='legacy'):
    if profile not in PROFILES:
        raise ValueError('Unknown R8 MLV profile')
    width, height, crop_x, crop_y = PROFILES[profile]
    payload = width * height * 14 // 8
    slot = (64 + payload + 4 + 511) & ~511
    guid = fps = None
    found = set()
    count = 0
    first = prev = None
    worst = 0
    for index, path in enumerate(paths):
        end = path.stat().st_size
        before = count
        with path.open('rb') as f:
            header = f.read(FILE.size)
            if len(header) != FILE.size:
                raise ValueError('Truncated MLVI header')
            (magic, size, version, key, chunk, total, flags, codec, _, expected,
             _, num, den) = FILE.unpack(header)
            if (magic != b'MLVI' or not FILE.size <= size <= end or not version.startswith(b'v2.0')
                    or chunk != index or total not in (0, len(paths)) or flags & 0xb
                    or codec != 1 or not num or not den):
                raise ValueError('Expected ordered, finalized, uncompressed RAW MLV v2.0 chunks')
            if index == 0:
                guid, fps = key, Fraction(num, den)
                mfps = 1000 * fps
                if not (23970 <= mfps <= 24000 or 24990 <= mfps <= 25010 or 29960 <= mfps <= 30000):
                    raise ValueError('Unexpected profile rate')
            if key != guid or Fraction(num, den) != fps:
                raise ValueError('Clip or FPS changed between chunks')
            f.seek(size)
            while f.tell() < end:
                pos = f.tell()
                header = f.read(16)
                if len(header) < 16:
                    raise ValueError('Truncated block')
                kind, size, timestamp = struct.unpack('<4sIQ', header)
                if not 16 <= size <= end - pos:
                    raise ValueError('Invalid block extent')
                # Only small fixed fields are needed, never decode the RAW payload.
                if kind == b'RAWI':
                    b = f.read(min(size - 16, 72))
                    if (size != 180 or len(b) != 72 or struct.unpack_from('<HHI', b) != (width, height, 1)
                            or struct.unpack_from('<5I', b, 12) != (688, 2064, 3612, 3612*688, 14)
                            or struct.unpack_from('<4i', b, 56) != (16, 52, 684, 2064)):
                        raise ValueError('Unexpected RAWI output, source, stride, bit depth or active area')
                    found.add(kind)
                elif kind == b'RAWC':
                    b = f.read(min(size - 16, 12))
                    if size != 32 or len(b) != 12 or (b[8]+b[9], b[10]+b[11]) != (3, 6):
                        raise ValueError('Missing 3x6 sampling metadata')
                    found.add(kind)
                elif kind == b'IDNT':
                    # Do not read or emit the serial number.
                    if size != 84 or struct.unpack_from('<I', f.read(36), 32)[0] != 0x80000487:
                        raise ValueError('Not an R8 model ID')
                    found.add(kind)
                elif kind == b'VIDF':
                    if len(found) != 3 or size < 32:
                        raise ValueError('Missing R8 RAWI, RAWC, IDNT or VIDF header')
                    n, x, y, pan_x, pan_y, pad = struct.unpack('<IHHHHI', f.read(16))
                    if (n != count or (x, y) != (crop_x, crop_y) or (pan_x, pan_y) != (x, y)
                            or pad != 32 or size != slot):
                        raise ValueError(f'Frame {count}: sequence, crop or payload mismatch')
                    if prev is None:
                        first = timestamp
                    else:
                        delta = timestamp - prev
                        # Test exact half-frame boundaries without float rounding.
                        delta_error = abs(delta * fps.numerator - 10**6 * fps.denominator)
                        if delta_error >= 500000 * fps.denominator:
                            raise ValueError(f'Frame {n}: unexpected timestamp gap {delta} us')
                        if profile != 'legacy' and abs((timestamp - first) * fps - n * 10**6) >= 500000:
                            raise ValueError(f'Frame {n}: cumulative timestamp drift')
                        worst = max(worst, delta_error / (10**6 * fps.denominator))
                    prev = timestamp
                    count += 1
                elif kind == b'MLVI':
                    raise ValueError('Unexpected second MLVI header')
                f.seek(pos + size)
        if expected != count - before or not expected:
            raise ValueError('Unfinalized or mismatched chunk frame count')
    if count < 2:
        raise ValueError('Need at least two frames')
    return {'profile': 'R8 low RAW' if profile == 'legacy' else profile,
            'chunks_checked': len(paths), 'frames': count, 'slot_bytes': slot,
            'crop': [crop_x, crop_y], 'stored': [width, height], 'display_equivalent': [width, 2 * height],
            'advertised_fps': str(fps), 'measured_fps': round(1e6*(count-1)/(prev-first), 4),
            'worst_period_error_pct': round(worst*100, 3), 'field_of_view_verified': False}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('chunks', nargs='+', type=Path, help='first .MLV then any .M00 .M01 ... in order')
    cli.add_argument('--profile', choices=PROFILES, default='legacy', help='required geometry (default: legacy)')
    args = cli.parse_args()
    try:
        print(json.dumps(check(args.chunks, profile=args.profile), indent=2))
    except (ValueError, OSError, struct.error) as error:
        sys.exit(f'MLV rejected: {error}')

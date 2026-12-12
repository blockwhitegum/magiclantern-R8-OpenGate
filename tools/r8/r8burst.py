# SPDX-License-Identifier: GPL-2.0-or-later
"""EOS R8: stock-camera RAW burst or ordered CR3 stills -> 3:2 DNGs and/or an SDR review MP4."""
import argparse
from dataclasses import asdict
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from cr3 import inspect


SIZES = {'3840x2560': (3840, 2560), '1920x1280': (1920, 1280),
         '4096x2736': (4096, 2736), '3840x2880': (3840, 2880)}
RATES = ('24000/1001', '24', '25', '30000/1001', '30', '40')


def plan(inputs, limit=None):
    if not inputs or (limit is not None and limit <= 0):
        raise ValueError('Need at least one input and a positive frame limit')
    if len({p.resolve() for p in inputs}) != len(inputs):
        raise ValueError('Duplicate input file')
    tracks = [inspect(p) for p in inputs]
    if len(inputs) > 1 and any(t.frames != 1 for t in tracks):
        raise ValueError('Supply ONE roll or an explicitly ordered list of stills, not both')
    shots = [(i, n) for i, t in enumerate(tracks) for n in range(t.frames)]
    if len(shots) == 1:
        raise ValueError('Single photo, not a RAW burst. Use the original roll or supply multiple stills')
    return tracks, shots[:limit]


def playback_rate(rate, tracks):
    if rate == 'source':
        if len(tracks) != 1 or tracks[0].frames < 2 or tracks[0].nominal_fps not in RATES:
            raise ValueError('No supported uniform RAW roll timing; select a numeric --fps explicitly')
        rate = tracks[0].nominal_fps
    return Fraction(rate)


def open_frame(raw, path, n):
    # LibRaw selects the CRX sample in identify() during open. With rawpy 0.28,
    # imread(..., shot_select=n) alone is too late and can duplicate frame 0.
    raw.set_unpack_params(shot_select=n)
    raw.open_file(str(path))
    raw.set_unpack_params(shot_select=n)
    raw.unpack()


def crop_bounds(s):
    x, y, w, h = s.crop_left_margin, s.crop_top_margin, s.crop_width, s.crop_height
    if ((w, h) != (6000, 4000) or x % 2 or y % 2 or x < s.left_margin or y < s.top_margin
            or x+w > min(s.raw_width, s.left_margin+s.width)
            or y+h > min(s.raw_height, s.top_margin+s.height)):
        raise ValueError(f'Expected an even, in-bounds R8 6000x4000 camera crop; got {w}x{h} at {x},{y}')
    return x, y, w, h


def rational(values):
    return tuple(part for value in values for part in (round(float(value)*1000000), 1000000))


def write_dng(path, pixels, raw, rate):
    import numpy as np
    import tifffile
    pattern = raw.raw_pattern
    if (raw.color_desc != b'RGBG' or pattern is None or pattern.shape != (2, 2)
            or raw.sizes.top_margin % 2 or raw.sizes.left_margin % 2):
        raise ValueError('Unknown Bayer layout; refusing to guess the CFA')
    cfa = tuple(1 if c == 3 else int(c) for c in pattern.flat)
    black = tuple(int(raw.black_level_per_channel[c]) for c in pattern.flat)
    wb = raw.camera_whitebalance[:3]
    matrix = raw.rgb_xyz_matrix[:3]
    if (sorted(cfa) != [0, 1, 1, 2] or min(wb) <= 0 or not np.isfinite(wb).all()
            or not np.isfinite(matrix).all() or not np.linalg.det(matrix)
            or not (0 <= min(black) <= max(black) < raw.white_level <= 65535)):
        raise ValueError('Missing color or level metadata')
    # One uncompressed IFD, 16-bit container; no demosaic, WB multiplication,
    # black subtraction or rescaling of the sensor codes.
    tags = [
        (271, 's', 0, 'Canon', False), (272, 's', 0, 'Canon EOS R8', False),
        (33421, 'H', 2, (2, 2), False), (33422, 'B', 4, cfa, False),
        (50706, 'B', 4, (1, 4, 0, 0), False), (50707, 'B', 4, (1, 1, 0, 0), False),
        (50708, 's', 0, 'Canon EOS R8', False),
        (50713, 'H', 2, (2, 2), False), (50714, 'H', 4, black, False),
        (50717, 'I', 1, raw.white_level, False),
        (50721, '2i', 9, rational(matrix.flat), False),
        (50728, '2I', 3, rational(wb[1]/c for c in wb), False),
        (50778, 'H', 1, 21, False),  # D65
        (51044, '2i', 1, (rate.numerator, rate.denominator), False),
    ]
    tifffile.imwrite(path, pixels, photometric=32803, metadata=None, extratags=tags,
                     software='R8 Open Gate Lab', rowsperstrip=pixels.shape[0])


def sdr_curve(reference):
    """Fixed first-frame highlights and sRGB OETF, no per-frame auto gain."""
    import numpy as np
    white = float(np.percentile(reference[::12, ::12], 99.9))
    gain = min(4.0, max(1.0, 0.96 * 65535 / max(white, 1)))
    x = np.minimum(np.arange(65536) * (gain / 65535), 1)
    rgb = np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1/2.4) - 0.055)
    return np.round(rgb * 65535).astype('<u2'), gain


def preview_geometry(size):
    # Fit the entire height without stretching. Even crop offsets preserve
    # chroma alignment. DNGs always keep the full 6000x4000 camera crop.
    w, h = SIZES[size]
    scaled = 3 * h // 2
    left = (scaled - w) // 2
    if h % 2 or w % 2 or left < 0 or left % 2 or scaled != w + 2 * left:
        raise ValueError('Unsupported preview geometry')
    return {'scaled': [scaled, h], 'crop': [left, 0, w, h]}


def preview_cmd(path, rate, size):
    geometry = preview_geometry(size)
    scaled, h = geometry['scaled']
    x, y, w, h = geometry['crop']
    filters = (f'scale={scaled}:{h}:flags=lanczos:out_color_matrix=bt709:out_range=tv,'
               f'crop={w}:{h}:{x}:{y},setsar=1')
    return ['ffmpeg', '-loglevel', 'error', '-nostdin', '-n', '-f', 'rawvideo',
            '-pix_fmt', 'rgb48le', '-s', '6000x4000', '-framerate', str(rate), '-i', 'pipe:0',
            '-an', '-vf', filters,
            '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-crf', '16', '-preset', 'fast',
            '-x264-params', 'colorprim=bt709:transfer=iec61966-2-1:colormatrix=bt709',
            '-color_primaries', 'bt709', '-color_trc', 'iec61966-2-1', '-colorspace', 'bt709',
            '-movflags', '+faststart', str(path)]


def check_mp4(path, size, rate, count):
    data = subprocess.check_output(['ffprobe', '-v', 'error',
        '-count_frames', '-show_entries', 'stream=codec_name,width,height,nb_read_frames,avg_frame_rate,sample_aspect_ratio',
        '-of', 'json', str(path)])
    streams = json.loads(data)['streams']
    if len(streams) != 1:
        raise ValueError('Expected one video stream and no audio')
    v = streams[0]
    if (v.get('codec_name') != 'h264' or (v.get('width'), v.get('height')) != SIZES[size]
            or v.get('nb_read_frames') != str(count)
            or Fraction(v['avg_frame_rate']) != rate or v.get('sample_aspect_ratio') != '1:1'):
        raise ValueError(f'Review movie did not pass decode/QC: {v}')


def verify_dng(path, digest):
    """Compare the decoded DNG plane with the crop used to write it, not the TIFF bytes."""
    import rawpy
    with rawpy.imread(str(path)) as dng:
        pixels = dng.raw_image
        if (pixels.shape != (4000, 6000) or
                hashlib.sha256(pixels.astype('<u2', order='C', copy=False)).hexdigest() != digest):
            raise ValueError(f'DNG round-trip mismatch: {path.name}')


def render(inputs, work, tracks, shots, rate, dng, preview, verify=False):
    import numpy as np
    import rawpy
    if not hasattr(rawpy.RawPy, 'set_unpack_params') or rawpy.libraw_version < (0, 22, 0):
        raise ValueError('Install the R8 tools requirements (rawpy >= 0.28, LibRaw >= 0.22)')
    if dng:
        (work/'dng').mkdir()
    movie = work/'review.mp4'
    enc = None
    curve = gain = wb = None
    seen = set()
    frames = []
    try:
        if preview:
            enc = subprocess.Popen(preview_cmd(movie, rate, preview), stdin=subprocess.PIPE)
        for i, (source, n) in enumerate(shots):
            with rawpy.RawPy() as raw:
                open_frame(raw, inputs[source], n)
                s = raw.sizes
                x, y, w, h = crop_bounds(s)
                track = tracks[source]
                if (s.raw_width, s.raw_height) != (track.width, track.height):
                    raise ValueError('Decoded RAW dimensions disagree with selected CMP1 track')
                mosaic = np.ascontiguousarray(raw.raw_image[y:y+h, x:x+w], dtype='<u2')
                if mosaic.shape != (h, w):
                    raise ValueError('Incomplete decoded raster')
                digest = hashlib.sha256(mosaic).hexdigest()
                if digest in seen:
                    raise ValueError(f'Frame {i} repeats an earlier sensor mosaic exactly. Check roll decoding')
                seen.add(digest)
                if dng:
                    path = work/'dng'/f'R8_{i:06}.dng'
                    write_dng(path, mosaic, raw, rate)
                    if verify:
                        verify_dng(path, digest)
                if enc is not None:
                    if wb is None:
                        wb = list(raw.camera_whitebalance)
                        if min(wb[:3]) <= 0:
                            raise ValueError('Missing camera white balance')
                    rgb = raw.postprocess(user_wb=wb, no_auto_bright=True, user_flip=0,
                        output_bps=16, output_color=rawpy.ColorSpace.sRGB, gamma=(1, 1),
                        demosaic_algorithm=rawpy.DemosaicAlgorithm.LINEAR)
                    dx, dy = x - s.left_margin, y - s.top_margin
                    frame = rgb[dy:dy+h, dx:dx+w]
                    if frame.shape != (h, w, 3):
                        raise ValueError('Preview crop mismatch')
                    if curve is None:
                        curve, gain = sdr_curve(frame)
                    for row in range(0, h, 128):
                        band = curve[frame[row:row+128]]
                        enc.stdin.write(memoryview(band).cast('B'))
                    del frame, rgb
                frames.append({'index': i, 'input': source, 'sample': n, 'crop': [x, y, w, h],
                               'sha256_mosaic_u16le': digest})
                print(f'[{i+1}/{len(shots)}] 6000x4000  {digest[:12]}', file=sys.stderr, flush=True)
                del mosaic
        if enc is not None:
            enc.stdin.close()
            if enc.wait() != 0:
                raise ValueError('FFmpeg encoding failed')
            check_mp4(movie, preview, rate, len(shots))
    except rawpy.LibRawError as e:
        raise ValueError(f'Cannot decode CR3: {e}') from e
    finally:
        if enc is not None:
            if enc.poll() is None:
                enc.kill()
            enc.wait()
            if not enc.stdin.closed:
                enc.stdin.close()
    report = {'source': 'CR3 roll' if len(inputs) == 1 else 'ordered stills',
              'tracks': [asdict(t) for t in tracks], 'playback_fps': str(rate),
              'capture_timing_measured': False, 'audio': False, 'dng': dng,
              'dng_pixels_verified': verify,
              'sdr_preview': preview, 'preview_gain': gain,
              'preview_geometry': preview_geometry(preview) if preview else None, 'frames': frames}
    (work/'report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


def export(inputs, output, rate, dng=True, preview=None, limit=None, verify=False):
    if output.exists() or output.is_symlink():
        raise ValueError('Choose a NEW output directory; existing paths are never reused')
    if verify and not dng:
        raise ValueError('--verify-dng requires DNG export, not --mp4-only')
    if not dng and not preview:
        raise ValueError('Select DNG, MP4 or both')
    if preview and not all(shutil.which(cmd) for cmd in ('ffmpeg', 'ffprobe')):
        raise ValueError('For MP4 install ffmpeg (libx264) and ffprobe on PATH')
    tracks, shots = plan(inputs, limit)
    rate = playback_rate(rate, tracks)
    output.parent.mkdir(parents=True, exist_ok=True)
    if dng and shutil.disk_usage(output.parent).free < len(shots)*48010000:
        raise ValueError('DNG needs about 48 MB/frame. Try a smaller --limit or --mp4-only')
    with tempfile.TemporaryDirectory(prefix='.r8-', dir=output.parent) as tmp:
        work = Path(tmp)/'output'
        work.mkdir()
        render(inputs, work, tracks, shots, rate, dng, preview, verify)
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        work.rename(output)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cmd = cli.add_subparsers(dest='mode', required=True)
    info = cmd.add_parser('inspect', help='read only the container metadata, no Python packages needed')
    info.add_argument('input', type=Path)
    make = cmd.add_parser('export', help='one CR3 roll OR multiple single CR3 stills in argument order')
    make.add_argument('inputs', type=Path, nargs='+')
    make.add_argument('-o', '--out', required=True, type=Path, help='new directory')
    make.add_argument('--fps', required=True, choices=('source', *RATES),
                      help='source = nominal RAW roll timeline; NOT measured capture cadence')
    make.add_argument('--limit', type=int, help='only decode the first N frames for a quick check')
    make.add_argument('--preview', choices=SIZES, help='also make an SDR MP4')
    make.add_argument('--mp4-only', action='store_true', help='omit DNGs, requires --preview')
    make.add_argument('--verify-dng', action='store_true', help='reopen each DNG and compare every sensor value')
    args = cli.parse_args()
    if args.mode == 'inspect':
        track = inspect(args.input)
        print(json.dumps(dict(asdict(track), kind='burst candidate' if track.frames > 1 else 'single photo',
                              dng_estimate_MB=48*track.frames), indent=2))
    else:
        export(args.inputs, args.out, args.fps, not args.mp4_only, args.preview, args.limit, args.verify_dng)
        print(f'OK: {args.out}')


if __name__ == '__main__':
    # Bound LibRaw's thread count when also piping to x264.
    os.environ.setdefault('OMP_NUM_THREADS', '4')
    try:
        main()
    except (ImportError, ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(f'R8: {error}')

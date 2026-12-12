# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline R8 framing test: compare matched captures OR run within-roll controls."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import cv2 as cv
import numpy as np

import cr3
import r8burst
from registration import HEIGHT, WIDTH, features, register, summarize


def raw_frame(path, index):
    import rawpy
    with rawpy.RawPy() as raw:
        r8burst.open_frame(raw, path, index)
        x, y, w, h = r8burst.crop_bounds(raw.sizes)
        if (raw.color_desc != b'RGBG' or raw.raw_pattern is None or
                raw.raw_pattern.tolist() != [[0, 1], [3, 2]] or
                raw.sizes.left_margin % 2 or raw.sizes.top_margin % 2):
            raise ValueError('Expected R8 RGGB Bayer crop')
        plane = raw.raw_image[y:y+h, x:x+w]
        # One intensity at the centre of each 2x2 cell. Do not use a lens-corrected
        # thumbnail as a substitute for the actual 6000x4000 camera crop.
        green = plane[::2, 1::2].astype('f') + plane[1::2, ::2]
        green -= sum(raw.black_level_per_channel[1::2])
    green = cv.resize(green, (WIDTH, HEIGHT), interpolation=cv.INTER_AREA)
    gray = 220 * np.sqrt(np.maximum(green, 0) / max(1, float(np.percentile(green, 99))))
    return features(np.clip(gray, 0, 255).astype(np.uint8))


def embedded_frame(file, span):
    offset, size = span
    file.seek(offset)
    buf = file.read(size)
    if len(buf) != size or not buf.startswith(b'\xff\xd8'):
        raise ValueError('Missing embedded JPEG data')
    gray = cv.imdecode(np.frombuffer(buf, np.uint8), cv.IMREAD_GRAYSCALE | cv.IMREAD_IGNORE_ORIENTATION)
    if gray is None or gray.shape != (1080, 1620):
        raise ValueError('Unexpected embedded JPEG raster')
    return features(gray)


def sample_indices(count):
    if count < 3:
        raise ValueError('Need at least three frames for a framing check')
    return (0, count // 2, count - 1)


def video_frames(path, roll_count=None):
    """Decode in presentation order. A known-length review clip is a control only."""
    path = str(path.resolve(strict=True))
    probe = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'V',
        '-show_entries', 'stream=codec_name,width,height,sample_aspect_ratio,nb_frames:stream_side_data=rotation',
        '-of', 'json', path])
    streams = json.loads(probe)['streams']
    if len(streams) != 1:
        raise ValueError('Expected one video stream')
    stream = streams[0]
    w, h = stream['width'], stream['height']
    count = int(stream.get('nb_frames', 0))
    if (stream.get('codec_name') not in ('h264', 'hevc') or
            stream.get('sample_aspect_ratio', '1:1') != '1:1' or
            any(side.get('rotation', 0) for side in stream.get('side_data_list', [])) or
            not 3 <= count <= 1200):
        raise ValueError('Expected a short, unrotated square-pixel AVC/HEVC clip with a frame count')
    if roll_count is None:
        if (w, h) != (3840, 2160):
            raise ValueError('Use the original 3840x2160 movie, not a review export')
        # Avoid switch/record-button motion at both ends of a camera clip.
        indices = tuple((count * i) // 4 for i in (1, 2, 3))
    else:
        if count != roll_count or not (1536 <= w <= 4096 and 864 <= h <= 2880 and w >= h):
            raise ValueError('Control clip must correspond frame-for-frame to the supplied roll')
        indices = sample_indices(count)
    height = round(h * WIDTH / w)
    select = '+'.join(f'eq(n\\,{i})' for i in indices)
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-noautorotate', '-i', path,
           '-map', '0:V:0', '-vf', f'select={select},scale={WIDTH}:{height}:flags=area',
           '-fps_mode', 'passthrough', '-frames:v', '3', '-pix_fmt', 'gray', '-f', 'rawvideo', 'pipe:1']
    buf = subprocess.check_output(cmd)
    if len(buf) != WIDTH * height * 3:
        raise ValueError('Could not decode three distinct video positions')
    frames = np.frombuffer(buf, np.uint8).reshape(3, height, WIDTH)
    return [w, h], {i: features(frame) for i, frame in zip(indices, frames)}


def result(reference, other, index):
    return dict(index=index, **register(reference, other))


def stability(reference, observations):
    # This is a negative control for camera movement, NOT a crop measurement.
    checks = [result(reference, frame, i) for i, frame in observations.items()]
    passed = all(r['status'] == 'consistent' and
                 max(abs(x - 100) for x in r['span_percent']) <= .4 and
                 max(map(abs, r['centre_offset_percent'])) <= .6 and
                 abs(r['rotation_deg']) <= .3 for r in checks)
    for r in checks:
        for key in ('span_percent', 'margin_ltrb_percent', 'corners_px'):
            r.pop(key, None)
    return dict(status='stable' if passed else 'unreliable', samples=checks)


def controls(roll, videos, all_raw):
    if len(videos) > 3:
        raise ValueError('Compare at most three optional exports per report')
    spans = cr3.jpeg_ranges(roll)
    indices = sample_indices(len(spans))
    raw = {i: raw_frame(roll, i) for i in indices}
    samples = []
    with roll.open('rb') as file:
        for i in range(len(spans)) if all_raw else indices:
            reference = raw[i] if i in raw else raw_frame(roll, i)
            samples.append(result(reference, embedded_frame(file, spans[i]), i))
    modes = {'embedded_jpeg': dict(raster=[1620, 1080], **summarize(samples))}
    for number, path in enumerate(videos, start=1):
        size, frames = video_frames(path, len(spans))
        group = summarize([result(raw[i], frame, i) for i, frame in frames.items()])
        modes[f'control_{number}'] = dict(raster=size, **group)
    report = dict(experiment='within_roll_controls', reference='corresponding RAW sample',
                  camera_mode_comparison=False, modes=modes,
                  stability=stability(raw[0], {i: raw[i] for i in indices[1:]}))
    return report, raw[indices[1]].gray


def compare(still, roll, uhd):
    if sum(p is not None for p in (still, roll, uhd)) < 2:
        raise ValueError('Supply at least two of --still, --roll and --uhd')
    modes = {}
    if still:
        if cr3.inspect(still).frames != 1:
            raise ValueError('--still must be an ordinary single RAW exposure')
        reference = raw_frame(still, 0)
    report = dict(experiment='matched_captures', reference='still' if still else 'roll[0]',
                  camera_mode_comparison=True, modes=modes, camera_origin_verified=False)
    if roll:
        indices = sample_indices(cr3.inspect(roll).frames)
        raw = {i: raw_frame(roll, i) for i in indices}
        report['stability'] = stability(raw[0], {i: raw[i] for i in indices[1:]})
        if still:
            modes['burst'] = summarize([result(reference, raw[i], i) for i in indices])
        else:
            reference = raw[0]
    if uhd:
        size, frames = video_frames(uhd)
        group = summarize([result(reference, frame, i) for i, frame in frames.items()])
        modes['uhd_input'] = dict(raster=size, **group)
    if roll and report['stability']['status'] != 'stable':
        # With a separate still, the still vs UHD comparison is independent of the roll.
        key = 'burst' if still else 'uhd_input'
        modes[key] = dict(status='inconclusive', reasons=['unstable or unmatchable reference roll'])
    return report, reference.gray

PALETTE = [(197, 229, 96), (100, 188, 255), (246, 184, 119), (171, 148, 255)]  # BGR


def overlay(report, gray):
    """Draw the middle paired observation, not a made-up 'ideal' 16:9 box."""
    groups = report['modes']
    top = 90 + 40 * len(groups)
    image = np.full((top + HEIGHT + 84, WIDTH + 80, 3), (33, 28, 21), np.uint8)
    image[top:top+HEIGHT, 40:40+WIDTH] = cv.cvtColor(gray, cv.COLOR_GRAY2BGR)
    white = (245, 246, 248)

    def text(x, y, msg, color=white, size=.74):
        cv.putText(image, msg, (x, y), cv.FONT_HERSHEY_SIMPLEX, size, color, 2, cv.LINE_AA)

    control = not report['camera_mode_comparison']
    label = 'PAIRED CONTROLS   /   NOT A CAMERA MODE TEST' if control else 'MATCHED CAPTURES   /   INPUT ORIGIN NOT VERIFIED'
    text(40, 48, label, size=1.0)
    text(1090, 46, 'REF: '+('paired RAW' if control else report['reference']))
    for i, (name, info) in enumerate(groups.items()):
        color = PALETTE[i % len(PALETTE)]
        y = 94 + 40*i
        cv.line(image, (40, y-8), (80, y-8), color, 5)
        text(98, y, name.replace('_', ' ').upper(), color)
        if info['status'] != 'consistent':
            text(430, y, 'INCONCLUSIVE   /   '+info['reasons'][0])
            continue
        horizontal, vertical = info['span_percent']
        text(430, y, f'width  {horizontal:.1f}%      height  {vertical:.1f}%')
        sample = info['samples'][len(info['samples'])//2]
        w, h = info.get('raster', [6000, 4000])
        text(1090, y, f"{w} x {h}   /   n = {len(info['samples'])}")
        points = np.rint(np.array(sample['corners_px']) + [40, top]).astype('int32')
        cv.polylines(image, [points], True, color, 2 + 3*(len(groups)-i-1), cv.LINE_AA)
    stable = report.get('stability', {}).get('status', 'not tested')
    text(40, top+HEIGHT+54, 'Burst framing: '+stable+'    /    Spans are image-plane estimates, not sensor readout dimensions.', size=.68)
    return image


def save_png(path, image):
    ok, data = cv.imencode('.png', image)
    if not ok:
        raise ValueError('PNG encoding failed')
    with path.open('xb') as f:
        f.write(data)


def save_report(out, report, gray):
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        raise FileExistsError('Choose a NEW output directory')
    with tempfile.TemporaryDirectory(dir=out.parent, prefix='r8-framing-') as tmp:
        staging = Path(tmp) / 'results'
        staging.mkdir()
        (staging/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
        save_png(staging/'overlay.png', overlay(report, gray))
        staging.rename(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='command', required=True)
    compare_parser = modes.add_parser('compare', help='at least two matched, fixed-position captures')
    compare_parser.add_argument('--still', type=Path, help='ordinary 3:2 R8 CR3')
    compare_parser.add_argument('--roll', type=Path, help='RAW burst CR3')
    compare_parser.add_argument('--uhd', type=Path, help='camera original 3840x2160 MP4')
    check = modes.add_parser('controls', help='compare paired samples within a roll, NOT separate modes')
    check.add_argument('roll', type=Path)
    check.add_argument('videos', nargs='*', type=Path, help='optional same-sequence exports')
    check.add_argument('--all-raw', action='store_true', help='check every embedded JPEG vs RAW, not just three')
    for command in (check, compare_parser):
        command.add_argument('-o', '--out', type=Path, required=True, help='new local output directory')
    args = parser.parse_args()
    os.environ.setdefault('OMP_NUM_THREADS', '4')
    cv.setNumThreads(4)
    cv.setRNGSeed(8)
    try:
        if args.out.exists():
            raise FileExistsError('Choose a NEW output directory')
        if args.command == 'controls':
            report, gray = controls(args.roll, args.videos, args.all_raw)
        else:
            report, gray = compare(args.still, args.roll, args.uhd)
        save_report(args.out, report, gray)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, cv.error) as e:
        print(f'Cannot measure: {e}', file=sys.stderr)
        return 1
    print(report['experiment'], '/ reference:', report['reference'])
    if 'stability' in report:
        print('Burst framing:', report['stability']['status'])
    for name, group in report['modes'].items():
        if group['status'] == 'consistent':
            w, h = group['span_percent']
            print(f'{name}: {w:.1f}% width, {h:.1f}% height')
        else:
            print(f"{name}: inconclusive ({'; '.join(group['reasons'])})")
    return 0 if all(g['status'] == 'consistent' for g in report['modes'].values()) else 2


if __name__ == '__main__':
    sys.exit(main())

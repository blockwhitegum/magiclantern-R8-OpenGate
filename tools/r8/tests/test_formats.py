# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic headers, sparse fixtures and optional host VIDF. No camera or network."""
import json
import os
import subprocess
from fractions import Fraction
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_mlv
import cr3
import r8burst


def box(tag, data, extended=False):
    if extended:
        return struct.pack('>I4sQ', 1, tag, 16+len(data)) + data
    return struct.pack('>I4s', 8+len(data), tag) + data


def track(samples, width=6188, height=4120, fixed=0, preview=False, timing=None, version=0):
    cmp1 = struct.pack('>8xIIII B 19x', width, height, width, height, 14)
    data = box(b'HEVC' if preview else b'CMP1', cmp1)
    desc = box(b'stsd', struct.pack('>II', 0, 1) + box(b'CRAW', bytes(82) + data))
    table = struct.pack('>III', 0, fixed, samples)
    if not fixed:
        table += struct.pack('>I', 1024) * samples
    header = times = b''
    if timing is not None:
        scale, duration, runs = timing
        fmt = '>B11xII' if version == 0 else '>B19xIQ'
        header = box(b'mdhd', struct.pack(fmt, version, scale, duration) + bytes(4))
        times = box(b'stts', struct.pack('>II', 0, len(runs)) +
                    b''.join(struct.pack('>II', *entry) for entry in runs))
    inner = box(b'stbl', desc + times + box(b'stsz', table))
    return box(b'trak', box(b'mdia', header + box(b'minf', inner)))


def sample(*tracks, model=b'Canon EOS R8\0', firmware=None):
    tiff = b'II*\0' + struct.pack('<IHHHIII', 8, 1, 272, 2, len(model), 26, 0) + model
    content = box(b'CMT1', tiff)
    if firmware is not None:
        note = b'II*\0' + struct.pack('<IHHHIII', 8, 1, 7, 2, len(firmware), 26, 0) + firmware
        content += box(b'CMT3', note)
    meta = box(b'uuid', bytes.fromhex('85c0b687820f11e08111f4ce462b6a48') + content)
    return box(b'ftyp', b'crx '+bytes(8)) + box(b'moov', meta+b''.join(tracks), True) + box(b'mdat', b'abc')


class Scratch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root/'roll.CR3'


class TestContainer(Scratch):
    def test_select_full_raw_not_thumbnail_or_hevc(self):
        self.path.write_bytes(sample(track(71, preview=True), track(42, 1624, 1080), track(30)))
        self.assertEqual(cr3.inspect(self.path), cr3.RawTrack(6188, 4120, 14, 30))
        self.assertEqual(r8burst.plan([self.path], 2)[1], [(0, 0), (0, 1)])

    def test_firmware_is_optional_and_never_free_text(self):
        for label, expected in [(b'Firmware Version 1.6.0\0\0', '1.6.0'), (None, None),
                                (b'Firmware Version 1.6.0 extra', None), (b'other data', None),
                                (b'non-ascii \xff', None)]:
            with self.subTest(label=label):
                self.path.write_bytes(sample(track(1), firmware=label))
                self.assertEqual(cr3.inspect(self.path).firmware, expected)

    def test_source_rate_comes_from_main_raw_track(self):
        for version in (0, 1):
            thumb = track(57, 1624, 1080, timing=(25, 57, [(57, 1)]))
            full = track(57, version=version, timing=(30000, 57057, [(40, 1001), (17, 1001)]))
            self.path.write_bytes(sample(thumb, full, track(57, preview=True),
                                         firmware=b'Firmware Version 1.6.0\0'))
            tracks, shots = r8burst.plan([self.path], 3)
            self.assertEqual(tracks[0], cr3.RawTrack(6188, 4120, 14, 57, '1.6.0', '30000/1001'))
            self.assertEqual(r8burst.playback_rate('source', tracks), Fraction(30000, 1001))
            self.assertEqual(r8burst.playback_rate('24', tracks), 24)
            self.assertEqual(len(shots), 3)

    def test_no_guessed_rate(self):
        for timing in (None, (0, 3, [(3, 1)]), (30, 2, [(3, 1)]), (30, 4, [(4, 1)]),
                       (30, 0, [(3, 0)]), (30, 4, [(2, 1), (1, 2)]), (30, 3, [])):
            self.path.write_bytes(sample(track(3, timing=timing)))
            t = cr3.inspect(self.path)
            self.assertIsNone(t.nominal_fps)
            with self.assertRaisesRegex(ValueError, 'numeric'):
                r8burst.playback_rate('source', [t])
        still = cr3.RawTrack(6188, 4120, 14, 1)
        with self.assertRaises(ValueError):
            r8burst.playback_rate('source', [still, still])

    def test_timed_jpeg_chunks(self):
        def fake(first, second, timescale=30, samples_per_chunk=1):
            entry = struct.pack('>24xHH54x', 1620, 1080) + box(b'JPEG', bytes(4))
            tables = (box(b'stsd', struct.pack('>II', 0, 1) + box(b'CRAW', entry)) +
                      box(b'stts', struct.pack('>4I', 0, 1, 2, 1)) +
                      box(b'stsc', struct.pack('>5I', 0, 1, 1, samples_per_chunk, 1)) +
                      box(b'stsz', struct.pack('>5I', 0, 0, 2, 8, 8)) +
                      box(b'co64', struct.pack('>IIQQ', 0, 2, first, second)))
            mdhd = box(b'mdhd', struct.pack('>12xII', timescale, 2))
            jpeg = box(b'trak', box(b'mdia', mdhd + box(b'minf', box(b'stbl', tables))))
            data = sample(jpeg, track(2, timing=(30, 2, [(2, 1)])))
            return data[:-11] + box(b'mdat', bytes(16))

        start = len(fake(0, 0)) - 16
        self.path.write_bytes(fake(start, start+8))
        self.assertEqual(cr3.jpeg_ranges(self.path), [(start, 8), (start+8, 8)])
        for args in [(start-1, start+8), (start, start+7), (start, start+9),
                     (start, start+8, 25), (start, start+8, 30, 2)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.path.write_bytes(fake(*args))
                cr3.jpeg_ranges(self.path)

    def test_fixed_size_table(self):
        self.path.write_bytes(sample(track(9, fixed=12000)))
        self.assertEqual(cr3.inspect(self.path).frames, 9)

    def test_ambiguous_dual_pixel(self):
        self.path.write_bytes(sample(track(1), track(1)))
        with self.assertRaisesRegex(ValueError, 'Multiple'):
            cr3.inspect(self.path)

    def test_wrong_model(self):
        self.path.write_bytes(sample(track(4), model=b'Canon EOS R6\0'))
        with self.assertRaisesRegex(ValueError, 'camera model'):
            cr3.inspect(self.path)

    def test_bad_files(self):
        good = sample(track(5))
        for content in (good[:-1], good[:26], good[:10], b'xyz', sample(track(0)),
                        sample(track(2, preview=True)), good.replace(b'crx ', b'mp42'),
                        good.replace(b'stsz', b'none'), good.replace(b'CMP1', b'ABCD')):
            with self.subTest(size=len(content)), self.assertRaises(ValueError):
                self.path.write_bytes(content)
                cr3.inspect(self.path)

    def test_single_still_not_a_roll(self):
        self.path.write_bytes(sample(track(1)))
        with self.assertRaisesRegex(ValueError, 'Single photo'):
            r8burst.plan([self.path])
        other = self.root/'second.CR3'
        other.write_bytes(sample(track(1)))
        self.assertEqual(r8burst.plan([other, self.path])[1], [(0, 0), (1, 0)])
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            r8burst.plan([self.path, self.path])
        other.write_bytes(sample(track(5)))
        with self.assertRaisesRegex(ValueError, 'not both'):
            r8burst.plan([self.path, other])

    def test_select_before_open(self):
        raw = Mock()
        r8burst.open_frame(raw, self.path, 7)
        self.assertEqual(raw.method_calls, [call.set_unpack_params(shot_select=7),
            call.open_file(str(self.path)), call.set_unpack_params(shot_select=7), call.unpack()])

    def test_crop(self):
        s = SimpleNamespace(left_margin=154, top_margin=96, width=6022, height=4024,
            raw_width=6188, raw_height=4120, crop_top_margin=108, crop_left_margin=168,
            crop_width=6000, crop_height=4000)
        self.assertEqual(r8burst.crop_bounds(s), (168, 108, 6000, 4000))
        for k, v in [('crop_width', 3840), ('crop_height', 3376), ('crop_left_margin', 167),
                     ('crop_top_margin', 96-2), ('crop_top_margin', 124), ('left_margin', 180)]:
            with self.subTest(k=k, v=v), self.assertRaises(ValueError):
                r8burst.crop_bounds(SimpleNamespace(**{**vars(s), k: v}))

    def test_never_reuse_or_publish_failed_output(self):
        self.path.write_bytes(sample(track(30)))
        output = self.root/'export'
        with self.assertRaisesRegex(ValueError, 'requires DNG'):
            r8burst.export([self.path], output, 25, dng=False, preview='1920x1280', verify=True)
        with self.assertRaisesRegex(ValueError, 'NEW'):
            r8burst.export([self.path], self.root, 25)
        with patch.object(r8burst, 'render', side_effect=ValueError('test failure')):
            with self.assertRaisesRegex(ValueError, 'test failure'):
                r8burst.export([self.path], output, 25, limit=1)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_previews_preserve_height(self):
        for size, margin in [('3840x2560', 0), ('1920x1280', 0), ('4096x2736', 4), ('3840x2880', 240)]:
            with self.subTest(size=size):
                w, h = r8burst.SIZES[size]
                shape = r8burst.preview_geometry(size)
                self.assertEqual(shape['scaled'], [3*h//2, h])
                self.assertEqual(shape['crop'], [margin, 0, w, h])
                self.assertEqual(w + 2*margin, shape['scaled'][0])

    def test_preview_qc(self):
        stream = dict(codec_name='h264', width=3840, height=2560, nb_read_frames='3', avg_frame_rate='30000/1001', sample_aspect_ratio='1:1')
        with patch('subprocess.check_output', return_value=json.dumps({'streams':[stream]})):
            r8burst.check_mp4(self.path, '3840x2560', Fraction(30000,1001), 3)
            with self.assertRaises(ValueError):
                r8burst.check_mp4(self.path, '3840x2560', 30, 3)
            with self.assertRaises(ValueError):
                r8burst.check_mp4(self.path, '3840x2560', Fraction(30000,1001), 4)


def mlv_chunk(path, frames, part=0, key=123, count=None, model=0x80000487, stride=3612, step=5,
              x=56, y=18, dims=(2008, 664), api=1, frame_size=None, pan=None, extra=0, vidf=None):
    def header(tag, data):
        return struct.pack('<4sIQ', tag, 16+len(data), 0) + data
    with path.open('wb') as f:
        f.write(check_mlv.FILE.pack(b'MLVI', 52, b'v2.0', key, part, 0, 4, 1, 0,
                                   len(frames) if count is None else count, 0, 25000, 1000))
        if part == 0:
            data = struct.pack('<HHI4x5I24x4i92x', *dims, api, 688, 2064, stride,
                               stride*688 if frame_size is None else frame_size, 14, 16, 52, 684, 2064)
            f.write(header(b'RAWI', data))
            f.write(header(b'RAWC', struct.pack('<8x4B4x', 3, 0, 1, step)))
            f.write(header(b'IDNT', struct.pack('<32xI32x', model)))
            f.write(header(b'NULL', bytes(32)))
        if vidf is not None:
            f.write(vidf)
            return
        for number, timestamp in frames:
            size = ((64 + dims[0]*dims[1]*14//8 + 4 + 511) & ~511) + extra
            f.write(struct.pack('<4sIQIHHHHI', b'VIDF', size, timestamp, number, x, y, *(pan or (x, y)), 32))
            f.seek(size-33, 1)
            f.write(b'\0')  # sparse synthetic payload, never a camera clip


class TestMLV(Scratch):
    frames = [(0, 700), (1, 40700), (2, 80700)]

    def test_cadence_and_geometry(self):
        mlv_chunk(self.path, self.frames)
        r = check_mlv.check([self.path])
        self.assertEqual((r['frames'], r['measured_fps'], r['display_equivalent']), (3, 25, [2008, 1328]))
        self.assertFalse(r['field_of_view_verified'])

    def test_profiles_are_not_interchangeable(self):
        configs = {'legacy': (2008, 664, 56, 18), 'fit-3x2': (1992, 664, 64, 18),
                   'fit-4x3': (1760, 660, 176, 20)}
        for name, (w, h, x, y) in configs.items():
            mlv_chunk(self.path, self.frames, dims=(w, h), x=x, y=y)
            for expected in configs:
                if name == expected:
                    r = check_mlv.check([self.path], profile=expected)
                    self.assertEqual((r['crop'], r['stored']), ([x, y], [w, h]))
                else:
                    with self.assertRaisesRegex(ValueError, 'RAWI'):
                        check_mlv.check([self.path], profile=expected)
            for bad in (dict(x=x+8, y=y), dict(x=x, y=y+2), dict(x=x, y=y, extra=512)):
                with self.assertRaisesRegex(ValueError, 'payload'):
                    mlv_chunk(self.path, self.frames, dims=(w, h), **bad)
                    check_mlv.check([self.path], profile=name)
        with self.assertRaisesRegex(ValueError, 'Unknown'):
            check_mlv.check([self.path], profile='auto')

    def test_fit_cumulative_drift(self):
        mlv_chunk(self.path, [(0, 0), (1, 50000), (2, 100000)], dims=(1992, 664), x=64)
        with self.assertRaisesRegex(ValueError, 'drift'):
            check_mlv.check([self.path], profile='fit-3x2')

    @unittest.skipUnless(os.environ.get('R8_TEST_TAKE'), 'set R8_TEST_TAKE to the host test_take executable')
    def test_c_vidf_roundtrip(self):
        self.check_vidf(os.environ['R8_TEST_TAKE'])

    @unittest.skipUnless(os.environ.get('R8_TEST_STREAM'), 'set R8_TEST_STREAM to the host test_stream executable')
    def test_stream_vidf_roundtrip(self):
        self.check_vidf(os.environ['R8_TEST_STREAM'])

    def check_vidf(self, executable):
        a, b = self.root/'a.vidf', self.root/'b.vidf'
        subprocess.run([executable, a, b], check=True, stdout=subprocess.PIPE)
        for source, name, w, h, x, y in ((a, 'fit-3x2', 1992, 664, 64, 18),
                                         (b, 'fit-4x3', 1760, 660, 176, 20)):
            # Python supplies synthetic file-level metadata only. Headers,
            # timings and every byte of each VIDF come from the compiled C.
            blocks = source.read_bytes()
            mlv_chunk(self.path, self.frames, dims=(w, h), vidf=blocks)
            result = check_mlv.check([self.path], profile=name)
            self.assertEqual((result['frames'], result['measured_fps']), (3, 25))
            self.assertFalse(result['field_of_view_verified'])
            self.assertEqual(len(blocks), 3 * result['slot_bytes'])
            with self.assertRaises(ValueError):
                check_mlv.check([self.path])
            for n in range(3):
                base = n * result['slot_bytes']
                self.assertEqual(struct.unpack_from('<Q', blocks, base+8)[0], n*40000)
                for row in range(h):
                    for col in range(0, w, 8):
                        pos = base + 64 + (row*w + col)//8 * 14
                        packed = int.from_bytes(blocks[pos:pos+14], 'little')
                        pixels = [(packed >> (14*k)) & 16383 for k in range(8)]
                        expected = [(17*(x+col+k) + 131*(y+row) + 997*n) & 16383 for k in range(8)]
                        if pixels != expected:
                            self.fail(f'{name} frame {n}, row {row}, column {col}: packed samples changed')

    def test_split(self):
        other = self.root/'next.M00'
        mlv_chunk(self.path, self.frames[:2])
        mlv_chunk(other, self.frames[2:], 1)
        self.assertEqual(check_mlv.check([self.path, other])['frames'], 3)
        with self.assertRaises(ValueError):
            check_mlv.check([other])
        mlv_chunk(other, self.frames[2:], 1, key=122)
        with self.assertRaisesRegex(ValueError, 'changed'):
            check_mlv.check([self.path, other])

    def test_bad_metadata(self):
        for kw in (dict(step=2), dict(x=52), dict(model=1), dict(stride=1000), dict(count=0), dict(count=5),
                   dict(frame_size=1), dict(api=2), dict(pan=(64,18)), dict(extra=-1)):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                mlv_chunk(self.path, self.frames, **kw)
                check_mlv.check([self.path])

    def test_gap_or_repeat(self):
        for tail in ((3, 80700), (1, 80700), (2, 40700), (2, 120700)):
            with self.subTest(tail=tail), self.assertRaises(ValueError):
                mlv_chunk(self.path, self.frames[:2] + [tail])
                check_mlv.check([self.path])

    def test_truncated_last_frame(self):
        mlv_chunk(self.path, self.frames)
        with self.path.open('r+b') as f:
            f.truncate(self.path.stat().st_size-1)
        with self.assertRaisesRegex(ValueError, 'extent'):
            check_mlv.check([self.path])


if __name__ == '__main__':
    unittest.main()

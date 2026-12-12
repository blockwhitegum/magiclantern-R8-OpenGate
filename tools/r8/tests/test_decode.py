# SPDX-License-Identifier: GPL-2.0-or-later
"""Optional, local-only pixel tests. No files are fetched or saved in this tree."""
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import r8burst


class TestLocalDecode(unittest.TestCase):
    def verify(self, sources, preview):
        import numpy as np
        import rawpy
        os.environ.setdefault('OMP_NUM_THREADS', '4')
        tracks, shots = r8burst.plan(sources, limit=3)
        self.assertGreaterEqual(len(shots), 2)
        expected = []
        for i, n in shots:
            with rawpy.RawPy() as raw:
                r8burst.open_frame(raw, sources[i], n)
                x, y, w, h = r8burst.crop_bounds(raw.sizes)
                sensor = np.ascontiguousarray(raw.raw_image[y:y+h, x:x+w], dtype='<u2')
                expected.append(hashlib.sha256(sensor).hexdigest())
                del sensor
        self.assertEqual(len(set(expected)), len(shots), 'Repeated source mosaic')
        with tempfile.TemporaryDirectory(prefix='r8-decode-') as tmp:
            out = Path(tmp)/'output'
            r8burst.export(sources, out, Fraction(30000, 1001), preview=preview, limit=3, verify=True)
            report = json.loads((out/'report.json').read_text(encoding='utf-8'))
            self.assertEqual([t['frames'] for t in report['tracks']], [t.frames for t in tracks])
            self.assertFalse(report['capture_timing_measured'])
            self.assertFalse(report['audio'])
            self.assertTrue(report['dng_pixels_verified'])
            self.assertEqual([(f['input'], f['sample']) for f in report['frames']], shots)
            self.assertEqual([f['sha256_mosaic_u16le'] for f in report['frames']], expected)
            files = sorted((out/'dng').glob('*.dng'))
            self.assertEqual(len(files), len(shots))
            for file, digest in zip(files, expected):
                with rawpy.imread(str(file)) as dng:
                    self.assertEqual(dng.raw_image.shape, (4000, 6000))
                    self.assertEqual(hashlib.sha256(dng.raw_image.astype('<u2', copy=False)).hexdigest(), digest)
            with self.assertRaisesRegex(ValueError, 'round-trip mismatch'):
                r8burst.verify_dng(files[0], expected[1])
            self.assertEqual(report['preview_geometry'], r8burst.preview_geometry(preview))
            self.assertTrue((out/'review.mp4').is_file())  # ffprobe QC already ran in export()

    @unittest.skipUnless(os.environ.get('R8_TEST_ROLL'), 'set R8_TEST_ROLL to one multi-sample CR3')
    def test_multiframe(self):
        self.verify([Path(os.environ['R8_TEST_ROLL'])], '4096x2736')

    @unittest.skipUnless(os.environ.get('R8_TEST_STILLS'), 'set R8_TEST_STILLS to two or three ordered paths')
    def test_ordered_stills(self):
        sources = [Path(s) for s in os.environ['R8_TEST_STILLS'].split(os.pathsep)]
        self.assertIn(len(sources), (2, 3))
        self.verify(sources, '3840x2880')


if __name__ == '__main__':
    unittest.main()

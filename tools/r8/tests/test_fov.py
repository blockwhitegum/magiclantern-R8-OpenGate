# SPDX-License-Identifier: GPL-2.0-or-later
"""No camera assets required. Optional real-roll checks never write to the source."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
HAS_CV = find_spec('cv2') is not None and find_spec('numpy') is not None
if HAS_CV:
    import cv2 as cv
    import numpy as np
    import r8chart
    import r8fov
    import registration as reg


@unittest.skipUnless(HAS_CV, 'install requirements-fov.txt')
class TestFraming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cv.setNumThreads(4)
        cv.setRNGSeed(8)
        cls.gray = r8chart.chart()[56:2104, 384:3456]
        cls.ref = reg.features(cls.gray)

    def test_shifted_uhd_with_moving_foreground(self):
        movie = self.gray[148:-172].copy()
        movie[550:1100, 600:1750] = self.gray[10:560, 1900:3050]
        result = reg.register(self.ref, reg.features(movie))
        self.assertEqual(result['status'], 'consistent')
        np.testing.assert_allclose(result['span_percent'], [100, 84.375], atol=.1)
        np.testing.assert_allclose(result['margin_ltrb_percent'], [0, 148/20.48, 0, 172/20.48], atol=.1)

    def test_full_height_four_three(self):
        image = cv.resize(self.gray, (3456, 2304), interpolation=cv.INTER_LINEAR)[:, 192:-192]
        result = reg.register(self.ref, reg.features(image))
        self.assertEqual(result['status'], 'consistent')
        np.testing.assert_allclose(result['span_percent'], [800/9, 100], atol=.1)

    def test_reject_blank_stretched_or_strong_shift(self):
        for image in (np.zeros_like(self.gray), cv.resize(self.gray, (3072, 1728)), self.gray[250:-70]):
            with self.subTest(shape=image.shape):
                result = reg.register(self.ref, reg.features(image))
                self.assertEqual(result['status'], 'inconclusive')
                self.assertNotIn('span_percent', result)

    def test_reject_central_cluster_and_perspective(self):
        rng = np.random.default_rng(123)
        xy = rng.random((500, 2)) * [1536, 1024]
        cluster = xy * .2 + [600, 400]
        turn = cv.getRotationMatrix2D((768, 512), 1.2, 1.)
        for a, b in [(cluster, cluster), (xy, xy @ turn[:, :2].T + turn[:, 2]),
                     (xy, xy / (1 + xy[:, 0:1]*.0001))]:
            info = reg.fit(a, b, (1024, 1536))
            self.assertEqual(info['status'], 'inconclusive')
            self.assertNotIn('span_percent', info)

    def test_do_not_average_out_camera_motion(self):
        centred = reg.register(self.ref, reg.features(self.gray[160:-160]))
        shifted = reg.register(self.ref, reg.features(self.gray[138:-182]))
        for bad in (shifted, {'status': 'inconclusive'}):
            summary = reg.summarize([centred, bad, centred])
            self.assertEqual(summary['status'], 'inconclusive')
            self.assertNotIn('span_percent', summary)

    def test_unstable_roll_does_not_poison_independent_still(self):
        roll, still, movie = Path('roll'), Path('still'), Path('film')
        target = reg.features(self.gray[160:-160])
        bad = reg.features(np.zeros_like(self.gray))
        def read(path, i):
            return bad if path == roll and i == 2 else self.ref
        def inspect(path):
            return r8fov.cr3.RawTrack(6188, 4120, 14, 3 if path == roll else 1)
        with (patch.object(r8fov, 'raw_frame', side_effect=read),
              patch.object(r8fov.cr3, 'inspect', side_effect=inspect),
              patch.object(r8fov, 'video_frames', return_value=([3840, 2160], dict.fromkeys((1, 2, 3), target)))):
            for ref in (None, still):
                report, gray = r8fov.compare(ref, roll, movie)
                self.assertEqual(report['stability']['status'], 'unreliable')
                self.assertEqual(report['modes']['uhd_input']['status'], 'consistent' if ref else 'inconclusive')
                if ref:
                    self.assertEqual(report['modes']['burst']['status'], 'inconclusive')
                self.assertFalse(report['camera_origin_verified'])
                with tempfile.TemporaryDirectory() as tmp:
                    out = Path(tmp)/'check'
                    r8fov.save_report(out, report, gray)
                    self.assertTrue((out/'overlay.png').is_file())
                    self.assertEqual(json.loads((out/'report.json').read_text()), report)
                    with self.assertRaises(FileExistsError):
                        r8fov.save_report(out, report, gray)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'needs FFmpeg')
    def test_uhd_decode_synthetic_control(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'synthetic.mp4'
            frame = cv.resize(self.gray[160:-160], (3840, 2160))
            subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-n', '-f', 'rawvideo',
                            '-pix_fmt', 'gray', '-s', '3840x2160', '-i', 'pipe:0',
                            '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', str(path)],
                           input=frame.tobytes()*4, check=True)
            size, frames = r8fov.video_frames(path)
            self.assertEqual(size, [3840, 2160])
            self.assertEqual(list(frames), [1, 2, 3])
            info = reg.register(self.ref, frames[2])
            np.testing.assert_allclose(info['span_percent'], [100, 84.375], atol=.15)
            with self.assertRaisesRegex(ValueError, 'frame-for-frame'):
                r8fov.video_frames(path, 7)

    @unittest.skipUnless(os.environ.get('R8_TEST_JPEG_ROLL'), 'set R8_TEST_JPEG_ROLL for the local JPEG check')
    def test_paired_jpeg(self):
        report, _ = r8fov.controls(Path(os.environ['R8_TEST_JPEG_ROLL']), [], False)
        self.assertFalse(report['camera_mode_comparison'])
        group = report['modes']['embedded_jpeg']
        self.assertEqual(group['status'], 'consistent')
        self.assertEqual(len(group['samples']), 3)
        np.testing.assert_allclose(group['span_percent'], [100, 100], atol=.5)


if __name__ == '__main__':
    unittest.main()

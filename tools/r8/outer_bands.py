# SPDX-License-Identifier: GPL-2.0-or-later
"""Look for actual matching detail outside every registered UHD frame."""
import math

import cv2 as cv
import numpy as np


def _patches(image, points):
    patches = [cv.getRectSubPix(image, (21, 21), tuple(p)) for p in points[:, 0]]
    x = np.stack(patches).reshape(len(points), -1).astype('float64')
    x -= x.mean(axis=1, keepdims=True)
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-8)


class OuterBands:
    """Local tracking with no SIFT initialization. For a stationary target only."""
    def __init__(self, reference, video_samples):
        self.reference = reference
        self.points = None
        self.frames = 0
        h, w = reference.shape
        corners = np.asarray([s['corners_px'] for s in video_samples])
        top = math.floor(corners[:, :2, 1].min())
        bottom = math.ceil(corners[:, 2:, 1].max())
        self.bounds = [top, bottom]
        if top <= 42 or bottom >= h - 42:
            return  # No room for independent patches on both sides.
        blurred = cv.GaussianBlur(reference, (5, 5), 1.35)
        parts = []
        # At least 24 pixels from the video edge: more than the patch radius
        # plus allowed motion. Leave room at the outer image boundary too.
        for start, end in ((18, top-24), (bottom+24, h-18)):
            mask = np.zeros_like(reference)
            mask[start:end, 18:-18] = 255
            pts = cv.goodFeaturesToTrack(blurred, maxCorners=180, qualityLevel=.012,
                                         minDistance=16, mask=mask, blockSize=9)
            if pts is None:
                return
            parts.append(pts)
        self.counts = [len(part) for part in parts]
        self.points = np.vstack(parts)
        self.template = _patches(reference, self.points)
        self.persistent = np.ones(len(self.points), dtype=bool)

    def add(self, gray):
        if self.points is None:
            return
        settings = dict(winSize=(21, 21), maxLevel=2)
        dst, ok, _ = cv.calcOpticalFlowPyrLK(self.reference, gray, self.points, None, **settings)
        valid = (ok.ravel() == 1) & np.isfinite(dst).all(axis=(1, 2))
        dst[~valid] = self.points[~valid]
        distance = np.linalg.norm((dst-self.points)[:, 0], axis=1)
        valid &= distance < 8.
        dst[~valid] = self.points[~valid]
        back, ok2, _ = cv.calcOpticalFlowPyrLK(gray, self.reference, dst, None, **settings)
        error = np.linalg.norm((back-self.points)[:, 0], axis=1)
        correlation = (self.template * _patches(gray, dst)).sum(axis=1)
        self.persistent &= valid & (ok2.ravel() == 1) & (error <= .3) & (correlation >= .95)
        self.frames += 1

    def summary(self):
        info = dict(outside_y_px=self.bounds, grid=list(self.reference.shape[::-1]))
        if self.points is None or not self.frames:
            return dict(status='inconclusive', reasons=['insufficient margin or texture'], **info)
        bins = []
        for part in (slice(None, self.counts[0]), slice(self.counts[0], None)):
            xs = self.points[part, 0, 0][self.persistent[part]]
            bins.append(np.histogram(xs, bins=6, range=(0, self.reference.shape[1]))[0].tolist())
        # Counts are evidence of local features, not a resolution measurement.
        supported = all(sum(row) >= 12 and np.count_nonzero(row) >= 4 for row in bins)
        return dict(status='supported' if supported else 'inconclusive', frames=self.frames,
                    anchors=self.counts, matched_all=[sum(row) for row in bins],
                    horizontal_sixths=bins, **info)

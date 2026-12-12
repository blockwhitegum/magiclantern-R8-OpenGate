# SPDX-License-Identifier: GPL-2.0-or-later
"""Conservative image-plane comparisons. No lens calibration or sensor-mode inference."""
from dataclasses import dataclass
import math

import cv2 as cv
import numpy as np

WIDTH = 1536
HEIGHT = 1024


@dataclass
class Frame:
    gray: np.ndarray
    points: np.ndarray
    descriptors: np.ndarray | None


def features(gray):
    """Standardize scale before fitting. All coordinates are from the image edges."""
    h, w = gray.shape
    if not (w >= WIDTH and h >= 720 and gray.dtype == np.uint8):
        raise ValueError('Need a full-resolution grayscale input')
    gray = cv.resize(gray, (WIDTH, round(h * WIDTH / w)), interpolation=cv.INTER_AREA)
    local = cv.createCLAHE(clipLimit=2, tileGridSize=(8, 8)).apply(gray)
    keys, descriptors = cv.SIFT_create(nfeatures=3600, contrastThreshold=.02).detectAndCompute(local, None)
    return Frame(gray, np.array([k.pt for k in keys]) + .5, descriptors)


def _matches(a, b):
    if a is None or b is None or min(len(a), len(b)) < 2:
        return set()
    pairs = cv.BFMatcher().knnMatch(a, b, k=2)
    return {(p.queryIdx, p.trainIdx) for p, q in pairs if p.distance < .79 * q.distance}


def _reject(reason, **data):
    return dict(status='inconclusive', reasons=[reason], **data)


def register(reference, other):
    """Fit target -> reference. Require reciprocal matches away from the centre too."""
    if reference.gray.shape != (HEIGHT, WIDTH):
        raise ValueError('Expected a 3:2 reference')
    ab = _matches(reference.descriptors, other.descriptors)
    ba = _matches(other.descriptors, reference.descriptors)
    pairs = sorted((i, j) for i, j in ab if (j, i) in ba)
    if len(pairs) < 40:
        return _reject('too few reciprocal matches', matches=len(pairs))
    ia, ib = zip(*pairs)
    return fit(other.points[list(ib)], reference.points[list(ia)], other.gray.shape)


def fit(src, dst, shape):
    """Use a similarity model for FOV; a free projective model only as a veto."""
    h, w = shape
    matrix, mask = cv.estimateAffinePartial2D(src, dst, ransacReprojThreshold=3.0,
                                             maxIters=4000, confidence=.999, refineIters=20)
    if matrix is None or not np.isfinite(matrix).all():
        return _reject('similarity fit failed')
    good = mask.ravel() == 1
    count = int(good.sum())
    if count < 36 or count < .55 * len(src):
        return _reject('not enough agreement', matches=len(src), inliers=count)
    a, b = src[good], dst[good]
    hull = cv.contourArea(cv.convexHull(a.astype('f'))) / (w * h)
    span = np.ptp(a, axis=0) / [w, h]
    quadrants = (a[:, 0] > w/2).astype(int) + 2 * (a[:, 1] > h/2)
    if hull < .45 or min(span) < .72 or np.bincount(quadrants, minlength=4).min() < 4:
        return _reject('insufficient frame coverage', inliers=count, hull_fraction=float(hull))

    def project(xy):
        return xy @ matrix[:, :2].T + matrix[:, 2]

    corners = np.array([[0, 0], [w, 0], [w, h], [0, h]], dtype=float)
    homography, _ = cv.findHomography(a, b, 0)
    if homography is None or not np.isfinite(homography).all():
        return _reject('projective cross-check failed')
    alternate = cv.perspectiveTransform(corners[None], homography)[0]
    disagreement = float(np.max(np.linalg.norm(alternate - project(corners), axis=1)))
    residual = float(np.percentile(np.linalg.norm(project(a) - b, axis=1), 90))
    angle = math.degrees(math.atan2(matrix[1, 0], matrix[0, 0]))
    centre = project(np.array([w/2, h/2])) / [WIDTH, HEIGHT] - .5
    scale = math.hypot(*matrix[0, :2])
    fraction = scale * np.array([w/WIDTH, h/HEIGHT])
    # Independent x/y scales: refit all correspondences without imposing the
    # target aspect ratio on the measured footprint. Keep the similarity model
    # for edge locations, unless the two models disagree.
    affine, support = cv.estimateAffine2D(src, dst, ransacReprojThreshold=3.0,
                                          maxIters=4000, confidence=.999, refineIters=20)
    if (affine is None or not np.isfinite(affine).all() or
            support.sum() < max(36, .55 * len(src)) or np.linalg.det(affine[:, :2]) <= 0):
        return _reject('independent axis check failed')
    axes = np.linalg.norm(affine[:, :2], axis=0) * [w/WIDTH, h/HEIGHT]
    reasons = []
    if np.max(np.abs(axes - fraction)) > .003:
        reasons.append('independent axis scales disagree')
    if max(abs(centre)) > .015 or abs(angle) > .5:
        reasons.append('framing changed')
    if residual > 2.2 or disagreement > 3.5:
        reasons.append('residuals or perspective too large')
    if not (.5 <= min(fraction) and max(fraction) <= 1.05):
        reasons.append('scale outside full-frame comparison range')
    info = dict(matches=len(src), inliers=count, hull_fraction=float(hull),
                rotation_deg=angle, centre_offset_percent=(centre * 100).tolist(),
                residual_p90_px=residual, model_disagreement_px=disagreement)
    if reasons:
        return dict(status='inconclusive', reasons=reasons, **info)
    # Keep signed offsets: a shifted frame can extend outside the reference.
    # Angles are removed for spans, not for the diagnostic corner polygon.
    half_margin = (1 - fraction) / 2
    margins = np.r_[half_margin + centre, half_margin - centre]
    return dict(status='consistent', span_percent=(100 * fraction).tolist(),
                affine_span_percent=(100 * axes).tolist(),
                margin_ltrb_percent=(100 * margins).tolist(),
                corners_px=project(corners).tolist(), **info)


def summarize(samples):
    """Do not cherry-pick good frames when a mode moves, drifts or has poor texture."""
    if len(samples) < 2 or any(s['status'] != 'consistent' for s in samples):
        return _reject('one or more unreliable frames', samples=samples)
    spans = np.array([s['span_percent'] for s in samples])
    axes = np.array([s['affine_span_percent'] for s in samples])
    margins = np.array([s['margin_ltrb_percent'] for s in samples])
    if (np.ptp(spans, axis=0).max() > .4 or np.ptp(axes, axis=0).max() > .4 or
            np.ptp(margins, axis=0).max() > .6):
        return _reject('inconsistent framing across samples', samples=samples)
    return dict(status='consistent', samples=samples,
                span_percent=np.median(spans, axis=0).tolist(),
                span_range_pp=np.ptp(spans, axis=0).tolist(),
                affine_span_percent=np.median(axes, axis=0).tolist(),
                affine_span_range_pp=np.ptp(axes, axis=0).tolist(),
                margin_ltrb_percent=np.median(margins, axis=0).tolist(),
                max_residual_p90_px=max(s['residual_p90_px'] for s in samples),
                max_model_disagreement_px=max(s['model_disagreement_px'] for s in samples))

# SPDX-License-Identifier: GPL-2.0-or-later
"""Generate a static, non-repeating alignment target, not a resolution or color chart."""
import argparse
from pathlib import Path

import cv2 as cv
import numpy as np


def chart():
    rng = np.random.default_rng(80302)
    paper, ink = 229, 28
    image = np.full((2160, 3840), paper, np.uint8)
    # Mixed-scale, asymmetric patches, including all four edges. Do not use a
    # periodic chessboard: a cropped target can match one or more cells off.
    for y in range(60, 2160, 120):
        for x in range(60, 3840, 120):
            dx, dy = rng.integers(-13, 14, 2)
            r = int(rng.integers(27, 48))
            p = (int(x+dx), int(y+dy))
            tone = int(rng.choice([ink, ink, 68, 106]))
            if rng.random() < .5:
                cv.circle(image, p, r, tone, -1, cv.LINE_AA)
            else:
                a = float(rng.integers(0, 90))
                box = cv.boxPoints((p, (r*1.6, r*1.7), a))
                cv.fillConvexPoly(image, np.rint(box).astype('int32'), tone, cv.LINE_AA)
            q = (p[0] + int(rng.integers(-r//2, r//2)), p[1] + int(rng.integers(-r//2, r//2)))
            cv.circle(image, q, int(rng.integers(8, r*2//3)), paper, -1, cv.LINE_AA)
            cv.circle(image, (x-50, y-50), int(rng.integers(4, 13)), ink, -1, cv.LINE_AA)
    # Distinct anchors aid rough repeat framing. They need not be visible in full.
    for j, (x, y) in enumerate([(960, 540), (2880, 540), (2880, 1620), (960, 1620)], 1):
        cv.rectangle(image, (x-124, y-124), (x+124, y+124), paper, -1)
        cv.rectangle(image, (x-112, y-112), (x+112, y+112), ink, -1)
        cv.putText(image, str(j), (x-66, y+54), cv.FONT_HERSHEY_DUPLEX, 5.4, paper, 15, cv.LINE_AA)
        for i in range(j):
            cv.circle(image, (x+76, y-76+i*50), 11, paper, -1, cv.LINE_AA)
    centre = (1920, 1080)
    for radius, value in ((233, paper), (209, ink), (190, paper), (146, ink), (124, paper)):
        cv.circle(image, centre, radius, value, -1, cv.LINE_AA)
    for angle in range(0, 360, 45):
        cv.ellipse(image, centre, (100, 100), angle, 0, 22, ink, -1, cv.LINE_AA)
    cv.drawMarker(image, centre, ink, cv.MARKER_CROSS, 501, 10, cv.LINE_AA)
    cv.circle(image, centre, 27, paper, -1, cv.LINE_AA)
    cv.circle(image, centre, 14, ink, -1, cv.LINE_AA)
    return image


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('png', type=Path)
    output = parser.parse_args().png
    if output.suffix.lower() != '.png':
        parser.error('Choose a new .png file')
    ok, png = cv.imencode('.png', chart())
    if not ok:
        raise RuntimeError('PNG encoding failed')
    with output.open('xb') as f:
        f.write(png)

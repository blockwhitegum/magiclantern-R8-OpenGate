/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "geometry.h"

static int gcd(int a, int b)
{
    while (b) {
        int rem = a % b;
        a = b;
        b = rem;
    }
    return a;
}

/* Largest exact aspect ratio in sampled sensor space, subject to the
 * reference MLV Lite constraints. This only crops an existing readout. */
static struct r8_crop fit(const struct r8_sample *s, int num, int den)
{
    /* (w * step_x) / (h * step_y) = num / den. All integer solutions
     * are multiples of the reduced pair. The extra factors are powers of 2:
     * eight-pixel packing, even Bayer rows, and a 16-byte payload
     * (w*h*14 divisible by 128, i.e. w*h divisible by 64). */
    int w = num * s->step_y, h = den * s->step_x;
    int common = gcd(w, h);
    w /= common;
    h /= common;
    while (w % 8 || h % 2 || (w * h) % 64) {
        w *= 2;
        h *= 2;
    }
    int columns = s->x2 - ((s->x1 + 7) & ~7);
    int rows = s->y2 - ((s->y1 + 1) & ~1);
    int k = columns / w;
    if (k > rows / h) k = rows / h;
    if (k < 1) return (struct r8_crop){0};
    w *= k;
    h *= k;
    /* Round the ideal centre to the nearest admissible origin. */
    int x = ((s->x1 + s->x2 - w + 8) / 16) * 8;
    int y = ((s->y1 + s->y2 - h + 2) / 4) * 2;
    return (struct r8_crop){x, y, w, h, (w / 8) * 14 * h};
}

const char *r8_fit_crops(const struct r8_sample *s, struct r8_candidates *out)
{
    *out = (struct r8_candidates){0};
    /* Arithmetic limits, not measured camera limits. Validate before multiplying. */
    if (s->width <= 0 || s->width > 16384 || s->height <= 0 || s->height > 16384 ||
        s->width % 8 || s->bits != 14)
        return "Unsupported RAW raster or packing";
    if (s->pitch < (s->width / 8) * 14 || s->pitch > 65536 ||
        s->frame_size != s->height * s->pitch)
        return "Inconsistent pitch or frame size";
    if (s->x1 < 0 || s->x1 >= s->x2 || s->x2 > s->width ||
        s->y1 < 0 || s->y1 >= s->y2 || s->y2 > s->height)
        return "Invalid active area";
    if (s->step_x < 1 || s->step_x > 16 || s->step_y < 1 || s->step_y > 16)
        return "Unknown sampling";

    struct r8_crop a = fit(s, 3, 2), b = fit(s, 4, 3);
    if (!a.w || !b.w) return "Active area too small for both fits";
    int divisor = 3 * s->step_y;
    int needed = ((s->x2 - s->x1) * 2 * s->step_x + divisor - 1) / divisor;
    int shortfall = needed - (s->y2 - s->y1);
    *out = (struct r8_candidates){a, b, shortfall > 0 ? shortfall : 0};
    return 0;
}

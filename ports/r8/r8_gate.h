/* SPDX-License-Identifier: GPL-2.0-or-later
 * R8 low-res RAW profile for mlv_lite. Pure arithmetic and validation only.
 * LiveView evidence: bilalfakhouri/magiclantern_simplified @ 8d47c76, src/raw.c.
 * These are not 1.6.0 measurements. This code cannot enable a sensor mode.
 */
#ifndef R8_GATE_H
#define R8_GATE_H

struct r8_readout {
    int w, h, pitch, bits;
    int x1, y1, x2, y2;   /* half-open active image, excluding optical black */
    int step_x, step_y;   /* binning + skipping; not a claim about the circuit */
    int fps_milli;
};

struct r8_window { int x, y, w, h; };

/* Only accept the observed R8 1.4.0 low-res, full-field standby geometry.
 * The caller also checks the camera, version and competing recording modes.
 * Do not infer Open Gate from aspect ratio, or from 6192-wide buffers.
 */
static inline const char *r8_plan_window(const struct r8_readout *r, struct r8_window *out)
{
    *out = (struct r8_window){0};
    if (r->w != 2064 || r->h != 688 || r->step_x != 3 || r->step_y != 6)
        return "Need 2064x688 standby RAW (3x6)";
    if (r->bits != 14 || r->pitch != 3612)
        return "Need packed 14-bit RAW";
    if (r->x1 != 52 || r->x2 != 2064 || r->y1 != 16 || r->y2 != 684)
        return "Unknown RAW active area";
    if (!((r->fps_milli >= 23970 && r->fps_milli <= 24000) ||
          (r->fps_milli >= 24990 && r->fps_milli <= 25010) ||
          (r->fps_milli >= 29960 && r->fps_milli <= 30000)))
        return "Select 23.98, 25 or 29.97 fps";

    /* mlv_lite: groups of eight samples, even Bayer phase, 16-byte payload.
     * Keep the widest possible row, then drop the fewest pairs of lines. */
    const int x = (r->x1 + 7) & ~7;
    const int w = (r->x2 & ~7) - x;
    const int row_bytes = w / 8 * r->bits;
    int h = r->y2 - r->y1;
    while (h > 0 && (row_bytes * h) % 16) h -= 2;
    const int y = (r->y1 + (r->y2 - r->y1 - h) / 2) & ~1;
    if (w <= 0 || h <= 0 || y < r->y1 || y + h > r->y2 ||
        (x / 8) * r->bits + row_bytes > r->pitch)
        return "No aligned RAW window";
    *out = (struct r8_window){ x, y, w, h };
    return 0;
}
#endif

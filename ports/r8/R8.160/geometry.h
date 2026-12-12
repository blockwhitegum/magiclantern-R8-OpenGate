/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef R8_SCOPE_GEOMETRY_H
#define R8_SCOPE_GEOMETRY_H

/* A copy of metadata only. No address, image data or write interface. */
struct r8_sample {
    int width, height, pitch, frame_size, bits;
    int x1, y1, x2, y2;       /* active area, ends exclusive */
    int step_x, step_y;       /* binning + skipping, NOT a resampling request */
    int nominal_fps;          /* rounded movie property, not a clock measurement */
    int uhd, low_standby;
};

struct r8_crop {
    int x, y, w, h;           /* stored RAW samples, not square display pixels */
    int payload_bytes;        /* uncompressed packed 14-bit, no MLV headers */
};

struct r8_candidates {
    struct r8_crop three_two, four_three;
    int missing_rows;         /* minimum extra rows for 3:2 at full active width */
};

/* A successful fit never establishes sensor coverage or authorizes recording. */
const char *r8_fit_crops(const struct r8_sample *in, struct r8_candidates *out);

#endif

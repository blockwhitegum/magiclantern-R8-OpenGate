/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef R8_TEST_PATTERN_H
#define R8_TEST_PATTERN_H

#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "R8.160/geometry.h"

/* Independent synthetic pattern. Encode 14-bit samples as an LSB-first bit
 * stream; the tested take code must preserve groups, not decode them. */
static void fill(uint8_t *src, const struct r8_sample *s, unsigned n)
{
    memset(src, 0xCD, (size_t)s->frame_size);
    for (int y = 0; y < s->height; y++) {
        uint8_t *p = src + (size_t)y * s->pitch;
        unsigned pending = 0, bits = 0;
        for (int x = 0; x < s->width; x++) {
            unsigned sample = (17u*x + 131u*y + 997u*n) & 16383;
            pending |= sample << bits;
            bits += 14;
            while (bits >= 8) {
                *p++ = (uint8_t)pending;
                pending >>= 8;
                bits -= 8;
            }
        }
        assert(!bits && !pending);
    }
}

#endif

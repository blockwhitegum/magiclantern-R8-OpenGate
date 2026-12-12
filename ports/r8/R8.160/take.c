/* SPDX-License-Identifier: GPL-2.0-or-later
 * Uncompressed VIDF layout: pinned mlv_rec/mlv.h and mlv_lite.c.
 * Copy 8-sample groups unchanged; never guess the camera's bit order.
 */
#include "take.h"
#include <string.h>

enum { HEADER = 64, SECTOR = 512, MAX_FRAMES = 60 };

/* Use explicit byte stores rather than casting a host struct over a slot. */
static void put16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
}

static void put32(uint8_t *p, uint32_t v)
{
    put16(p, (uint16_t)v);
    put16(p + 2, (uint16_t)(v >> 16));
}

static int same_source(const struct r8_sample *a, const struct r8_sample *b)
{
    return a->width == b->width && a->height == b->height && a->pitch == b->pitch &&
           a->frame_size == b->frame_size && a->bits == b->bits &&
           a->x1 == b->x1 && a->y1 == b->y1 && a->x2 == b->x2 && a->y2 == b->y2 &&
           a->step_x == b->step_x && a->step_y == b->step_y &&
           a->nominal_fps == b->nominal_fps && a->uhd == b->uhd && a->low_standby == b->low_standby;
}

/* Flat, CPU-addressable memory only. Compare distances rather than adding
 * end pointers. Reject aliasing with the control block as well as source. */
static int overlaps(const void *a, size_t an, const void *b, size_t bn)
{
    uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
    return x <= y ? y - x < an : x - y < bn;
}

enum r8_status r8_take_begin(struct r8_take *t, const struct r8_sample *mode,
                             enum r8_aspect aspect, uint32_t fps_milli, uint32_t frames,
                             void *slots, size_t capacity)
{
    struct r8_candidates fits;
    if (!t) return R8_BAD_PLAN;
    *t = (struct r8_take){.status = R8_BAD_PLAN};
    if (!mode || (aspect != R8_THREE_TWO && aspect != R8_FOUR_THREE) ||
        frames < 2 || frames > MAX_FRAMES ||
        (fps_milli != 23976 && fps_milli != 24000 && fps_milli != 25000 &&
         fps_milli != 29970 && fps_milli != 30000) ||
        (unsigned)mode->nominal_fps != (fps_milli + 500) / 1000 ||
        (unsigned)mode->uhd > 1 || (unsigned)mode->low_standby > 1 ||
        r8_fit_crops(mode, &fits))
        return t->status;

    struct r8_crop c = aspect == R8_THREE_TWO ? fits.three_two : fits.four_three;
    /* r8_fit_crops bounds the raster to 16384 squared. Reserve the same
     * four trailer bytes and sector rounding as uncompressed MLV Lite. */
    uint32_t slot = (HEADER + (uint32_t)c.payload_bytes + 4 + SECTOR - 1) & ~(SECTOR - 1u);
    if (!slots || (uintptr_t)slots % 16 || slot > capacity / frames)
        return t->status = R8_NO_SPACE;
    size_t used = (size_t)slot * frames; /* bound checked by division above */
    if (used - 1 > UINTPTR_MAX - (uintptr_t)slots || overlaps(slots, used, t, sizeof(*t)) ||
        overlaps(slots, used, mode, sizeof(*mode)))
        return t->status = R8_NO_SPACE;
    *t = (struct r8_take){.status = R8_OPEN, .mode = *mode, .crop = c, .slots = slots,
                          .slot_bytes = slot, .limit = frames, .fps_milli = fps_milli};
    return t->status;
}

static int on_time(const struct r8_take *t, uint64_t us)
{
    /* Half-frame tolerance, both per-frame and against the first frame.
     * Bound delta before multiplying. With <=60 frames, neither product
     * can overflow even if timestamps start near UINT64_MAX. */
    if (us <= t->last_us || us - t->last_us > 100000) return 0;
    const uint64_t period = 1000000000, half = period / 2;
    uint64_t step = (us - t->last_us) * t->fps_milli;
    uint64_t elapsed = (us - t->first_us) * t->fps_milli;
    uint64_t target = period * t->count;
    return step > half && step < period + half && elapsed > target - half && elapsed < target + half;
}

enum r8_status r8_take_push(struct r8_take *t, const struct r8_sample *mode,
                            const void *src, size_t bytes, uint32_t source_id,
                            uint64_t timestamp_us)
{
    if (!t) return R8_BAD_PLAN;
    if (t->status != R8_OPEN) return t->status;
    if (!mode || !same_source(&t->mode, mode)) return t->status = R8_MODE_CHANGED;
    if (!src || bytes != (size_t)t->mode.frame_size || bytes - 1 > UINTPTR_MAX - (uintptr_t)src ||
        overlaps(src, bytes, t->slots, (size_t)t->slot_bytes * t->limit) ||
        overlaps(src, bytes, t, sizeof(*t)))
        return t->status = R8_BAD_SOURCE;
    if (t->count && source_id != t->next_id) return t->status = R8_BAD_SEQUENCE;
    if (t->count && !on_time(t, timestamp_us)) return t->status = R8_BAD_TIME;

    /* All fallible checks precede the first store. Skip optical black and
     * source padding. No row may include part of the following scanline. */
    const struct r8_crop *c = &t->crop;
    size_t row = (size_t)c->w / 8 * 14;
    size_t x = (size_t)c->x / 8 * 14;
    uint8_t *block = t->slots + (size_t)t->count * t->slot_bytes;
    for (int y = 0; y < c->h; y++) {
        size_t offset = (size_t)(c->y + y) * t->mode.pitch + x;
        memcpy(block + HEADER + (size_t)y * row, (const uint8_t *)src + offset, row);
    }
    size_t end = HEADER + (size_t)c->payload_bytes;
    memset(block + end, 0, t->slot_bytes - end);
    memset(block, 0, HEADER);
    memcpy(block, "VIDF", 4);
    put32(block + 4, t->slot_bytes);
    if (!t->count) t->first_us = timestamp_us;
    uint64_t elapsed = timestamp_us - t->first_us;
    put32(block + 8, (uint32_t)elapsed);
    put32(block + 12, (uint32_t)(elapsed >> 32));
    put32(block + 16, t->count);
    put16(block + 20, (uint16_t)c->x);
    put16(block + 22, (uint16_t)c->y);
    memcpy(block + 24, block + 20, 4); /* no panning */
    put32(block + 28, HEADER - 32);
    t->last_us = timestamp_us;
    t->next_id = source_id + 1u;
    if (++t->count == t->limit) t->status = R8_COMPLETE;
    return t->status;
}

void r8_take_cancel(struct r8_take *t)
{
    if (t && t->status == R8_OPEN) t->status = R8_CANCELLED;
}

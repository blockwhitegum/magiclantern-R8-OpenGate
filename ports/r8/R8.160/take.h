/* SPDX-License-Identifier: GPL-2.0-or-later
 * Bounded, single-producer RAW -> MLV VIDF prototype. No camera bindings.
 */
#ifndef R8_TAKE_H
#define R8_TAKE_H

#include <stddef.h>
#include <stdint.h>
#include "geometry.h"

enum r8_aspect { R8_THREE_TWO, R8_FOUR_THREE };
enum r8_status {
    R8_IDLE, R8_OPEN, R8_COMPLETE, R8_CANCELLED, R8_BAD_PLAN, R8_NO_SPACE,
    R8_BAD_SOURCE, R8_MODE_CHANGED, R8_BAD_SEQUENCE, R8_BAD_TIME,
    R8_SOURCE_LOST, R8_OVERRUN, R8_TIMEOUT
};

/* Caller-owned. Treat fields as read-only after begin. Only `count` whole
 * slots are valid; an aborted prefix is NOT a completed take. */
struct r8_take {
    enum r8_status status;
    struct r8_sample mode;
    struct r8_crop crop;
    uint8_t *slots;
    uint32_t slot_bytes, limit, count, fps_milli, next_id;
    uint64_t first_us, last_us;
};

/* Caller supplies a separate, 16-byte-aligned destination for the whole
 * take. Begin resets any previous state. Use fresh, disjoint control and
 * metadata objects. No allocation, I/O, RAW request or implicit FPS. */
enum r8_status r8_take_begin(struct r8_take *t, const struct r8_sample *mode,
                             enum r8_aspect aspect, uint32_t fps_milli, uint32_t frames,
                             void *slots, size_t capacity);

/* One complete, stable packed-14 frame, not an ML RAW_INFO_UPDATE event.
 * Source needs to remain valid only during this call. The caller is solely
 * responsible for actual memory ownership, coherence and frame readiness. */
enum r8_status r8_take_push(struct r8_take *t, const struct r8_sample *mode,
                            const void *src, size_t bytes, uint32_t source_id,
                            uint64_t timestamp_us);
void r8_take_cancel(struct r8_take *t);

#endif

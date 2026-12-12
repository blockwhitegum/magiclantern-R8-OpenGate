/* SPDX-License-Identifier: GPL-2.0-or-later
 * Completion notifications -> bounded RAW take. No ML or hardware binding.
 */
#ifndef R8_STREAM_H
#define R8_STREAM_H

#include "take.h"

/* A completion notification owns NO memory. The producer stamps the session
 * at subscription, not at delivery. Generation identifies this use of a slot;
 * source_id is the actual frame counter, not a count of callbacks. */
struct r8_ticket {
    uint32_t session, slot, generation, source_id;
};

enum r8_guarantee {
    R8_FRAME_COMPLETE = 1, R8_CPU_READABLE = 2, R8_COHERENT = 4, R8_PINNED = 8
};

struct r8_lease {
    struct r8_ticket actual;
    struct r8_sample mode;
    uint64_t captured_us;
    const void *pixels;
    size_t bytes;
    unsigned guarantees;
};

/* Worker-only, bounded, nonblocking callbacks. try_hold returns 0 if lost,
 * otherwise it must pin the exact generation against reuse until release.
 * Report the slot's OWN identity and capture metadata, not an echo of the
 * request. release must succeed, including on rejected leases. Neither CPU
 * atomics nor these flags can perform DMA cache maintenance or pin a frame.
 * clock_us is a separate monotonic 32-bit watchdog clock, not capture time. */
struct r8_source {
    void *ctx;
    int (*try_hold)(void *, const struct r8_ticket *, struct r8_lease *);
    void (*release)(void *, const struct r8_lease *);
    uint32_t (*clock_us)(void *);
};

enum { R8_QUEUE_DEPTH = 2, R8_STALL_US = 100000 };

/* Zero-init once. One serialized producer, one worker, optional canceller.
 * Only the worker may inspect take. Its output is publishable ONLY after
 * step returns COMPLETE. Even on cancel, run step to a terminal return,
 * then quiesce all callbacks before restart or freeing any storage. */
struct r8_stream {
    struct r8_take take;
    struct r8_source source;
    struct r8_ticket queue[R8_QUEUE_DEPTH];
    uint32_t session, limit, expected_id, last_us;
    uint32_t gate, sent, consumed; /* shared via lock-free atomics */
};

/* Disjoint control, provider, source and output memory, as for r8_take_begin.
 * On OPEN give the new s->session to the producer. Do not recycle sessions. */
enum r8_status r8_stream_begin(struct r8_stream *s, const struct r8_source *source,
                               const struct r8_sample *mode, enum r8_aspect aspect,
                               uint32_t fps_milli, uint32_t frames, void *slots, size_t capacity);

/* Producer: only for verified frame completions, NEVER VSYNC or a metadata
 * update. Returns 1 if queued. No callbacks, pixel access or waiting. */
int r8_stream_ready(struct r8_stream *s, struct r8_ticket ticket);
void r8_stream_cancel(struct r8_stream *s, uint32_t session);

/* Poll even when no events arrive. Processes at most one frame per call. */
enum r8_status r8_stream_step(struct r8_stream *s);

#endif

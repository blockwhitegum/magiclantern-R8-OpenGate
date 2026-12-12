/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "stream.h"
#include "span.h"

_Static_assert(__atomic_always_lock_free(sizeof(uint32_t), 0), "Need lock-free counters");

/* The first stop request wins. Only the worker acknowledges it in take;
 * a cancelled or faulted gate alone does NOT imply a lease was returned. */
static enum r8_status stop(struct r8_stream *s, enum r8_status reason)
{
    uint32_t open = R8_OPEN;
    if (__atomic_compare_exchange_n(&s->gate, &open, reason, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
        return reason;
    return (enum r8_status)open;
}

enum r8_status r8_stream_begin(struct r8_stream *s, const struct r8_source *source,
                               const struct r8_sample *mode, enum r8_aspect aspect,
                               uint32_t fps_milli, uint32_t frames, void *slots, size_t capacity)
{
    if (!s || s->take.status == R8_OPEN) return R8_BAD_PLAN;
    s->gate = R8_BAD_PLAN;
    s->take = (struct r8_take){.status = R8_BAD_PLAN};
    if (!source || !source->try_hold || !source->release || !source->clock_us ||
        s->session == UINT32_MAX) return R8_BAD_PLAN;
    if (r8_take_begin(&s->take, mode, aspect, fps_milli, frames, slots, capacity) != R8_OPEN)
        return s->take.status;
    size_t used = (size_t)s->take.slot_bytes * frames;
    if (r8_overlaps(slots, used, s, sizeof(*s)) || r8_overlaps(slots, used, source, sizeof(*source)))
        return s->take.status = R8_NO_SPACE;

    s->source = *source;
    s->limit = frames;
    s->session++;
    s->sent = s->consumed = 0;
    s->last_us = source->clock_us(source->ctx);
    __atomic_store_n(&s->gate, R8_OPEN, __ATOMIC_RELEASE);
    return R8_OPEN;
}

int r8_stream_ready(struct r8_stream *s, struct r8_ticket ticket)
{
    if (!s || __atomic_load_n(&s->gate, __ATOMIC_ACQUIRE) != R8_OPEN ||
        ticket.session != s->session) return 0;
    uint32_t n = __atomic_load_n(&s->sent, __ATOMIC_RELAXED);
    if (n == s->limit) return 0; /* all requested frames already queued */
    if (n && ticket.source_id != s->expected_id) {
        stop(s, R8_BAD_SEQUENCE);
        return 0;
    }
    if (n - __atomic_load_n(&s->consumed, __ATOMIC_ACQUIRE) >= R8_QUEUE_DEPTH) {
        stop(s, R8_OVERRUN);
        return 0;
    }
    s->queue[n % R8_QUEUE_DEPTH] = ticket;
    s->expected_id = ticket.source_id + 1u;
    __atomic_store_n(&s->sent, n + 1, __ATOMIC_RELEASE);
    return 1;
}

void r8_stream_cancel(struct r8_stream *s, uint32_t session)
{
    if (s && session == s->session) stop(s, R8_CANCELLED);
}

static enum r8_status check_clock(struct r8_stream *s, uint32_t *now)
{
    *now = s->source.clock_us(s->source.ctx);
    if (*now - s->last_us >= R8_STALL_US) return stop(s, R8_TIMEOUT);
    return (enum r8_status)__atomic_load_n(&s->gate, __ATOMIC_ACQUIRE);
}

static enum r8_status copy_held(struct r8_stream *s, struct r8_take *next,
                                const struct r8_ticket *want, const struct r8_lease *held)
{
    const struct r8_ticket *got = &held->actual;
    if (want->session != got->session || want->slot != got->slot ||
        want->generation != got->generation || want->source_id != got->source_id)
        return R8_SOURCE_LOST;
    const unsigned required = R8_FRAME_COMPLETE | R8_CPU_READABLE | R8_COHERENT | R8_PINNED;
    if (held->guarantees != required || r8_overlaps(held->pixels, held->bytes, s, sizeof(*s)))
        return R8_BAD_SOURCE;
    return r8_take_push(next, &held->mode, held->pixels, held->bytes, got->source_id, held->captured_us);
}

enum r8_status r8_stream_step(struct r8_stream *s)
{
    if (!s) return R8_BAD_PLAN;
    if (s->take.status != R8_OPEN) return s->take.status;
    uint32_t now;
    enum r8_status result = check_clock(s, &now);
    if (result != R8_OPEN) return s->take.status = result;
    uint32_t n = s->take.count;
    if (n == __atomic_load_n(&s->sent, __ATOMIC_ACQUIRE)) return R8_OPEN;

    struct r8_ticket ticket = s->queue[n % R8_QUEUE_DEPTH];
    struct r8_lease held = {0};
    if (!s->source.try_hold(s->source.ctx, &ticket, &held))
        return s->take.status = stop(s, R8_SOURCE_LOST);

    /* One exit for every successful hold. Scratch bytes may have been written
     * when a cancel or timeout races copying, but never commit that slot. */
    struct r8_take next = s->take;
    result = check_clock(s, &now);
    if (result == R8_OPEN) result = copy_held(s, &next, &ticket, &held);
    s->source.release(s->source.ctx, &held);
    if (result != R8_OPEN && result != R8_COMPLETE)
        return s->take.status = stop(s, result);
    enum r8_status gate = check_clock(s, &now);
    if (gate == R8_OPEN && result == R8_COMPLETE) gate = stop(s, R8_COMPLETE);
    if (gate != result) return s->take.status = gate;

    s->take = next;
    s->last_us = now;
    __atomic_store_n(&s->consumed, n + 1, __ATOMIC_RELEASE);
    return result;
}

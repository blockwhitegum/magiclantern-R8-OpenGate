/* SPDX-License-Identifier: GPL-2.0-or-later
 * Synthetic producer with two reusable source buffers. No camera calls.
 */
#include <stdio.h>
#ifdef R8_TEST_THREADS
#include <pthread.h>
#include <sched.h>
#endif
#include "R8.160/stream.h"
#include "test_pattern.h"

static const struct r8_sample low = {2064,688,3612,3612*688,14,52,16,2064,684,3,6,25,1,1};
static const struct r8_sample tiny = {128,80,240,240*80,14,5,3,123,79,1,1,25,0,0};
static uint8_t pixels[2][3612*688];
static _Alignas(16) uint8_t slots[3*2400000];
static struct r8_stream stream;
static struct r8_sample producer_mode;
static struct r8_lease frames[2];
static uint32_t now;
static unsigned attempts, releases;
static int pinned, lost;
static void (*during_hold)(void), (*during_release)(void);

static uint32_t clock_us(void *ctx)
{
    assert(ctx == &stream);
    return now;
}

static int hold(void *ctx, const struct r8_ticket *t, struct r8_lease *out)
{
    assert(ctx == &stream && !pinned && t->slot < 2);
    attempts++;
    if (lost) return 0;
    pinned = 1;
    *out = frames[t->slot]; /* actual slot contents, even if already reused */
    if (during_hold) during_hold();
    return 1;
}

static void release(void *ctx, const struct r8_lease *lease)
{
    assert(ctx == &stream && pinned && lease);
    if (during_release) during_release();
    /* Destroy the source immediately; any deferred copy would be wrong. */
    for (unsigned i = 0; i < 2; i++)
        if (lease->pixels == pixels[i]) memset(pixels[i], 0xDC, (size_t)stream.take.mode.frame_size);
    pinned = 0;
    releases++;
}

static const struct r8_source provider = {&stream, hold, release, clock_us};

static void begin(const struct r8_sample *mode, enum r8_aspect aspect, unsigned count)
{
    assert(!pinned);
    attempts = releases = lost = 0;
    during_hold = during_release = NULL;
    producer_mode = *mode;
    memset(slots, 0xA5, mode == &low ? sizeof(slots) : 60000);
    assert(r8_stream_begin(&stream, &provider, mode, aspect, 25000, count, slots, sizeof(slots)) == R8_OPEN);
}

static struct r8_ticket publish(unsigned n)
{
    uint32_t i = n % 2;
    struct r8_ticket t = {stream.session, i, n / 2, UINT32_MAX - 1u + n};
    struct r8_sample mode = producer_mode;
    fill(pixels[i], &mode, n);
    frames[i] = (struct r8_lease){t, mode, 911u + n * 40000u, pixels[i], (size_t)mode.frame_size,
                                R8_FRAME_COMPLETE | R8_CPU_READABLE | R8_COHERENT | R8_PINNED};
    assert(r8_stream_ready(&stream, t));
    return t;
}

static void stopped(enum r8_status why, unsigned committed, unsigned held, unsigned returned)
{
    assert(r8_stream_step(&stream) == why && stream.take.status == why && stream.take.count == committed);
    assert(!pinned && attempts == held && releases == returned);
    r8_stream_cancel(&stream, stream.session);
    assert(!r8_stream_ready(&stream, (struct r8_ticket){.session=stream.session}));
    assert(r8_stream_step(&stream) == why && attempts == held && releases == returned);
}

static void cancel(void) { r8_stream_cancel(&stream, stream.session); }
static void expire(void) { now += R8_STALL_US; }

static void overrun(void)
{
    assert(pinned);
    struct r8_ticket third = frames[1].actual;
    third.source_id++;
    assert(!r8_stream_ready(&stream, third));
}

static void test_rejection(void)
{
    struct r8_source bad = provider;
    bad.release = NULL;
    assert(r8_stream_step(&stream) == R8_IDLE);
    assert(r8_stream_begin(&stream, &bad, &tiny, R8_THREE_TWO, 25000, 3, slots, sizeof(slots)) == R8_BAD_PLAN);
    assert(r8_stream_begin(&stream, &provider, &tiny, R8_THREE_TWO, 25000, 3, slots, 1) == R8_NO_SPACE);
    begin(&tiny, R8_THREE_TWO, 3);
    struct r8_ticket stale = publish(0);
    cancel();
    assert(r8_stream_begin(&stream, &provider, &tiny, R8_THREE_TWO, 25000, 3, slots, sizeof(slots)) == R8_BAD_PLAN);
    stopped(R8_CANCELLED, 0, 0, 0);
    begin(&tiny, R8_THREE_TWO, 3);
    r8_stream_cancel(&stream, stale.session);
    assert(!r8_stream_ready(&stream, stale));
    assert(r8_stream_step(&stream) == R8_OPEN && !attempts);
    publish(0);
    lost = 1;
    stopped(R8_SOURCE_LOST, 0, 1, 0);

    /* Invalid pointers must not even be read on a rejected lease. */
    for (unsigned bit = 1; bit <= R8_PINNED; bit <<= 1) {
        begin(&tiny, R8_THREE_TWO, 3);
        publish(0);
        frames[0].guarantees &= ~bit;
        frames[0].pixels = (const void *)(uintptr_t)1;
        stopped(R8_BAD_SOURCE, 0, 1, 1);
        assert(slots[0] == 0xA5);
    }
#define REJECT(change, why) do { begin(&tiny, R8_THREE_TWO, 3); publish(0); change; \
    stopped(why, 0, 1, 1); assert(slots[0] == 0xA5); } while (0)
    REJECT(frames[0].actual.session--, R8_SOURCE_LOST);
    REJECT(frames[0].actual.generation++, R8_SOURCE_LOST);
    REJECT(frames[0].actual.slot++, R8_SOURCE_LOST);
    REJECT(frames[0].actual.source_id++, R8_SOURCE_LOST);
    REJECT(frames[0].mode.uhd ^= 1, R8_MODE_CHANGED);
    REJECT(frames[0].pixels = slots, R8_BAD_SOURCE);
    REJECT(frames[0].pixels = &stream.queue, R8_BAD_SOURCE);
    REJECT(frames[0].bytes--, R8_BAD_SOURCE);
    REJECT(during_hold = cancel, R8_CANCELLED);
    REJECT(during_hold = expire, R8_TIMEOUT);
#undef REJECT
    puts("Stream: stale sessions, recycled slots, incomplete, incoherent, unpinned and inaccessible frames rejected");
}

static void test_backlog(void)
{
    for (int delta = -1; delta <= 2; delta++) {
        if (delta == 1) continue;
        begin(&tiny, R8_THREE_TWO, 3);
        struct r8_ticket bad = publish(0);
        bad.source_id += delta;
        assert(!r8_stream_ready(&stream, bad));
        stopped(R8_BAD_SEQUENCE, 0, 0, 0);
    }
    begin(&tiny, R8_THREE_TWO, 3);
    publish(0);
    struct r8_ticket third = publish(1);
    third.source_id++;
    assert(!r8_stream_ready(&stream, third));
    stopped(R8_OVERRUN, 0, 0, 0);
    assert(slots[0] == 0xA5);
    begin(&tiny, R8_THREE_TWO, 3);
    publish(0);
    publish(1);
    during_hold = overrun;
    stopped(R8_OVERRUN, 0, 1, 1);
    assert(slots[0] == 0xA5);

    now = UINT32_MAX - 50000;
    begin(&tiny, R8_THREE_TWO, 3);
    now += R8_STALL_US - 1;
    assert(r8_stream_step(&stream) == R8_OPEN);
    now++;
    stopped(R8_TIMEOUT, 0, 0, 0);
    begin(&tiny, R8_THREE_TWO, 3);
    publish(0);
    assert(r8_stream_step(&stream) == R8_OPEN);
    expire();
    publish(1);
    stopped(R8_TIMEOUT, 1, 1, 1);

    for (int i = 0; i < 3; i++) {
        begin(&tiny, R8_THREE_TWO, 2);
        publish(0);
        publish(1);
        assert(r8_stream_step(&stream) == R8_OPEN);
        if (!i) frames[1].captured_us = frames[0].captured_us;
        else during_release = i == 1 ? cancel : expire;
        stopped(!i ? R8_BAD_TIME : i == 1 ? R8_CANCELLED : R8_TIMEOUT, 1, 2, 2);
        assert(!memcmp(slots, "VIDF", 4)); /* previous committed frame survives */
        if (!i) assert(slots[stream.take.slot_bytes] == 0xA5);
    }
    puts("Stream: reorder, repeat, gap, overrun, watchdog wrap, cancel/timeout during final release passed");
}

static void exercise(const struct r8_sample *s, enum r8_aspect aspect, unsigned count, const char *path)
{
    begin(s, aspect, count);
    publish(0);
    for (unsigned i = 0; i < count; i++) {
        if (i + 1 < count) publish(i+1);
        else assert(!r8_stream_ready(&stream, frames[i%2].actual));
        assert(attempts == i && releases == i); /* notification did not acquire pixels */
        now += 40000;
        assert(r8_stream_step(&stream) == (i + 1 == count ? R8_COMPLETE : R8_OPEN));
        assert(stream.take.count == i+1 && pixels[i%2][0] == 0xDC && !pinned);
        const uint8_t *block = slots + (size_t)i * stream.take.slot_bytes;
        assert(!memcmp(block, "VIDF", 4) && block[16] == i);
        struct r8_crop c = stream.take.crop;
        assert(block[64] == (uint8_t)(17*c.x + 131*c.y + 997*i));
    }
    stopped(R8_COMPLETE, count, count, count);
    if (path) {
        FILE *f = fopen(path, "wbx");
        assert(f && fwrite(slots, stream.take.slot_bytes, count, f) == count && !fclose(f));
    }
    printf("Stream: %u frames %dx%d, %u loans returned\n", count, stream.take.crop.w, stream.take.crop.h, releases);
}

#ifdef R8_TEST_THREADS
/* Host stress only: this cooperative fake producer waits for release before
 * overwriting a buffer. A real callback must NOT spin or wait like this. */
static void *produce(void *unused)
{
    (void)unused;
    for (unsigned i = 0; i < 60; i++) {
        while (i - __atomic_load_n(&stream.consumed, __ATOMIC_ACQUIRE) >= 2) sched_yield();
        publish(i);
    }
    return NULL;
}

static void stress(void)
{
    for (int run = 0; run < 64; run++) {
        begin(&tiny, run & 1 ? R8_THREE_TWO : R8_FOUR_THREE, 60);
        pthread_t thread;
        assert(!pthread_create(&thread, NULL, produce, NULL));
        enum r8_status status;
        while ((status = r8_stream_step(&stream)) == R8_OPEN) sched_yield();
        assert(status == R8_COMPLETE && !pthread_join(thread, NULL));
        stopped(R8_COMPLETE, 60, 60, 60);
        struct r8_crop c = stream.take.crop;
        size_t row = (size_t)c.w / 8 * 14;
        for (unsigned i = 0; i < 60; i++) {
            fill(pixels[0], &tiny, i);
            const uint8_t *payload = slots + (size_t)i*stream.take.slot_bytes + 64;
            for (int y = 0; y < c.h; y++)
                assert(!memcmp(payload + y*row, pixels[0] + (y+c.y)*tiny.pitch + c.x/8*14, row));
        }
    }
    puts("Stream: 64 x 60 synthetic frames across two host threads; all cropped payloads match");
}
#endif

int main(int argc, char **argv)
{
    if (argc != 1 && argc != 3) return 2;
    test_rejection();
    test_backlog();
#ifdef R8_TEST_THREADS
    stress();
#endif
    exercise(&tiny, R8_THREE_TWO, 60, NULL);
    exercise(&low, R8_THREE_TWO, 3, argc == 3 ? argv[1] : NULL);
    exercise(&low, R8_FOUR_THREE, 3, argc == 3 ? argv[2] : NULL);
    return 0;
}

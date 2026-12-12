/* SPDX-License-Identifier: GPL-2.0-or-later
 * Host-side fixtures only. No ML headers, real frames, or camera access.
 */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "R8.160/take.h"

static const struct r8_sample low = {2064,688,3612,3612*688,14,52,16,2064,684,3,6,25,1,1};
static const struct r8_sample tiny = {128,80,240,240*80,14,5,3,123,79,1,1,25,0,0};
static _Alignas(16) uint8_t arena[16 + 3*2400000 + 16];
static uint8_t src[3612*688];
static uint8_t *const slots = arena + 16;
static const size_t available = sizeof(arena) - 32;

static void poison(void) { memset(arena, 0xA5, sizeof(arena)); }

static void check_bytes(const uint8_t *p, size_t n, uint8_t value)
{
    for (size_t i = 0; i < n; i++) assert(p[i] == value);
}

/* Independent synthetic pattern. Encode 14-bit samples as an LSB-first bit
 * stream; the tested take code must preserve groups, not decode them. */
static void fill(const struct r8_sample *s, unsigned n)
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

static uint32_t get32(const uint8_t *p)
{
    uint32_t v = 0;
    for (int i = 3; i >= 0; i--) v = (v << 8) | p[i];
    return v;
}

static void check_slot(const struct r8_take *t, unsigned n, uint64_t us)
{
    const uint8_t *p = slots + (size_t)n * t->slot_bytes;
    const struct r8_crop c = t->crop;
    assert(!memcmp(p, "VIDF", 4) && get32(p+4) == t->slot_bytes);
    assert((get32(p+8) | ((uint64_t)get32(p+12) << 32)) == us);
    assert(get32(p+16) == n && get32(p+20) == (uint32_t)(c.x + 65536*c.y));
    assert(get32(p+24) == get32(p+20) && get32(p+28) == 32);
    check_bytes(p+32, 32, 0);
    int row = c.w * 14 / 8;
    for (int y = 0; y < c.h; y++) {
        const uint8_t *from = src + t->mode.pitch * (y + c.y) + c.x * 14 / 8;
        assert(!memcmp(p + 64 + row*y, from, (size_t)row));
    }
    size_t end = 64u + c.payload_bytes;
    assert(t->slot_bytes % 512 == 0 && t->slot_bytes >= end + 4 && t->slot_bytes < end + 516);
    check_bytes(p + end, t->slot_bytes - end, 0);
}

static void exercise(struct r8_sample mode, enum r8_aspect aspect, uint32_t rate,
                     unsigned frames, const char *output)
{
    struct r8_take t;
    poison();
    mode.nominal_fps = (int)((rate + 500)/1000);
    assert(r8_take_begin(&t, &mode, aspect, rate, frames, slots, available) == R8_OPEN);
    size_t total = (size_t)frames * t.slot_bytes;
    assert(r8_take_begin(&t, &mode, aspect, rate, frames, slots, total-1) == R8_NO_SPACE);
    assert(r8_take_begin(&t, &mode, aspect, rate, frames, slots, total) == R8_OPEN);
    for (unsigned i = 0; i < frames; i++) {
        fill(&mode, i);
        uint64_t elapsed = (1000000000ULL * i + rate/2) / rate;
        uint64_t stamp = UINT64_MAX - 3000000 + elapsed;
        enum r8_status state = r8_take_push(&t, &mode, src, (size_t)mode.frame_size, UINT32_MAX-1+i, stamp);
        assert(state == (i+1 == frames ? R8_COMPLETE : R8_OPEN) && t.count == i+1);
        check_slot(&t, i, elapsed);
    }
    assert(r8_take_push(&t, NULL, NULL, 0, 0, 0) == R8_COMPLETE && t.count == frames);
    r8_take_cancel(&t);
    assert(t.status == R8_COMPLETE);
    check_bytes(arena, 16, 0xA5);
    check_bytes(slots + total, available + 16 - total, 0xA5);
    if (mode.width == low.width) {
        printf("Synthetic VIDF: %dx%d @ (%d,%d), %u bytes/slot, %u frames\n",
               t.crop.w, t.crop.h, t.crop.x, t.crop.y, t.slot_bytes, t.count);
        if (output) {
            FILE *f = fopen(output, "wbx"); /* new test file only */
            assert(f && fwrite(slots, 1, total, f) == total && !fclose(f));
        }
    }
}

static void test_errors(void)
{
    _Alignas(16) struct r8_take t = {0};
    struct r8_sample mode = tiny;
    size_t bytes = (size_t)tiny.frame_size;
    poison();
    fill(&tiny, 1);
    assert(r8_take_push(&t, &mode, src, bytes, 7, 700) == R8_IDLE);
#define BEGIN() r8_take_begin(&t, &tiny, R8_THREE_TWO, 25000, 3, slots, available)
#define PUSH(id, us) r8_take_push(&t, &mode, src, bytes, id, us)
    assert(r8_take_begin(&t, &mode, R8_THREE_TWO, 25000, 1, slots, available) == R8_BAD_PLAN);
    assert(r8_take_begin(&t, &mode, R8_FOUR_THREE, 25000, 61, slots, available) == R8_BAD_PLAN);
    assert(r8_take_begin(&t, &mode, R8_FOUR_THREE, 25000, 3, slots+1, available) == R8_NO_SPACE);
    assert(r8_take_begin(&t, &mode, R8_THREE_TWO, 25000, 3, &t, available) == R8_NO_SPACE);
    assert(r8_take_begin(&t, &mode, R8_THREE_TWO, 29970, 3, slots, available) == R8_BAD_PLAN);
    assert(r8_take_begin(&t, &mode, R8_THREE_TWO, 0, 3, slots, available) == R8_BAD_PLAN);
    assert(r8_take_begin(&t, &mode, (enum r8_aspect)2, 25000, 3, slots, available) == R8_BAD_PLAN);
    mode.pitch = 1;
    assert(r8_take_begin(&t, &mode, R8_THREE_TWO, 25000, 3, slots, available) == R8_BAD_PLAN);
    mode = tiny;
    assert(BEGIN() == R8_OPEN);
    r8_take_cancel(&t);
    assert(PUSH(7, 700) == R8_CANCELLED && !t.count);
    assert(BEGIN() == R8_OPEN && r8_take_push(&t, &mode, NULL, bytes, 7, 700) == R8_BAD_SOURCE);
    assert(BEGIN() == R8_OPEN && r8_take_push(&t, &mode, src, bytes-1, 7, 700) == R8_BAD_SOURCE);
    assert(BEGIN() == R8_OPEN && r8_take_push(&t, &mode, slots + t.slot_bytes, bytes, 7, 700) == R8_BAD_SOURCE);
    assert(BEGIN() == R8_OPEN && r8_take_push(&t, &mode, arena, bytes, 7, 700) == R8_BAD_SOURCE);
    check_bytes(arena, sizeof(arena), 0xA5);
#define OPEN_ONE() do { assert(BEGIN() == R8_OPEN && PUSH(7, 700) == R8_OPEN); } while (0)
#define REJECT(field) do { OPEN_ONE(); mode.field++; assert(PUSH(8,40700) == R8_MODE_CHANGED); \
    mode = tiny; assert(PUSH(8,40700) == R8_MODE_CHANGED && t.count == 1); } while (0)
    REJECT(width); REJECT(height); REJECT(pitch); REJECT(frame_size); REJECT(bits);
    REJECT(x1); REJECT(y1); REJECT(x2); REJECT(y2); REJECT(step_x); REJECT(step_y);
    REJECT(nominal_fps); REJECT(uhd); REJECT(low_standby);
    OPEN_ONE(); assert(PUSH(7,40700) == R8_BAD_SEQUENCE);
    OPEN_ONE(); assert(PUSH(9,40700) == R8_BAD_SEQUENCE);
    const uint64_t bad[] = {699, 700, 20700, 60700, 80700, UINT64_MAX};
    for (unsigned i = 0; i < sizeof(bad) / sizeof(bad[0]); i++) {
        OPEN_ONE(); assert(PUSH(8,bad[i]) == R8_BAD_TIME && t.count == 1);
    }
    OPEN_ONE(); r8_take_cancel(&t); assert(PUSH(8,40700) == R8_CANCELLED && t.count == 1);
    check_slot(&t, 0, 0);
    check_bytes(slots + t.slot_bytes, t.slot_bytes * 2, 0xA5);
    OPEN_ONE(); assert(PUSH(8,50700) == R8_OPEN && PUSH(9,100700) == R8_BAD_TIME && t.count == 2);
    check_bytes(slots + 2*t.slot_bytes, t.slot_bytes, 0xA5);
    puts("Take: bounds, overlap, mode changes, gap, duplicate, drift, cancel and latched stop passed");
}

/* Hypothetical square-sample input, NOT a camera LiveView measurement.
 * Stress the large byte offsets with distinct first and last row values. */
static void test_large(void)
{
    const struct r8_sample s = {6000,4000,10500,42000000,14,0,0,6000,4000,1,1,30,1,0};
    const size_t slot = (42000000u + 64 + 4 + 511) & ~511u;
    struct r8_take t;
    uint8_t *input = malloc((size_t)s.frame_size);
    uint8_t *mem = malloc(2*slot + 15);
    assert(input && mem);
    uint8_t *out = mem + ((0u - (uintptr_t)mem) & 15u);
    assert(r8_take_begin(&t, &s, R8_THREE_TWO, 29970, 2, out, 2*slot) == R8_OPEN);
    assert(t.slot_bytes == slot && t.crop.payload_bytes == s.frame_size);
    for (int i = 0; i < 2; i++) {
        for (int y = 0; y < s.height; y++)
            memset(input + y*s.pitch, (y + 113*i) & 255, (size_t)s.pitch);
        assert(r8_take_push(&t, &s, input, (size_t)s.frame_size, (uint32_t)i, 33367u*i) ==
               (i ? R8_COMPLETE : R8_OPEN));
        assert(!memcmp(out + i*slot + 64, input, (size_t)s.frame_size));
    }
    assert(out[64] == 0 && out[64+s.frame_size-1] == (3999 & 255));
    printf("Synthetic 6000x4000: %u bytes/slot, %u frames, payloads match\n", t.slot_bytes, t.count);
    free(mem);
    free(input);
}

int main(int argc, char **argv)
{
    if (argc != 1 && argc != 3) return 2;
    test_errors();
    test_large();
    const uint32_t rates[] = {23976, 24000, 25000, 29970, 30000};
    for (unsigned i = 0; i < sizeof(rates) / sizeof(rates[0]); i++)
        exercise(tiny, R8_THREE_TWO, rates[i], 60, NULL); /* padded stride */
    exercise(low, R8_THREE_TWO, 25000, 3, argc == 3 ? argv[1] : NULL);
    exercise(low, R8_FOUR_THREE, 25000, 3, argc == 3 ? argv[2] : NULL);
    return 0;
}

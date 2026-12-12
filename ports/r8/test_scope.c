/* SPDX-License-Identifier: GPL-2.0-or-later
 * Exercise the real menu / callback logic against a small fake ML surface.
 * check_arm.py separately checks the reference ML headers and object imports.
 */
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>

#define R8SCOPE_HOST_TEST
#define COUNT(a) (sizeof(a) / sizeof((a)[0]))
#define CBR_RET_CONTINUE 0u
#define CBR_RET_ERROR (~0u)
#define MENU_SELECT_FUNC(f) void f(void *priv, int delta)
#define MENU_UPDATE_FUNC(f) void f(struct menu_entry *entry, struct display *info)
#define MENU_SET_VALUE(...) snprintf(info->value, sizeof(info->value), __VA_ARGS__)
#define MENU_SET_RINFO(...) snprintf(info->rinfo, sizeof(info->rinfo), __VA_ARGS__)
#define MENU_SET_HELP(...) do { if (entry->selected) snprintf(info->help, sizeof(info->help), __VA_ARGS__); } while (0)
#define MENU_SET_WARNING(level, ...) do { info->severity = level; snprintf(info->warning, sizeof(info->warning), __VA_ARGS__); } while (0)
#define MODULE_INFO_START()
#define MODULE_INIT(f) static unsigned (*const init)(void) = f;
#define MODULE_DEINIT(f) static unsigned (*const deinit)(void) = f;
#define MODULE_INFO_END()
#define MODULE_CBRS_START()
#define MODULE_CBR(event, func, ctx) static unsigned (*const event)(unsigned) = func;
#define MODULE_CBRS_END()

enum { IT_ACTION, MENU_WARN_INFO, MENU_WARN_NOT_WORKING };
struct display { char value[35], rinfo[30], help[100], warning[100]; int severity; };
struct menu_entry {
    const char *name, *help;
    void (*select)(void *, int);
    void (*update)(struct menu_entry *, struct display *);
    int icon_type, selected;
};
static struct menu_entry *item;
static const char *camera = "R8", *firmware = "1.6.0";
static int lv = 1, lv_paused, movie = 1, RECORDING, lv_dispsize = 1, video_mode_crop;
static int video_mode_fps = 30, video_mode_uhd = 1, video_mode_standby_low_res = 1;
static int enabled = 1, queries, video_mode_resolution;
static unsigned now_ms;
static void (*on_clock)(void), (*on_query)(void);

/* Inject deterministic preemption inside clock and RAW state reads. */
static int get_ms_clock(void)
{
    if (on_clock) on_clock();
    return (int)now_ms;
}
static struct {
    unsigned api_version;
    void *buffer;
    int width, height, pitch, frame_size, bits_per_pixel;
    struct { int y1, x1, y2, x2; } active_area;
} raw_info = {1, &enabled, 2064, 688, 3612, 3612*688, 14, {16, 52, 684, 2064}};
static struct { int binning_x, skipping_x, binning_y, skipping_y; } raw_capture_info = {3, 0, 1, 5};

static int is_camera(const char *m, const char *v) { return !strcmp(m, camera) && !strcmp(v, firmware); }
static int is_movie_mode(void) { return movie; }
static int raw_lv_is_enabled(void)
{
    queries++;
    if (on_query) on_query();
    return enabled;
}
static void menu_add(const char *name, struct menu_entry *m, int count)
{
    assert(!item && !strcmp(name, "Debug") && count == 2);
    item = m;
    item[0].selected = item[1].selected = 1;
}
static void menu_remove(const char *name, struct menu_entry *m, int count)
{
    assert(item == m && !strcmp(name, "Debug") && count == 2);
    item = NULL;
}

#include "R8.160/r8scope.c"

static struct display draw(void)
{
    struct display d = {0};
    item->update(item, &d);
    return d;
}

static struct display once(void)
{
    item->select(NULL, 1);
    assert(CBR_RAW_INFO_UPDATE(0) == CBR_RET_CONTINUE);
    struct display d = draw();
    item->select(NULL, 1);
    assert(!strcmp(draw().value, "OFF"));
    return d;
}

static void test_observer(void)
{
    camera = "R6";
    assert(init() == CBR_RET_ERROR && !item);
    camera = "R8";
    firmware = "1.4.0";
    assert(init() == CBR_RET_ERROR && !item);
    firmware = "1.5.0";
    assert(init() == CBR_RET_ERROR && !item);
    firmware = "1.6.0";
    assert(!init() && item && !strcmp(draw().value, "OFF"));
    item->select(NULL, 1);
    item->select(NULL, -1); /* cancel before a RAW update */
    assert(!CBR_RAW_INFO_UPDATE(0) && !queries && !strcmp(draw().value, "OFF"));
    item->select(NULL, 1);
    assert(!queries && !CBR_RAW_INFO_UPDATE(0) && queries == 1);
    raw_info.width = 0; /* later metadata cannot overwrite the held event */
    assert(!CBR_RAW_INFO_UPDATE(0) && queries == 1);
    struct display d = draw();
    assert(!strcmp(d.value, "Held 2064x688 14b"));
    assert(strstr(d.help, "X[52,2064) Y[16,684) step 3x6 pitch 3612"));
    assert(strstr(d.rinfo, "set 30 UHD:1 low:1"));
    assert(d.severity == MENU_WARN_INFO && strstr(d.warning, "3:2 1992x664, 4:3 1760x660"));
    item->select(NULL, 1);
    raw_info.width = 2064;
#define BLOCK(field, bad) do { int saved = field; field = bad; d = once(); \
    assert(d.severity == MENU_WARN_NOT_WORKING && !strstr(d.warning, "3:2")); field = saved; } while (0)
    BLOCK(lv, 0); BLOCK(lv_paused, 1); BLOCK(movie, 0); BLOCK(RECORDING, 1);
    BLOCK(lv_dispsize, 5); BLOCK(video_mode_crop, 1); BLOCK(raw_info.api_version, 2);
    BLOCK(enabled, 0); BLOCK(enabled, -1); BLOCK(raw_info.bits_per_pixel, 12);
    BLOCK(video_mode_fps, 0); BLOCK(video_mode_resolution, 1); BLOCK(video_mode_uhd, -1);
    BLOCK(video_mode_standby_low_res, 2); BLOCK(raw_capture_info.binning_x, 0); BLOCK(raw_info.pitch, 100);
#undef BLOCK
    raw_info.buffer = NULL;
    assert(!strcmp(once().value, "Rejected"));
    raw_info.buffer = &enabled;
    item->select(NULL, 1);
    int before = queries;
    assert(!deinit() && !item && !CBR_RAW_INFO_UPDATE(0) && queries == before);
    assert(!init() && !strcmp(draw().value, "OFF") && !deinit());
    puts("Observer: identity, opt-in, cancel, one-shot, state/metadata rejection and reset passed");
}

static void cancel_in_query(void)
{
    on_query = NULL;
    item->select(NULL, 1);
}

static void rearm_in_clock(void)
{
    on_clock = NULL;
    item->select(NULL, 1);
    item->select(NULL, 1);
}

static void change_in_query(void)
{
    on_query = NULL;
    movie = 0;
}

static void event_in_clock(void)
{
    on_clock = NULL;
    assert(!CBR_RAW_INFO_UPDATE(0));
}

static void test_wait(void)
{
    assert(!init());
    int before = queries;
    enabled = 0;
    item->select(NULL, 1);
    assert(!strcmp(draw().value, "RAW LV off"));
    enabled = -1;
    assert(!strcmp(draw().value, "RAW LV unknown"));
    enabled = 1;
    now_ms += 4999;
    assert(!CBR_SECONDS_CLOCK(0) && !strcmp(draw().value, "Waiting"));
    assert(!CBR_RAW_INFO_UPDATE(0) && queries == before + 4);
    now_ms += 6000;
    video_mode_uhd = 0;
    assert(!CBR_SECONDS_CLOCK(0) && strstr(draw().rinfo, "UHD:1")); /* historical */
    video_mode_uhd = 1;
    item->select(NULL, 1);

    /* Expire via tick (menu closed), event itself, or menu; include unsigned
     * wrap and the signed boundary in the core's int millisecond clock. */
    for (int i = 0; i < 3; i++) {
        now_ms = (i == 0 ? UINT_MAX : INT_MAX) - 2000u;
        enabled = i != 0;
        item->select(NULL, 1);
        now_ms += 4999;
        assert(!CBR_SECONDS_CLOCK(0));
        assert(!strcmp(draw().value, i ? "Waiting" : "RAW LV off"));
        before = queries;
        now_ms++;
        if (i == 0) assert(!CBR_SECONDS_CLOCK(0));
        if (i == 1) assert(!CBR_RAW_INFO_UPDATE(0));
        assert(!strcmp(draw().value, "Timed out"));
        assert(!CBR_RAW_INFO_UPDATE(0) && queries == before);
        item->select(NULL, 1);
    }

    int *changes[] = {&video_mode_fps, &video_mode_uhd, &video_mode_standby_low_res,
                      &lv_dispsize, &RECORDING, &video_mode_crop, &lv_paused, &movie};
    for (unsigned i = 0; i < COUNT(changes); i++) {
        item->select(NULL, 1);
        *changes[i] ^= 1;
        if (i % 2) assert(!CBR_SECONDS_CLOCK(0));
        else assert(!CBR_RAW_INFO_UPDATE(0));
        *changes[i] ^= 1;
        assert(!CBR_RAW_INFO_UPDATE(0) && !strcmp(draw().value, "Invalid mode"));
        item->select(NULL, 1);
    }
    item->select(NULL, 1);
    on_query = change_in_query;
    assert(!CBR_RAW_INFO_UPDATE(0) && !strcmp(draw().value, "Invalid mode"));
    movie = 1;
    item->select(NULL, 1);
    item->select(NULL, 1);
    on_query = cancel_in_query;
    assert(!CBR_RAW_INFO_UPDATE(0) && !strcmp(draw().value, "OFF"));
    item->select(NULL, 1);
    now_ms += 6000;
    on_clock = rearm_in_clock;
    assert(!CBR_SECONDS_CLOCK(0) && !strcmp(draw().value, "Waiting"));
    on_clock = event_in_clock;
    assert(!CBR_SECONDS_CLOCK(0) && strstr(draw().value, "Held"));
    assert(!deinit() && !CBR_SECONDS_CLOCK(0));
    puts("Wait: RAW status, deadline, rollover, invalidation, re-arm and preemption passed");
}

static struct display census(void)
{
    struct display d = {0};
    item[1].update(&item[1], &d);
    return d;
}

static void event_set(void) { item[1].select(NULL, 1); }

static void replace_census(void)
{
    on_clock = NULL;
    event_set(); /* cancel while an old poll is preempted */
    event_set();
    assert(!CBR_VSYNC(0));
}

static void tick_in_poll(void)
{
    on_clock = NULL;
    assert(!CBR_VSYNC(0));
}

static void test_census(void)
{
    assert(!init() && !strcmp(item[1].name, "R8 LV events"));
    assert(!CBR_VSYNC(0) && !strcmp(census().value, "OFF"));
    now_ms = UINT_MAX - 3000;
    int before = queries;
    event_set();
    on_clock = tick_in_poll;
    for (int i = 0; i < 150; i++) assert(!CBR_VSYNC(0));
    assert(on_clock == tick_in_poll); /* no clock reads on VSYNC */
    on_clock = NULL;
    assert(!CBR_RAW_INFO_UPDATE(0) && !CBR_RAW_INFO_UPDATE(0) && queries == before);
    now_ms += 4999;
    assert(!strcmp(census().value, "Counting"));
    now_ms += 201;
    on_clock = tick_in_poll; /* one more callback during the closing poll */
    assert(!CBR_SECONDS_CLOCK(0));
    struct display d = census();
    assert(!strcmp(d.value, "V:151 RAW:2 / 5200ms") && strstr(d.warning, "synthetic"));
    assert(!CBR_VSYNC(0) && !CBR_RAW_INFO_UPDATE(0) && !strcmp(census().value, d.value));
    event_set();

    /* Both checks may be armed together. A held snapshot neither supplies
     * a VSYNC nor terminates the independent event window. */
    event_set();
    assert(strstr(once().value, "Held"));
    now_ms += 5000;
    assert(!strcmp(census().value, "V:0 RAW:1 / 5000ms"));
    event_set();
    event_set();
    now_ms += 5500;
    on_clock = replace_census;
    assert(!CBR_SECONDS_CLOCK(0) && !strcmp(census().value, "Counting"));
    now_ms += 5000;
    assert(!strcmp(census().value, "V:1 RAW:0 / 5000ms"));
    event_set();
    event_set();
    lv_paused = 1;
    assert(!CBR_SECONDS_CLOCK(0));
    lv_paused = 0;
    assert(!strcmp(census().value, "Invalid mode"));
    event_set();
    event_set();
    now_ms += 6501;
    assert(!strcmp(census().value, "Invalid sample"));
    event_set();
    for (int raw = 0; raw <= 1; raw++) {
        event_set();
        for (int i = 0; i < 1024; i++) assert(!(raw ? CBR_RAW_INFO_UPDATE(0) : CBR_VSYNC(0)));
        assert(!strcmp(census().value, "Invalid sample"));
        event_set();
    }
    event_set();
    assert(!deinit() && !CBR_VSYNC(0) && !CBR_RAW_INFO_UPDATE(0));
    assert(!init() && !strcmp(census().value, "OFF") && !deinit());
    puts("Events: independent VSYNC/RAW counts, measured span, rollover, re-arm, overflow and invalidation passed");
}

/* Independent oracle: try all packed widths, keeping the largest legal one. */
static int best_width(const struct r8_sample *s, int num, int den)
{
    int max = 0;
    for (int w = 8; ((s->x1+7)&~7) + w <= s->x2; w += 8) {
        int h = w * s->step_x * den / (s->step_y * num);
        if (h <= 0 || h % 2 || ((s->y1+1)&~1) + h > s->y2 || (w/8)*14*h % 16) continue;
        if (w * s->step_x * den == h * s->step_y * num) max = w;
    }
    return max;
}

static void verify(const struct r8_sample *s, struct r8_crop c, int num, int den, int expected)
{
    assert(c.w == expected && c.w * s->step_x * den == c.h * s->step_y * num);
    assert(c.x >= s->x1 && c.y >= s->y1 && c.x + c.w <= s->x2 && c.y + c.h <= s->y2);
    assert(c.x % 8 == 0 && c.w % 8 == 0 && c.y % 2 == 0 && c.h % 2 == 0);
    int dx = c.x * 2 + c.w - s->x1 - s->x2, dy = c.y * 2 + c.h - s->y1 - s->y2;
    assert(dx >= -8 && dx <= 8 && dy >= -2 && dy <= 2);
    assert(c.payload_bytes == (c.w / 8) * 14 * c.h && c.payload_bytes % 16 == 0);
    assert((c.x + c.w) / 8 * 14 <= s->pitch);
}

static void test_geometry(void)
{
    struct r8_candidates out;
    const struct r8_sample uhd = {3840, 2160, 6720, 6720*2160, 14, 0, 0, 3840, 2160, 1, 1, 30, 1, 0};
    assert(!r8_fit_crops(&uhd, &out));
    assert(out.missing_rows == 400); /* cropping the sides is NOT open gate */
    verify(&uhd, out.three_two, 3, 2, 3240);
    verify(&uhd, out.four_three, 4, 3, 2880);
    const struct r8_sample full = {6000, 4000, 10500, 10500*4000, 14, 0, 0, 6000, 4000, 1, 1, 25, 0, 0};
    assert(!r8_fit_crops(&full, &out) && !out.missing_rows);
    verify(&full, out.three_two, 3, 2, 6000);
    verify(&full, out.four_three, 4, 3, 5328);
#define INVALID(field, bad) do { struct r8_sample s = full; s.field = bad; \
    out.three_two.w = out.four_three.w = out.missing_rows = 123; \
    assert(r8_fit_crops(&s, &out) && !out.three_two.w && !out.four_three.w && !out.missing_rows); } while (0)
    INVALID(bits, 12); INVALID(width, 5999); INVALID(width, INT_MAX); INVALID(height, INT_MIN);
    INVALID(pitch, INT_MAX); INVALID(pitch, 10499); INVALID(frame_size, 0); INVALID(x1, -1);
    INVALID(y1, 4000); INVALID(x2, 6001); INVALID(y2, 4001); INVALID(step_x, 0);
    INVALID(step_y, 17); INVALID(x2, 1); INVALID(y2, 1);
#undef INVALID
    int count = 0;
    for (int sx = 1; sx <= 16; sx++) for (int sy = 1; sy <= 16; sy++)
    for (int x = 0; x < 8; x++) for (int y = 0; y < 2; y++) {
        struct r8_sample s = {1024, 704, 1800, 704*1800, 14, x, y, 1024-sy, 704-sx, sx, sy, 24, 0, 0};
        int a = best_width(&s, 3, 2), b = best_width(&s, 4, 3);
        const char *error = r8_fit_crops(&s, &out);
        assert(!!error == (!a || !b));
        if (!error) {
            verify(&s, out.three_two, 3, 2, a);
            verify(&s, out.four_three, 4, 3, b);
        }
        count++;
    }
    printf("Geometry: %d independent alignment/sampling comparisons + full, UHD and invalid cases passed\n", count);
}

int main(void)
{
    test_observer();
    test_wait();
    test_census();
    test_geometry();
    return 0;
}

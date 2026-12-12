/* SPDX-License-Identifier: GPL-2.0-or-later
 * Passive, one-shot ML RAW metadata observer. No recorder, mode changes,
 * buffer reads, file I/O, camera constants or persistent configuration.
 */
#ifndef R8SCOPE_HOST_TEST
#include <module.h>
#include <dryos.h>
#include <property.h>
#include <menu.h>
#include <raw.h>
#include <timer.h>
#endif
#include "geometry.h"

/* Each wait gets a new tag: a preempted poll must not expire a later
 * request after SET -> cancel -> SET. Only the low bits are the state. */
enum phase { INACTIVE, OFF, WAITING, BUSY, HELD, EXPIRED, CHANGED, CANCEL };
enum { STATE_MASK = 7, WAIT_MS = 5000 };
static unsigned phase, started_ms, armed_mode;
static struct r8_sample held;
static const char *rejected;

/* Menu, clock and RAW callbacks can run on different tasks. BUSY owns held
 * and rejected. No waiting for another task inside the RAW semaphore. */
_Static_assert(__atomic_always_lock_free(sizeof(phase), 0), "Need lock-free handoff");
static unsigned get_phase(void)
{
    return __atomic_load_n(&phase, __ATOMIC_ACQUIRE);
}

static int transition(unsigned from, unsigned to)
{
    return __atomic_compare_exchange_n(&phase, &from, to, 0,
                                       __ATOMIC_ACQ_REL, __ATOMIC_RELAXED);
}

static void finish(unsigned tag, unsigned next)
{
    if (!transition(tag | BUSY, tag | next))
        transition(tag | CANCEL, tag | OFF);
}

/* Only compare known, idle movie configurations. The reference R8 reports
 * resolution 0 for both FHD and UHD, with a separate UHD flag. */
static unsigned movie_context(void)
{
    int rate = video_mode_fps, uhd = video_mode_uhd, low = video_mode_standby_low_res;
    if (!lv || lv_paused || !is_movie_mode() || RECORDING || lv_dispsize != 1 ||
        video_mode_crop || video_mode_resolution || rate < 1 || rate > 255 ||
        (unsigned)uhd > 1 || (unsigned)low > 1)
        return 0;
    return (unsigned)(rate * 4 + uhd * 2 + low);
}

static const char *read_metadata(struct r8_sample *s, unsigned mode)
{
    if (raw_lv_is_enabled() != 1 || raw_info.api_version != 1 || !raw_info.buffer)
        return "No supported RAW LV snapshot";
    *s = (struct r8_sample){
        .width = raw_info.width, .height = raw_info.height,
        .pitch = raw_info.pitch, .frame_size = raw_info.frame_size,
        .bits = raw_info.bits_per_pixel,
        .x1 = raw_info.active_area.x1, .y1 = raw_info.active_area.y1,
        .x2 = raw_info.active_area.x2, .y2 = raw_info.active_area.y2,
        .step_x = raw_capture_info.binning_x + raw_capture_info.skipping_x,
        .step_y = raw_capture_info.binning_y + raw_capture_info.skipping_y,
        .nominal_fps = mode >> 2, .uhd = (mode >> 1) & 1,
        .low_standby = mode & 1,
    };
    return 0;
}

/* Poll with the menu closed as well. Recheck on the event itself: a
 * late/missing tick must never admit a late snapshot. Polling does not take
 * BUSY and cannot swallow the only RAW event. No pixel or RAW request API. */
static void observe(int raw_event)
{
    unsigned p = get_phase();
    if ((p & STATE_MASK) != WAITING) return;
    unsigned tag = p & ~STATE_MASK;
    unsigned start = __atomic_load_n(&started_ms, __ATOMIC_RELAXED);
    unsigned mode = __atomic_load_n(&armed_mode, __ATOMIC_RELAXED);
    if ((unsigned)get_ms_clock() - start >= WAIT_MS)
        transition(p, tag | EXPIRED);
    else if (movie_context() != mode)
        transition(p, tag | CHANGED);
    else if (raw_event && transition(p, tag | BUSY)) {
        rejected = read_metadata(&held, mode);
        finish(tag, movie_context() == mode ? HELD : CHANGED);
    }
}

static unsigned int r8_on_tick(unsigned int unused)
{
    (void)unused;
    observe(0);
    return CBR_RET_CONTINUE;
}

static unsigned int r8_on_raw(unsigned int unused)
{
    (void)unused;
    observe(1);
    return CBR_RET_CONTINUE;
}

static MENU_SELECT_FUNC(r8_select)
{
    (void)priv;
    (void)delta;
    unsigned p = get_phase(), tag = p & ~STATE_MASK;
    if ((p & STATE_MASK) == OFF) {
        tag += STATE_MASK + 1u;
        if (!transition(p, tag | BUSY)) return;
        unsigned mode = movie_context();
        __atomic_store_n(&armed_mode, mode, __ATOMIC_RELAXED);
        __atomic_store_n(&started_ms, (unsigned)get_ms_clock(), __ATOMIC_RELAXED);
        finish(tag, mode ? WAITING : CHANGED);
        return;
    }
    /* If a callback wins the race, cancel that same request, never a new one. */
    while ((p & ~STATE_MASK) == tag) {
        unsigned state = p & STATE_MASK;
        if (state == INACTIVE || state == CANCEL || state == OFF) return;
        if (transition(p, tag | (state == BUSY ? CANCEL : OFF))) return;
        p = get_phase();
    }
}

static MENU_UPDATE_FUNC(r8_display)
{
    observe(0);
    unsigned p = get_phase(), tag = p & ~STATE_MASK;
    unsigned state = p & STATE_MASK;
    if (state == WAITING) {
        int enabled = raw_lv_is_enabled();
        MENU_SET_VALUE("%s", enabled == 1 ? "Waiting" : enabled == 0 ? "RAW LV off" : "RAW LV unknown");
        MENU_SET_HELP("Listening for 5s. SET cancels. This module never enables RAW.");
        return;
    }
    if (state == CHANGED || state == EXPIRED) {
        MENU_SET_VALUE("%s", state == CHANGED ? "Invalid mode" : "Timed out");
        MENU_SET_WARNING(MENU_WARN_NOT_WORKING, "%s. SET clears.", state == CHANGED ?
                         "Need unchanged, uncropped 1x movie standby" : "No RAW update within 5s");
        return;
    }
    if (state != HELD || !transition(p, tag | BUSY)) {
        MENU_SET_VALUE("%s", state == BUSY ? "Busy" : "OFF");
        return;
    }
    struct r8_sample s = held;
    const char *error = rejected;
    finish(tag, HELD);
    if (error) {
        MENU_SET_VALUE("Rejected");
        MENU_SET_WARNING(MENU_WARN_NOT_WORKING, "%s. SET clears.", error);
        return;
    }
    MENU_SET_VALUE("Held %dx%d %db", s.width, s.height, s.bits);
    MENU_SET_RINFO("set %d UHD:%d low:%d", s.nominal_fps, s.uhd, s.low_standby);
    MENU_SET_HELP("X[%d,%d) Y[%d,%d) step %dx%d pitch %d; SET clears.",
                  s.x1, s.x2, s.y1, s.y2, s.step_x, s.step_y, s.pitch);
    struct r8_candidates fits;
    error = r8_fit_crops(&s, &fits);
    if (error) {
        MENU_SET_WARNING(MENU_WARN_NOT_WORKING, "%s. No fit.", error);
        return;
    }
    MENU_SET_WARNING(MENU_WARN_INFO, "Fits only: 3:2 %dx%d, 4:3 %dx%d. Full-width 3:2 needs %d extra rows.",
                     fits.three_two.w, fits.three_two.h, fits.four_three.w,
                     fits.four_three.h, fits.missing_rows);
}

static struct menu_entry scope_menu[] = {
    {
        .name = "R8 RAW snapshot",
        .select = r8_select,
        .update = r8_display,
        .icon_type = IT_ACTION,
        .help = "SET: inspect next RAW update. No recording.",
    }
};

static unsigned int r8_init(void)
{
    if (!is_camera("R8", "1.6.0")) return CBR_RET_ERROR;
    __atomic_store_n(&phase, (get_phase() & ~STATE_MASK) | OFF, __ATOMIC_RELEASE);
    menu_add("Debug", scope_menu, COUNT(scope_menu));
    return 0;
}

static unsigned int r8_deinit(void)
{
    __atomic_store_n(&phase, (get_phase() & ~STATE_MASK) | INACTIVE, __ATOMIC_RELEASE);
    menu_remove("Debug", scope_menu, COUNT(scope_menu));
    return 0;
}

MODULE_INFO_START()
    MODULE_INIT(r8_init)
    MODULE_DEINIT(r8_deinit)
MODULE_INFO_END()

MODULE_CBRS_START()
    MODULE_CBR(CBR_SECONDS_CLOCK, r8_on_tick, 0)
    MODULE_CBR(CBR_RAW_INFO_UPDATE, r8_on_raw, 0)
MODULE_CBRS_END()

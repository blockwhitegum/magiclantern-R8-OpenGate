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
#endif
#include "geometry.h"

enum phase { INACTIVE, OFF, WAITING, BUSY, HELD };
static unsigned phase;
static struct r8_sample held;
static const char *rejected;

/* Menu and raw callback can run on different tasks. Do not sleep, allocate,
 * draw or try to reacquire the core's RAW semaphore inside the callback. */
_Static_assert(__atomic_always_lock_free(sizeof(phase), 0), "Need lock-free handoff");
static int transition(unsigned from, unsigned to)
{
    return __atomic_compare_exchange_n(&phase, &from, to, 0,
                                       __ATOMIC_ACQ_REL, __ATOMIC_RELAXED);
}

static const char *read_metadata(struct r8_sample *s)
{
    if (!lv || lv_paused || !is_movie_mode() || RECORDING)
        return "Not idle movie LiveView";
    if (lv_dispsize != 1 || video_mode_crop)
        return "Zoom or movie crop is active";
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
        .nominal_fps = video_mode_fps, .uhd = video_mode_uhd,
        .low_standby = video_mode_standby_low_res,
    };
    return 0;
}

static unsigned int r8_on_raw(unsigned int unused)
{
    (void)unused;
    if (__atomic_load_n(&phase, __ATOMIC_RELAXED) == WAITING && transition(WAITING, BUSY)) {
        rejected = read_metadata(&held);
        transition(BUSY, HELD);
    }
    return CBR_RET_CONTINUE;
}

static MENU_SELECT_FUNC(r8_select)
{
    (void)priv;
    (void)delta;
    unsigned state = __atomic_load_n(&phase, __ATOMIC_RELAXED);
    if (state == OFF) transition(OFF, WAITING);
    else if (state == WAITING || state == HELD) transition(state, OFF);
}

static MENU_UPDATE_FUNC(r8_display)
{
    unsigned state = __atomic_load_n(&phase, __ATOMIC_RELAXED);
    if (state != HELD || !transition(HELD, BUSY)) {
        MENU_SET_VALUE("%s", state <= OFF ? "OFF" : "Waiting");
        if (state > OFF) MENU_SET_HELP("Waiting for a RAW update. SET cancels; no RAW request sent.");
        return;
    }
    struct r8_sample s = held;
    const char *error = rejected;
    transition(BUSY, HELD);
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
    __atomic_store_n(&phase, OFF, __ATOMIC_RELEASE);
    menu_add("Debug", scope_menu, COUNT(scope_menu));
    return 0;
}

static unsigned int r8_deinit(void)
{
    __atomic_store_n(&phase, INACTIVE, __ATOMIC_RELEASE);
    menu_remove("Debug", scope_menu, COUNT(scope_menu));
    return 0;
}

MODULE_INFO_START()
    MODULE_INIT(r8_init)
    MODULE_DEINIT(r8_deinit)
MODULE_INFO_END()

MODULE_CBRS_START()
    MODULE_CBR(CBR_RAW_INFO_UPDATE, r8_on_raw, 0)
MODULE_CBRS_END()

/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdio.h>
#include "r8_gate.h"

int main(void)
{
    const struct r8_readout good = {2064, 688, 3612, 14, 52, 16, 2064, 684, 3, 6, 25000};
    struct r8_window win;
    struct r8_readout r;
    const int rates[] = {23976, 25000, 29970};
    for (unsigned i = 0; i < sizeof rates / sizeof rates[0]; ++i) {
        r = good;
        r.fps_milli = rates[i];
        assert(!r8_plan_window(&r, &win));
        assert(win.x == 56 && win.y == 18 && win.w == 2008 && win.h == 664);
        assert(win.w * win.h * r.bits / 8 % 16 == 0);
        assert((win.x + win.w) * r.bits / 8 <= r.pitch);
        assert(win.h * r.step_y / r.step_x == 1328);
    }
#define REJECT(field, value) do { \
        r = good; r.field = (value); win = (struct r8_window){1,2,3,4}; \
        assert(r8_plan_window(&r, &win)); \
        assert(!(win.x || win.y || win.w || win.h)); \
    } while (0)
    REJECT(w, 6192); REJECT(h, 1168); REJECT(h, 3496); REJECT(h, 4120);
    REJECT(pitch, 3611); REJECT(bits, 12); REJECT(bits, 10);
    REJECT(x1, 50); REJECT(x2, 2062); REJECT(y1, 15); REJECT(y2, 685);
    REJECT(step_x, 0); REJECT(step_y, 3); REJECT(step_x, 1);
    REJECT(fps_milli, 0); REJECT(fps_milli, 59940); REJECT(fps_milli, 27000);
    puts("R8 window: 3 accepted, 17 rejected; aligned 2008x664 at (56,18)");
    return 0;
}

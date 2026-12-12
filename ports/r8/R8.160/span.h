/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef R8_SPAN_H
#define R8_SPAN_H

#include <stdint.h>
#include <stddef.h>

/* Non-empty spans in flat CPU memory. Compare distances rather than
 * constructing (possibly wrapping) end pointers. Not an alias detector
 * for different mappings of the same physical memory. */
static inline int r8_overlaps(const void *a, size_t an, const void *b, size_t bn)
{
    uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
    return x <= y ? y - x < an : x - y < bn;
}

#endif

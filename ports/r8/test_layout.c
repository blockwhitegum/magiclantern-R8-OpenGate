/* SPDX-License-Identifier: GPL-2.0-or-later
 * Compile only, with the reference ARM headers. Never linked into r8scope.
 * Check wire offsets used by take.c and tools/r8/check_mlv.py, independently
 * of the host's pointer width and the synthetic file-header fixtures. */
#include <stddef.h>
#include <module.h>
#include <dryos.h>
#include <raw.h>
#include <mlv.h>

#define SIZE(type, n) _Static_assert(sizeof(type) == (n), #type " size")
#define AT(type, field, n) _Static_assert(offsetof(type, field) == (n), #type "." #field)
SIZE(mlv_file_hdr_t, 52);
AT(mlv_file_hdr_t, videoFrameCount, 36);
AT(mlv_file_hdr_t, sourceFpsNom, 44);
SIZE(mlv_vidf_hdr_t, 32);
AT(mlv_vidf_hdr_t, blockSize, 4);
AT(mlv_vidf_hdr_t, timestamp, 8);
AT(mlv_vidf_hdr_t, frameNumber, 16);
AT(mlv_vidf_hdr_t, cropPosX, 20);
AT(mlv_vidf_hdr_t, cropPosY, 22);
AT(mlv_vidf_hdr_t, panPosX, 24);
AT(mlv_vidf_hdr_t, panPosY, 26);
AT(mlv_vidf_hdr_t, frameSpace, 28);
SIZE(mlv_rawi_hdr_t, 180);
AT(mlv_rawi_hdr_t, xRes, 16);
AT(mlv_rawi_hdr_t, raw_info.api_version, 20);
AT(mlv_rawi_hdr_t, raw_info.height, 28);
AT(mlv_rawi_hdr_t, raw_info.pitch, 36);
AT(mlv_rawi_hdr_t, raw_info.frame_size, 40);
AT(mlv_rawi_hdr_t, raw_info.bits_per_pixel, 44);
AT(mlv_rawi_hdr_t, raw_info.active_area.y1, 72);
SIZE(mlv_rawc_hdr_t, 32);
AT(mlv_rawc_hdr_t, binning_x, 24);
AT(mlv_rawc_hdr_t, skipping_y, 27);
SIZE(mlv_idnt_hdr_t, 84);
AT(mlv_idnt_hdr_t, cameraModel, 48);

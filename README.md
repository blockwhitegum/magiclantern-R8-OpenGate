# EOS R8 Open Gate Lab

**R8 固件 1.6.0：暂无可安装版本，尚未实现机内 Open Gate MP4 或连续全高 RAW。**
本分支提供 [简体中文指南与验证记录](docs/r8/README.md)、[电脑端 CR3 工具](tools/r8/)、
[同机位视野实测](docs/r8/FRAMING.md)、[面向 1.6.0 的只读检查模块](ports/r8/R8.160/r8scope.c)和[短时 RAW 缓冲原型](ports/r8/R8.160/take.c)。
只读模块监听已有 RAW 更新，不启动数据流。缓冲原型单独用合成帧测试，未接入相机。电脑生成的预览不是机内视频。
**请勿在 R8 上使用下方 R6 的安装说明或文件。**

**Research branch, not an R8 firmware release.** The [offline tools](tools/r8/) inspect stock
CR3 files and export 3:2 Bayer DNGs and optional silent review movies. One camera-written R8 1.6.0
burst roll passed full-sequence pixel round-trip checks. The [one-shot observer](ports/r8/R8.160/) targets **R8 1.6.0** but is only
compile-checked against reference ML interfaces. The [in-memory VIDF prototype](ports/r8/R8.160/take.c)
uses synthetic frames only and is not linked into the observer. The separate [MLV Lite experiment](ports/r8/mlv_lite.patch)
targets **R8 1.4.0**. No working 1.6.0 core, in-camera MP4 or continuous
full-height RAW has been demonstrated here. New R8 work is AI-generated, pending human review.

<details>
<summary>Inherited EOS R6 1.9.0 README — R6 only, NOT instructions for an R8</summary>

Magic Lantern for the Canon EOS R6
==================================

**Open gate 4K in 3:2 and 4:3, anamorphic preview, shutter angle, ALL-I, true 24.00p, two-hour clips and more, on the original EOS R6 (firmware 1.9.0).**

Magic Lantern (ML) runs next to Canon's firmware, straight from the memory card. This unofficial
fork brings it to the R6, with extra video features.

> **Experimental and unofficial.** It is not an official Magic Lantern release and not endorsed by
> the ML team, so please report problems here, not to them. The R6 code was written with the help
> of AI (it started from andrewpoison's LLM-assisted port and was extended with Claude), and every
> such commit says so. It has been tested on one camera, comes with no warranty (GPL, see
> [`COPYING`](COPYING)), and is not for work that matters yet.

## What's new on the R6

| | Feature | What you get |
|---|---|---|
| 🎞️ | **Open&nbsp;gate&nbsp;4K** | Record the **whole sensor height**: 4096x2736 in 3:2, or 3840x2880 in 4:3 for anamorphic lenses. HEVC 4:2:2 10-bit with Canon Log, or H.264. 25p, 29.97p, 23.98p. The clips play on the camera too, whole picture. *Module, experimental.* |
| 🔭 | **Anamorphic&nbsp;preview** | See your anamorphic lens **desqueezed** on the screen and in the viewfinder, sharp and smooth, also while recording, and in playback. 1.25x, 1.33x, 1.5x, 1.6x, 1.8x or 2x, with open gate 4:3 too, and on HDMI with open gate. |
| 📐 | **Shutter&nbsp;angle** | Set the shutter as on cinema cameras: **360° to 45°** with the main dial, 180° and 172.8° included, also while recording. It follows the frame rate, exact to one sensor line, also with open gate. |
| 🎬 | **True&nbsp;24.00p** | Cinema 24.00 fps in 4K UHD, with Canon's own 24.00p setting. *Module, experimental.* |
| ✂️ | **ALL-I** | Canon's own **For editing (ALL-I)**, hidden on the R6, now in Movie rec. quality: 4K UHD and FHD up to 30p, also in Canon Log. 4K is 470 Mbps, use a V90 card. |
| ⏱️ | **Clips&nbsp;up&nbsp;to&nbsp;1:59:59** | Record for two hours in one clip up to 30p, and play it back on the camera. 50/60p up to 59:59, high frame rate (100/120p) up to 29:59. |
| 🌡️ | **Heat&nbsp;timer** | **2x, 3x or 4x**: slows Canon's time-based 4K limit. The real temperature sensors still protect the camera. |
| 🖥️ | **REC&nbsp;with&nbsp;HDMI&nbsp;+&nbsp;screen** | Record to the card with the image on the camera screen and an HDMI monitor at once. |
| 📋 | **Info&nbsp;screen&nbsp;with&nbsp;HDMI** | The HDMI monitor gets the clean picture, the camera screen your settings in big text: REC time, exposure, format, battery, temperature, heat budget. A red frame while recording. |
| 💾 | **Format,&nbsp;keep&nbsp;ML** | Format the card from Canon's menu and ML is put back for you ("Format card, keep ML"). |
| 🗑️ | **Erase&nbsp;on&nbsp;both&nbsp;cards** | Recording to both cards? Erase a clip in playback and its copy on the other card goes too. |
| 🖼️ | **Cropmarks** | Framing guides on the LiveView, including your own bitmaps. |

The modules sit in the **Modules** tab and turn on from the ML menu; open gate and 24.00p are
used one at a time. Their limits are in their own info screen on the camera.

### Open gate 4K

The whole sensor height in one frame: frame it once, then crop the same clip for widescreen,
square and vertical. With an anamorphic lens, choose 4:3: 3840x2880 from the full sensor height,
ready to desqueeze in post. **Display > Anamorphic** shows it desqueezed while you shoot, and
the clips play back on the camera with the whole picture.

<p align="center"><img src="docs/r6/img/open-gate-frame.jpg" alt="An open gate 4K frame from the R6, 4096x2736, with 16:9, 1:1 and 9:16 framings inside it" width="800"><br>
<em>One open gate frame from the R6: 4096x2736, with room for 16:9, 1:1 and 9:16.</em></p>

### On the camera

<p align="center"><img src="docs/r6/img/info-screen.png" alt="Info screen with HDMI on the R6 camera screen while recording: REC 0:07, card space, shutter angle 180°, ISO, white balance, 4K 25p, battery, temperature, open gate off, heat budget, red frame" width="720"><br>
<em>The info screen while recording: the camera screen shows your settings, the HDMI monitor the clean picture.</em></p>

<table>
<tr>
<td width="50%"><img src="docs/r6/img/movie-menu.png" alt="ML Movie menu on the R6: time limit 59:59, REC with HDMI + screen, shutter angle 180°, heat timer, ALL-I, 24.00p, open gate 4K"></td>
<td width="50%"><img src="docs/r6/img/internal-temp.png" alt="Debug > Internal Temp: the R6's temperature sensors, heat timer and heat budget"></td>
</tr>
<tr>
<td align="center"><em>The Movie menu: clip length, HDMI + screen, shutter angle, heat timer, ALL-I, 24.00p and open gate.</em></td>
<td align="center"><em>Internal Temp: every sensor, the heat timer and the heat budget, live.</em></td>
</tr>
</table>

## Also included

- **Spotmeter, false color, waveform and vectorscope**, in photo and movie mode, also while recording.
- **Temperatures and the heat timer** in the LiveView bar, **battery in %**.
- **ML menu while recording**, with the dials moving the menu.
- **Red display** for night and astro, motion detect, screenshots, Lua scripts, file manager.
- **USB file transfer** (PTP) on builds that enable it.

Zebras, focus peaking, the histogram, the intervalometer, the bulb timer and silent shooting
(Canon's electronic shutter) are left to Canon, which already does them well. Not available yet:
RAW / MLV video ([research notes](docs/r6/RAW.md)), dual ISO, and Lua scripts that change camera settings.

## Getting started

Your camera must be on firmware **1.9.0** (Canon menu > Setup > Firmware). Any other firmware:
ML refuses to start.

1. **Turn on the boot flag**, once, with the script in [`tools/r6/bootflag-enable/`](tools/r6/bootflag-enable/)
   (an SDHC card of 32 GB or less, in slot 2).
2. **Prepare the card**: format it in the camera, unzip the zip from the
   **[latest release](https://github.com/simoneluconi/magiclantern-eosr/releases/latest)** to it, and set
   the card flags with the tools in [`tools/r6/`](tools/r6/).
3. **Power on** and press the **Trash** button: that's the ML menu.

The full walkthrough is in [INSTALL](docs/r6/INSTALL.md).

## Guides

- [Installing](docs/r6/INSTALL.md)
- [Using ML on the R6](docs/r6/USAGE.md): buttons, every feature, updating
- [Troubleshooting](docs/r6/TROUBLESHOOTING.md)
- [Overheating and the 29:59 limit](docs/r6/OVERHEAT.md)
- [USB / PTP transfer](docs/r6/USB-PTP.md)
- [Research and developer notes](#research-and-developer-notes): open gate internals, video unlocks, hidden Canon features, RAW, porting notes

On the camera, press **INFO** on a menu entry for its help page.

## Research and developer notes

How the R6 extras work inside, and what was found along the way. For developers and the curious;
firmware addresses are for R6 1.9.0. All R6 docs are listed in [docs/r6](docs/r6/README.md).

| Notes | What's inside |
|---|---|
| [Open gate internals](docs/r6/OPEN-GATE-INTERNALS.md) | Open gate 4K on DIGIC X: sensor readout, LiveView pipeline, buffers, encoder and playback at 4096x2736 |
| [Video unlocks](docs/r6/VIDEO-UNLOCKS.md) | How ALL-I, true 24.00p and clips up to 1:59:59 were unlocked |
| [Hidden Canon features](docs/r6/HIDDEN-FEATURES.md) | 4K DCI (and why it fails), Canon Log 3, pre-recording, FHD 24.00p |
| [RAW video](docs/r6/RAW.md) | The LiveView raw tap, card slots and data rates, Canon's own RAW encoder |
| [Porting notes](docs/r6/PORTING-NOTES.md) | patch_mmu, dials and the CameraConductor, redraw while recording, menu text widths |
| [Developer tools](tools/r6/ptp/README.md) | Drive the camera over USB: call functions, read memory, flash, screenshots |

## Problems and ideas

Open an issue in this repository. Say which build you used and what you did step by step. If the
camera hung, say how it came back (battery pull, card out).

## Thanks

- The **Magic Lantern** developers, for ML and the DIGIC X groundwork: [magiclantern.fm](https://www.magiclantern.fm/)
- **andrewpoison**, for the first R6 1.9.0 port
- **lclevy**, for the [Canon Basic examples](https://github.com/lclevy/cbasic_examples) behind the boot flag scripts
- The **CHDK** project, for the PTP protocol and `ptpcam`

GPL v2, like Magic Lantern. Canon and EOS are trademarks of Canon Inc.; this project is not
affiliated with Canon.

</details>

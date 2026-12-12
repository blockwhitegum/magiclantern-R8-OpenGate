R8 RAW snapshot
===============

Passive movie standby checks for an R8 1.6.0 core.
Listens for up to five seconds in unchanged 1x movie standby. RAW LV off
means no existing stream is enabled; a timeout is not a sensor result.
Does not request RAW, read pixels, change modes or record. Fits describe
crops of a held sample, not full-sensor coverage. Source experiment only.

The separate LV events item counts VSYNC and RAW info callbacks over a
measured interval. VSYNC may be timer-driven. Neither count demonstrates
sensor cadence, a completed frame, CPU access or buffer ownership.

:Author: OpenAI Codex (experimental fork, pending review)
:License: GPLv2+
:Summary: Inspect RAW metadata and count callbacks. No recording.

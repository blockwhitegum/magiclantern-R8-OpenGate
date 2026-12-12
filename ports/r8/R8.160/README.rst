R8 RAW snapshot
===============

Passive, one-shot movie standby metadata check for an R8 1.6.0 core.
Listens for up to five seconds in unchanged 1x movie standby. RAW LV off
means no existing stream is enabled; a timeout is not a sensor result.
Does not request RAW, read pixels, change modes or record. Fits describe
crops of a held sample, not full-sensor coverage. Source experiment only.

:Author: OpenAI Codex (experimental fork, pending review)
:License: GPLv2+
:Summary: Inspect one existing RAW update, not a recording feature.

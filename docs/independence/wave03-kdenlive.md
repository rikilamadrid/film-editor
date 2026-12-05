# Wave 03 - Creative Benchmark 001 on Kdenlive 26.08.3 / MLT 7.43.0

Direct project construction, one `.kdenlive` per aspect ratio. No creative-quality claim is made here; an independent reviewer judges.
Outputs: `/Volumes/WORKPRINT87/04 - Production Scratch/SPLICE87 Independence/benchmark-001/w03-kdenlive/`
(`benchmark001_h16x9|v9x16.kdenlive` + `.mp4`, `render.sh`, `render_*.log`, `*.build.json`, `contact_*.png`).
Generator: `tools/independence/kdenlive_bench001.py` (called by `kdenlive_project.py --variant`). Rebuild: `kdenlive_bench001.py EDIT OUT --variant v9x16 --media-dir SOURCES --gain-db 4.2`.

## Measurements (full-quality melt, `/usr/bin/time -l`, run sequentially, nothing else running)
| delivery | wall | peak RSS | size | LUFS / TP | probe |
|---|---|---|---|---|---|
| h16x9 | 35.6 s | 2.86 GB | 13 MB | -16.4 / -2.6 dBTP | h264 High 1920x1080 yuv420p tv bt709 30 fps, 45.000 s, aac 48k stereo (~304 kbps) |
| v9x16 | 38.4 s | 2.84 GB | 13 MB | -16.4 / -2.6 dBTP | h264 High 1080x1920, same |
sha256 (first 12): h `6e3e2b920604`, v `a075046ea4a5`. Video is CRF 18 (about 2 Mbps; the spec allows CRF 18).
Loudness: one static gain (+4.2 dB on music and every SFX clip, i.e. the edit list's -4 dB music becomes ~0 dB) measured on a dev render: -20.7 LUFS before, -16.5 after.
Dev renders: 480x270 melt, ~40 s each. black frames > 0.2 s: 0 in both. colour_trc/primaries are not tagged by melt (range tv, space bt709 only).

## Structure
- Tracks: black, audio A1 (music), A2 (23 SFX; first-fit, none overlap so one track), then 29 video tracks in first-fit pools: V1 base, V2 second shot layer,
  V3 matte-reveal shot, A pool (8 polaroid frames), B pool (8 photos, scarf, route legs), C pool (titles, markers, counter steps).
- Audio (crash avoidance): video tracks carry no audio (`hide="audio"`), no audio `mix`, no `volume`, no `panner`, no luma/mix structure at all.
  The only `volume` filters are one per audio clip (24 total: music keyframed level, SFX constant gain). Sequence-level `mix` exists only for the 2 audio tracks
  (2 in the file). Video tracks are composited by sequence-level `qtblend`. No track-level volume/panner is written. This removes the Wave 02 suspects but is NOT confirmed
  against the GUI (see GUI).
- Every move is a clip `qtblend` filter with rect+opacity keyframes sampled from the edit list's easing curves (67 qtblend filters; linear between 2-frame samples).
- 9:16 is its own composition from `variants.v9x16` (own cards layout, map, titles, plate, follow keyframes); nothing is cropped from the 16:9 project.

## Per-section notes
- Intros: portrait pop (0.85 -> 1.08 -> 1.0, opacity), name slide-up, role fade, all native.
- Map: basemap push; route legs, markers and place labels carry the same push so they stay on the basemap. Route = 2 red colour clips whose width/rotation is keyframed (draws with inOutSine,
  Sintra leg ends when its length is reached). Markers = title ellipse items. Counter = plate title + 13 stepped number titles (0..34 in 0.25 s steps).
- Action: cover; 9:16 uses the supplied pan_x keyframes. Own check against the ground-truth tracks: subject fully inside crop 1.00 for all 5 shots (75/90/75/69/75 frames; 11/13/11/10/11 keyframes).
- Collage: 8 cards = cream colour clip with drop shadow + photo/clip on its own track, same rotation. Tram source is 5 s but the edit uses 7 s, so it loops (`eof=loop`).
- Joins (frames checked at join-3/0/+3): x_scarf crossfade 0.4 s + swoosh overlay moving on its own track; x_whip both shots slide left in 0.2 s with qtblend motion blur (shutter 180, 6 samples, only in that window);
  x_mask: incoming shot's track has a second playlist holding `matte_sun.png` (colorkey, scaled 0.05 -> 3.2 with keyframes) and a track-level qtblend `compositing=6` (DestinationIn) - the provided matte plate is used;
  x_sun crossfade 0.6 s. Title-behind-subject is not in the benchmark shot list, so it was not built. Speed change is not asked for.
- Closing: plate push-out keyframes as listed; end card, cast line, credits native titles.

## Editability statement (both deliveries; ids identical)
```
Backend/version: Kdenlive 26.08.3 / MLT 7.43.0 (melt bundled)     Delivery: h16x9 | v9x16
A. NATIVE editable (live in the project; each is a title/clip/effect in the timeline)
   titles: 19 of 19 (13 extra counter-step titles + 1 plate for t_map_dist)     shapes: 5 (3 ellipse-item markers, 2 route legs as colour clips)
   transitions: 4 of 4 (qtblend crossfade, qtblend slide + motion blur, matte plate + qtblend DestinationIn, qtblend crossfade)
   clips/titles with qtblend keyframes: 67 filters (portraits, map, shots, plate, cards, scarf, titles, shapes)     masks: native in file (matte track playlist)     audio clips: 24 (1 music, 23 SFX)
B. EXTERNALLY RENDERED overlays: none. reference-overlays/ not used.
   Source art baked in the PNGs (not overlays, not editable in the project): basemap_16x9/9x16 (incl. burned-in attribution), paper_ground, sunset plates, portraits, scarf_swoosh, matte plates.
C. Not reproduced / substituted
   route dash pattern (solid line; dashes need a non-native avfilter) | plate corner radius 22 px (square plates; rect items have no radius) |
   polaroid shadow is a hard-offset blur drop shadow, not the style's contact shadow | silence cue c21 (38.5-39.0) is part of the music, no SFX clip |
   tram card loops | no x_whip/x_mask `fallback` was used (all four joins native).
D. Counts: native elements 19 titles + 5 shapes + 4 transitions + 8 cards + 24 audio + keyframed media = all; overlay 0; native share 100% of the elements reproduced (gaps in C are counted as gaps, not overlays).
   Project opens clean in the editor: UNTESTED (screen locked)
E. Fonts requested = used: Chalkboard SE Bold, Avenir Next Bold, Charter Italic (installed; title widths measured once with CoreText via `swift` at build time for plate sizing).
   Engine: melt only. Non-editor steps: ffprobe, swift text measure, ffmpeg QA.
```
Caveat: the matte track, the second playlist and `compositing=6` render in melt; whether Kdenlive's loader keeps a non-standard track transition is unknown until the GUI test.

## Round trip
Changed the text of `t_end_title`, rebuilt: after normalising random uuids, exactly 1 line of the 169-line project differs (that title's producer); rebuild without a change is identical.

## Self-QA (contact sheets at 1 fps looked at by the builder)
Title readability fine at 16:9 and 9:16; map labels, route, counter and 4 joins render as intended; 9:16 subject stays in frame (computed 1.00); collage has no overlap.
Not run: frame-level cut report vs expected, `verify_export.py`, `audio_qa.py`, `av_timeline.py`, marker pixel check vs facts.json (markers follow the basemap push, so offsets from edit-list positions are up to ~36 px by design), story_review.

## Remaining flaws (honest)
- Cast line plate touches the end-title plate; credits (28 px italic) are hard to read over the sand; "ILLUSTRATIVE ROUTE" overlaps the burned-in attribution at the bottom (positions from the edit list).
- Square plates, solid route, simple shadows. Whip uses direction left only. Disc edge softness comes from colorkey blend, not the 24 px softness value.
- The 9:16 name text sits over the lower edge of the portrait (positions from the edit list).
- Deliverable bitrate is low (CRF 18 on flat art). 29 video tracks is heavy for hand editing though each is single-purpose.

## GUI editability: untested (screen locked)
`ioreg` reported IOConsoleLocked=Yes; nothing was opened, nothing unlocked. The crash question stays open; the structure above is the mitigation.

## Effort
About 70 tool calls, 0 human interventions. Fixes found by looking: dropped frames without `real_time=-1`, image producer length (entries clamped, timeline shifted),
`avfilter.pad` ignored (cards need a frame clip), `matte` transition gave pink frames (replaced by colorkey + DestinationIn), `profile=high` breaks the aac encoder, colour tags need `colorspace=709`.

## Recovered adapter preparation: persisted XML readback

`kdenlive_readback.py PROJECT.kdenlive` reads the persisted MLT sequence, track order, playlist gaps, inclusive
source ranges, filters and transitions. It reports frame fields as stored and rejects unsupported time strings and
dangling or duplicate object IDs. Both original and v2 projects in both orientations reported 1,350 frames at 30/1.
The original editions each contained 31 tracks and 94 playlist entries. The v2 landscape and portrait contained
48 and 47 tracks with 157 and 156 entries, respectively. These are counts of native XML objects, which include
helper layers. This check parses generated files and does not stand in for Kdenlive GUI reopening.

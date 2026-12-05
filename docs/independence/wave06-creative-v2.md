# Wave 06 - Creative Lab pass on Benchmark 001 (v2 plan, both backends)

Goal: close the creative gap of the wave-05 review in the shared edit plan (`tools/independence/fixtures/benchmark001_edit_v2.json`, v1 untouched),
then let each generator map the new neutral fields natively. New fields: spec section 11 "v2 fields". No creative rating here; a fresh reviewer scores it.
Code: `tools/independence/edit_v2.py` (shared semantics), `fablecut_project.py`, `kdenlive_bench001.py`.
Renders (the scratch volume, one at a time, full quality): `.../SPLICE87 Independence/benchmark-001/w06-v2/{fablecut,kdenlive}/benchmark001_{h16x9,v9x16}.mp4`,
projects/reports beside them, QA images in `w06-v2/qa/`. FableCut 1.23.1 (own data dir, server stopped after each export, nothing listening on 7788/9333); Kdenlive 26.08.3 melt (GUI not opened).

## Changes per priority
1. Titles as paper objects. Every title has a `motion` (keys of dx, dy, rot, scale, opacity, lift) sampled per frame by both backends: plate and text move together, the shadow is its
   own layer whose offset/alpha follow `lift`. One preset per section: intro names `slide_settle` (from the left, overshoot, exit slides off), roles `tilt_up`, map `drop_settle`
   (drops, bounces once, sits; exit lifts away), action `slide_tilt` (mirrored: caption 1 in from the left, caption 2 from the right; different corner and tilt), cards `toss_land`,
   closing `stand_up` (scale/tilt overshoot). Names and roles now sit on plates. Titles rest with a small `rest_rot`.
2. Collage 23-31 s on the grid (`beat` anchors, 120 BPM): 2 cards land at 23.0/23.1, a third at 23.5, then 24.0/24.5/26.0/26.1/27.0/28.0. Cards are 0.3-0.66 of frame height and overlap
   (geometry check: no card centre is covered by a later card, H and V). A `collage` camera glides left cluster, right cluster, then pulls back; 9:16 has its own layout and a vertical camera.
   Stacking is one lane per card in both backends (3 FableCut tracks, 2 Kdenlive tracks each).
3. The 2 s real-photo hold is a polaroid hero card on the paper page: lands at 31.0 (beat 62, paper-land SFX), slides off left as the scarf sweeps right at the 33 s join.
4. Silence: `silence` region 38.5-39.0 (beat 77) plus `music.automation` (sections ride 0 to -4.5 dB, build 34.5-38.5, hard return at the impact).
5. Attribution: native `t_map_attrib` plate (paper-tape strip, screen-pinned, 8-15 s) in both aspects; the burned-in line is covered. "ILLUSTRATIVE ROUTE" is its own tag on the map, away from it.
6. Texture: generated riso overlay (45-degree halftone + grain, ink at 10 % alpha) over every frame (`riso_overlay_16x9|9x16`, built into the media dir).
7. Closing: 4 cast standee cards land on beats 39.5-41.0, a kite memory card, a second scarf sweep at 39.5, plate-anchored cut-outs (two dunes that hide the headland's rectangular edge,
   a cliff cap, mist banks over the stray horizon line), titles hold to 45.0 (no exit, no empty hold).
Backend defects: label vs attribution (above); counter = `round(34 * route progress)`, the same progress function draws the line (`draw.ease` linear; Kdenlive had inOutSine) and Kdenlive now has
one step per value; label plates sit beside their marker (`anchor`, gap 24 px, flip at the margin; 9:16 uses below/above); every plated title is capped at 84 % of frame width in both
generators (Kdenlive had no cap); the sun mask uses an alpha matte plate (no colour key) with a hard edge, `softness_px` 3.

## QA evidence (self-run; files in `w06-v2/qa/`)
| | FableCut H / V | Kdenlive H / V |
|---|---|---|
| ffprobe | h264 High yuv420p bt709, 1920x1080 / 1080x1920, 30 fps, 45.000 s, aac | same codec/size/fps, 45.013 s (inside the 0.1 s tolerance) |
| ebur128 | -16.8 LUFS, LRA 6.0, peak -2.8 dBFS | -16.7 LUFS, LRA 6.0, peak -2.8 dBFS |
| silencedetect -50 dB, 38.0-39.5 | 38.493-38.997 digital silence (RMS -14 dB before, -7.8 dB at 39.0) | 38.540-39.000, about -80 dB (RMS -17 before, -7.6 dB at 39.0) |
| black frames | 0 | 0 |
| master gain | +4.8 dB static | +4.9 dB static |
Dynamic range: closing bed about -25 dB RMS against the -8 dB impact; LRA grew from 4.6 to 6.0 LU. Contact sheets (1 fps) and 6 fps strips (intro, map head, captions, collage start, hero, end card)
were looked at for all four films; the sun-mask joins were checked at 15 fps in both (clean disc edge, no crescent). Beat corrections applied by the resolver: none needed.

## Remaining flaws
- Not verified: SFX onsets (`av_timeline.py`), GUI open of the Kdenlive project (untested, 45 video tracks), the 4 px marker check against `facts.json`, `story_review.py`.
- Kdenlive card shadows are static drop-shadow filters (no lift); title shadows do lift. The route is still solid in Kdenlive, dashed in FableCut.
- Tram card plays at 0.63 speed (FableCut) or loops (Kdenlive). Collage camera crops card edges at 1.2x. Closing dunes are plain ellipses, the standees reuse the portraits.
- Files are large (FableCut 110 MB, Kdenlive 45-50 MB) because the halftone overlay costs bitrate; Kdenlive renders take 3-3.5 min.
- Audio was measured, not listened to; no ducking. Hard return to the impact has a 1-2 frame edge.

## Candidate recipes (proposals only; `recipes.json` and `scripts/` untouched)
- paper-object title lifecycle: neutral key list (dx, dy, rot, scale, opacity, lift) with one preset per section and mirrored variants, plate + lifting shadow as one unit.
- beat-paced collage: cards land on grid indices in clusters, board camera between clusters, no card centre covered, hero card to close.
- pre-impact silence: `silence` region plus section automation so the loudest event follows a true dip; verify with silencedetect and a per-100 ms RMS table.

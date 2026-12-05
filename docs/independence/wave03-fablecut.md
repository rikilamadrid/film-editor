# Wave 03 - FableCut builds Creative Benchmark 001 (16:9 and 9:16)

Date 2026-12-05. FableCut 1.23.1, Node v26.5.0, Chrome 158 headless, macOS arm64. Server and CDP bound to 127.0.0.1 only, both stopped at the end.
Outputs: `/Volumes/WORKPRINT87/04 - Production Scratch/SPLICE87 Independence/benchmark-001/w03-fablecut/` (`benchmark001_h16x9.mp4`, `benchmark001_v9x16.mp4`, `project/`, `qa/`, `evidence/`, `renders/`).
Tools (this commit): `tools/independence/fablecut_project.py` (edit list to project, `--variant h16x9|v9x16`), `fablecut_driver.py` (REST, CDP, font metrics, semantic compare), `fablecut_qa.py`.
This is a build report, not a creative verdict; an independent reviewer judges the film.

## Method: direct project construction
`fablecut_project.py benchmark001_edit.json --variant X` writes one `project.json` per aspect (138 clips, 36 media, 9 tracks, revision 1) in one file write. 9:16 is built from
`variants.v9x16` as its own project (own type sizes, map framing, collage grid, closing plate), never a crop. No per-clip API call exists anywhere in the run.
Plate widths come from one Chrome `measureText` pass over the real fonts (`project/text_metrics.json`). Media = the unmodified sources copied into the lab data dir (sources untouched).
Reference overlays were not used; every graphic below that is not baked is a native clip.

## What is native (editable in the FableCut UI) vs externally rendered
Native (live clips; selectable and editable in the editor):
- Titles 19 of 19 (H and V, same ids) as `text` clips, system fonts Chalkboard SE / Avenir Next / Charter italic. Entrance/hold/exit: `slide_up/down` = y + opacity keyframes, `pop` = FableCut `pop` transition (cards: scale keyframes 0.85, 1.08, 1), `fade` transitions for exits.
- Paper plates for 9 titles: shape layers (cream rect, ink border, radius) + a separate blurred shadow layer, with the text parented to the plate, so they move together. 8 collage polaroid frames: shape layer + shadow, photo/clip parented to the frame (rotation and pop come from the parent).
- Map: one null `n_map` parents basemap, route+pins layer and the 3 label plates, so the 1.0 to 1.08 push keeps pins on the geography. Route = one `path` shape (3 vertices, dashed, `trimEnd` 0 to 100 over 9.6-12.6 s); 3 pins = ellipse items with pop keys at 9.0 / 11.733 / 12.6.
- Counter "0 to 34 km": 35 stepped text clips (frame aligned, linear 9.6-12.6). Native and editable per clip, but not one editable number.
- Reframing (V): 5 `follow_subject` shots as keyframed x (11, 13, 11, 10, 11 keys) from the provided ground-truth tracks (precomputed in the edit list); tracks are not read by FableCut.
- Transitions 4 of 4 native, no fallback used: `x_scarf` fade on the overlap + swoosh clip; `x_whip` native `whip` (offset + blur, not the paper-slide fallback); `x_mask` luma track matte (matte_sun on V2, scale keys 0.05 to 3.2, `blur` 24 px as softness; matte holds white until the clip ends); `x_sun` fade on the overlap + plate push-out keyframes.
- Audio 24 clips: music (gain -4 dB, 0.3 s fade-out, no ducking since the spec's `duck` is empty) + 23 SFX on A2 at `anchor_t - offset`; master fader +4.1 dB, one static gain, no limiter. 24 ruler markers from the edit list (+1 `ui-edit` marker added by the UI save test).
- Not used: native masks (none required), title-behind-subject, SVG clips, ducking, FableCut's own Reframe (the spec supplies ground truth).

Externally rendered / baked pixels (editable only by regenerating the source; none is a reference overlay):
| file | covers | edit-list id | editable in project |
|---|---|---|---|
| `map/basemap_16x9.png`, `basemap_9x16.png` | map art and burned-in attribution | `m_route` attribution | no |
| `plates/scarf_swoosh.png` | the scarf swoosh graphic on the join | `c_scarf_match` | placement and timing yes, art no |
| `plates/matte_sun.png` | the sun-disc matte art | `x_mask` matte | scale/blur/timing yes, art no |
Plain source art (portraits, photos, footage, paper ground, sunset plates) is media, not overlay. Count: native graphic elements 35 (19 titles, 4 shapes, 4 transitions, 8 card frames) vs baked 3
= 92% native; plus 24 audio clips and 5 reframes native. `reference-overlays/`: 0 used.

## Editability statement (both deliveries)
Backend FableCut 1.23.1; edit list sha256 `a93388caa5d45...`; masters h16x9 `37f91ddd...`, v9x16 `20a91944...` (full hashes `qa/sha256.txt`).
A. titles 19/19; shapes 4 (+17 plate/shadow/frame layers); transitions 4/4 native; clips with keyframes H 16 (8 media + 8 cards), V 21 (13 media + 8 cards); masks: none, 1 native track matte; audio 24.
   Test: `--set-text t_act_2="Chase the sun"` and rebuild: exactly one clip changed, one prop (`text`), no other field (`qa/roundtrip_text_test.json`). The plate does NOT resize itself; plates are fixed shapes.
B. as the table above. C. gaps: tram card (edit list holds it 7 s, source is 5 s): `props.speed 0.714`; counter is 35 clips; plates do not auto-fit; silence cue c21 has no asset (the drop-out is in the music file).
D. native 35 / baked 3; the project opens clean in the editor: yes, no dialogs. E. fonts requested = used (Chalkboard SE bold, Avenir Next bold, Charter italic; no Google Fonts request, the system faces are detected); render = FableCut Fast export (browser compositor, server ffmpeg); no external step.

## Deviations I made (listed, not silent)
- V: `t_map_head` 92 to 80 px and `t_end_title` 150 to 139 px, because the plate would span 1076 of 1080 px (88% safe width rule). H: `t_map_illus` moved x +0.2 so it no longer sits on the burned-in attribution line. `t_credits` got a cream pill (ink text was unreadable on the sea). Map label plates nudged 14 px off their pins; plate padding is 0.75 of the spec value vertically.

## Round trip (as Wave 02)
Generated, read back (`GET /api/project`), loaded in headless Chrome, saved through the editor's own `scheduleSave()` (marker added), read back, server restarted, read back again.
| | generated vs read back | generated vs UI-saved | saved vs reopened | editor reload |
|---|---|---|---|---|
| H | 0 diffs, 138/138 clips | 0 diffs (revision 1 to 3) | byte-identical | 138 clips, fonts ok |
| V | 0 diffs | 0 diffs (revision 1 to 7) | byte-identical | 138 clips, fonts ok |
The editor only reordered tracks and added defaults. Evidence: `project/*.json`, `evidence/*ui*.json|png`.

## Renders and measurements
Dev renders (profile `draft`, or CRF 34): 5. Two untimed full renders (my `pkill` killed the `time` wrapper, the first attempt), then ONE timed full-quality render per aspect (`/usr/bin/time -l`, server lifetime including headless Chrome):
| | server wall | export job | peak RSS (max resident) | peak footprint | file |
|---|---|---|---|---|---|
| H 16:9 | 17.22 s | 14.0 s | 597 MB | 139 MB | 25.8 MB |
| V 9:16 | 19.08 s | 16.1 s | 605 MB | 147 MB | 25.8 MB |
Delivery: preset `youtube` / `youtube-shorts` in `project.delivery` (H.264 High, CRF 18, yuv420p, bt709 tv, 30 fps CFR, AAC 48 kHz stereo nominal 320 k, measured about 303 k). Video is only 4.3 Mb/s (flat art), so the CRF 18 clause of the spec applies, not the 12/10 Mb/s one.
Harness C will redo timing; I did not tune for it.

## Self-QA (files in `qa/`)
- `verify_export.py` both PASS, 0 warn: 1920x1080 / 1080x1920, 45.000 s, 1350 frames, bt709 tv, SAR 1:1, decode clean, no black frames, -16.5 LUFS (target -16.5, accepted -17.5 to -16.0), true peak -2.8 dBTP (limit -2), LRA 4.6 LU. Audio stream 45.000 s.
- Master gain: music alone is -16.6 LUFS at -4 dB clip gain; the draft AAC profile overshot to -1.2 dBTP, the 320 k profile gives -2.8; +4.1 dB static fixed it. First guess +4.2 was rejected after measuring.
- Cuts: all 6 hard cuts (8, 15, 17.5, 20.5, 23, 31 s) land on the expected frame (delta 0) in both aspects (`*.cuts.json`). Join diff profiles recorded for 33/35/37/39 s; contact frames at join -0.1/0/+0.1 s looked at (scarf swoosh, whip blur, expanding sun disc, sun cross-dissolve all present).
- V reframing: 5 shots, 70-90 frames each, subject bbox from the tracks vs the project keyframes: 100% of frames fully inside (`v9x16.subject.json`); rendered check, red scarf visible in 76 of 77 sampled frames (the miss is inside the sun-disc reveal).
- Map: project pins vs `facts.json` places_px 0.0-0.1 px; rendered pin centroids at 10.0/12.0/14.5 s vs expected (with the push scale) 0.5-2.8 px. Note the push moves pins on screen by up to 7%, so absolute px against `facts.json` differ unless the push is accounted for; the spec's 4 px check is met relative to the basemap. Attribution visible 8-15 s, unobstructed after the label move.
- Collage: geometry check passes (no card covers an earlier card's centre) both aspects. Contact sheets (1 frame per second) viewed for both aspects: titles readable, collage grid complete from 30 s, map labels legible.
- SFX sync: by construction (clip start = anchor - offset), not onset-measured; `av_timeline.py`, `audio_qa.py`, `story_review.py` and the human review were not run by me.

## Counts
HTTP: about 85 REST calls (project import/open, reads, 9 export requests plus polling); CDP: 6 headless sessions (39 protocol messages); MCP: 0; per-clip calls: 0. Manual interventions: none in the FableCut UI; own fixes: `pkill` pattern killed `/usr/bin/time`, a master gain revision, the safe-area and attribution fixes above.

## Remaining flaws (honest)
- V intro names sit on the lower edge of the portrait (the spec geometry puts the 170 px name 30 px into the picture); legible but touching.
- Plates and the counter are not text-aware: editing a title's words needs a manual plate resize; the counter is 35 clips.
- The whip is a FableCut whip (offset plus blur), a harder look than the "paper slide" the style intended; the fixed 0.2 s overlap is short.
- Collage cards in H overlap neighbours by a few pixels at the edges (edit-list geometry); the tram card plays at 0.71 speed.
- `pop` uses FableCut's backOut, not exactly the 8% overshoot; no frame-level check of the 4 intro graphic-in frames beyond the contact sheet.
- Render is not bit-reproducible (Wave 02 finding); I did not run the second-run reproducibility check.

## Recovered adapter preparation: isolated API revision

`fablecut_driver.py roundtrip GENERATED.json --app LOCAL_APP --out NEW_DIR --title CLIP_ID 'Revision text'`
imports into a new loopback-only data directory, writes the title with the native identity and next revision, and
restarts the owned server before verifying the resulting project. Verified on the existing landscape and portrait
synthetic projects. Each reopened with 138 clips and the changed text at revision 2. All four transient loopback
listeners stopped. This exercises the real FableCut API and persisted project, with media playback and the browser UI
outside this check.

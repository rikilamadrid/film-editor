# After Effects photo and footage compositing

Status: **experimental**. `scripts/adobe_ae_composite.py` (generator 5) adds five recipes to `scripts/adobe_ae.py`. Offline
tests prove validation, media binding, deterministic generation, tamper refusal and evidence checks on synthetic
fixtures. No recipe here has run in After Effects yet, so do not promise one to a film until the root operator has
run the native runbook in [the validation record](../docs/adobe-validation.md) and its registry entry says `verified`.

These close the gap a production found: subject cutouts over footage, a word between a photograph and its cutout,
registered photo/cutout parallax, rounded or feathered reveals, contact strips and footage inside a print. Before
reaching for one, check [the routing table](adobe-routing.md): when Premiere box items, Crop keyframes or the
Swift print tools give the same picture, stay there.

## Recipes

| Recipe | Native ingredients | Narrative job |
|---|---|---|
| `photo_collage` | one footage layer per photograph, position/scale/rotation/opacity keys per layer, first key on its beat, optional paper solid | Prints arriving in rhythm; `layout: strip` is a contact strip |
| `registered_pair` | photo + alpha cutout with identical anchor (the pivot) and position, diverging scale keys; optional text layer between them | Cutout lift, 2.5D parallax (2-5 % scale differential), the word the subject stands in front of |
| `mask_reveal` | one keyed mask (rect, rounded with bezier corners, or ellipse) on a cover-fitted photo or video, feather | Reveal down/up/left/right or iris with a soft or rounded edge |
| `track_matte` | media layer with `setTrackMatte` (alpha or luma) from a hidden editable text or shape layer with a slow push | Footage inside the letters of a title |
| `footage_window` | photo and video sharing position keys and proportional scale keys, a fixed window mask on the video | A video playing in a print's window, growing until it is the frame |

Directions describe where the revealing edge travels: `down` opens from the top edge downward (Premiere's "crop
bottom from 100 to 0"), `iris` grows from `origin`. `registered_pair` pins the pivot: its anchor is the pivot
pixel and its position is where a centred cover-fit puts that pixel, so scaling up keeps the frame covered and the
face still. The photograph and cutout must start at the same scale and the cutout must grow at least as much.
`footage_window` keeps the footage locked to the window throughout because both layers push about the same point
by the same factor; the window must lie inside the cover-fitted frame and the video must be at least
`footage_in + duration` long (the script refuses otherwise).

## Request

```sh
python3 scripts/adobe_ae.py build registered_pair --project ROOT --out ROOT/graphics/pair_v01 --content pair.json [--style style.json]
python3 scripts/adobe_ae.py run --package ROOT/graphics/pair_v01        # root operator, AE lease
python3 scripts/adobe_render.py --package ROOT/graphics/pair_v01        # root operator, AE lease, aerender
python3 scripts/adobe_qa.py --package ROOT/graphics/pair_v01            # decoded-frame measurement
python3 scripts/adobe_handoff.py --package ROOT/graphics/pair_v01 --sequence-fps 25 --sequence-size 1920x1080
```

Common content: `width`, `height` (default 1920x1080), `duration` (1-30 s, default 6), `fps` (23.976, 24, 25,
29.97, 30, 50, 59.94, 60: match the Premiere sequence exactly), `version`, `alpha_template`. Style: `font`
(PostScript name), `ink`, `paper`, `accent` (`#RRGGBB`). Media fields are **production-relative POSIX paths**
(no absolute path, no `..`, no symlink that resolves outside the root); images are PNG/JPEG up to 32 MiB and
8192 px; video is `.mov`/`.mp4`/`.m4v` up to 4 GiB.

- `photo_collage`: `photos` (1-12 of `{path, x, y, width, rotation, enter}`; x/y are the photo centre as frame
  fractions, width a fraction of frame width; `enter` is rise, drop, slide_left, slide_right, settle or fade),
  `beat` (s), `entry` (s, at most four beats), `start`, `paper` (bool; colour is `style.paper`), `layout`
  (`free` or `strip`, which places them itself). The last photograph must settle 0.25 s before the end.
- `registered_pair`: `photo`, `cutout` (PNG with alpha, same pixel size: `scripts/adobe_ps_subject.py` or the
  Vision cutout produces one), `pivot` [x, y] image fractions, `photo_scale` and `cutout_scale` [start, end] percent
  of cover-fit, `move` [t0, t1], `type_between` `{text, x, y, size (of frame height), colour, in [t0, t1]}`.
- `mask_reveal`: `media`, `direction`, `shape` (`ellipse` only as an iris), `roundness` (rounded only, fraction of
  the short side), `feather` (px), `reveal` [t0, t1], `origin`, `media_in` (video only).
- `track_matte`: `media`, `matte` (`text` with `text` up to 24 characters and `size`, or `shape` with `rect` and
  `roundness`), `matte_type` (`alpha` or `luma`), `matte_scale` [start, end], `media_in`.
- `footage_window`: `photo`, `footage`, `window` [x0, y0, x1, y1] photo fractions, `push` [t0, t1], `footage_in`,
  `photo_fade`, `feather`.

## Package, binding and refusals

Build resolves every media path under the root, checks headers and sizes, **copies images** into `media/` and
records their SHA-256, and **hashes the video in place** (no copy: storage). `package.json` records
`root_relative` and the media list; `build.jsx` embeds only JSON data. Run, verify and render regenerate the
script from `request.json` and re-hash every media file first: an edited script, a changed copy, a changed video,
a moved package or a manifest naming different media is refused before the application is touched. A refused
build leaves no half package. The C2 sidecar lists project-relative sources, copies and outputs.

Native creation requires an empty unsaved AE project and writes `composition.aep`, `poster.png` and
`ae-evidence.json`. Evidence carries the layer order, project item count, each imported file's size, alpha
interpretation (PNG alpha set to straight) and duration, and recipe facts: keys and first-key time per collage
photograph; equal anchors and positions, no position keys, scales and stacking order for a pair; mask keys,
vertex count and feather for a reveal; matte type, `isTrackMatte` and the hidden matte for a matte; the shared push
factor, locked positions and footage length for a window. `verify_native` checks all of it; a recovery
observation (`inspect`) is refused for these recipes. The poster is taken just after the move settles.

## Render, QA and Premiere

Render with the existing verified path: `adobe_render.py` (`Lossless with Alpha`, QuickTime Animation with
alpha, ffprobe and full decode). `adobe_qa.py` measures the claim on decoded frames: a reveal grows from the right
side or origin to at least 97 % coverage; nothing shows before the first beat and each photograph changes the
picture when it lands; a pair's pivot patch changes less than half as much as the picture away from it (needs a
textured photograph); a matte covers 1-80 % of the frame; the end of a window push matches the decoded source
footage frame (mean difference under 20 levels). Measurements are not taste: a person approves the result.

Premiere 26 cannot Dynamic Link with After Effects 27. The interchange is the rendered movie: `adobe_handoff.py`
checks the decoded render against the sequence (Animation/PNG/ProRes 4444 with an alpha pixel format, exact frame
rate, exact frame size, untagged or Rec. 709 colour) and writes `premiere-handoff.json` with the placement steps:
import through the connector, place on V2 or higher above the picture, 100 % scale, straight alpha, then
`export_frame` at the busiest overlay frame and `verify_export.py` on the export. A ProRes 4444 delivery is an AE
output-module choice; the recipes queue the verified Animation template.

# Motion design

Use this when a film needs titles, chapter cards, lower thirds, maps, split screens, animated photographs, borders or textures. Read `references/premiere.md` first for what the connector can do. Background, sources and the renderer comparison: `~/.film-editor/research/motion-design.md`.

Graphics serve the film. One idea per graphic. If removing it loses nothing, remove it. "None" is a valid motion-graphics vocabulary for a treatment.

## Choose the simplest tool that works

1. **Native Premiere element**, editable in the timeline: fades, position and scale keyframes on clips, split screens by cropping and positioning, photo moves, `.mogrt` templates if the director has one. Verified in `references/premiere.md`: static position and scale through `set_clip_transform`, and volume keyframes. Unverified there: transform and opacity keyframes through `time`, and cropping (no crop tool is listed). Test either on a sandbox clone before relying on it.
2. **Static PNG plus Premiere keyframes:** the connector's `add_text` title, or a still rendered here, moved and faded in Premiere. Keep its full spec in `editing/titles.md`.
3. **The native renderer** (`scripts/motion_render.swift`) when the animation is inside the graphic: masked text reveals, per-letter stagger, tracking animation, line draws, animated plates, photo windows.
4. **Remotion**, not installed. Ask the director before installing it, and only if a wanted graphic needs dense kinetic type, 3D or perspective, tile maps or an existing SVG or Lottie asset, or a native spec has failed twice. Motion Canvas is rejected: no command-line render and no alpha movie export.

## The native renderer

Nothing to install; it uses macOS frameworks through the Swift already on this Mac.

```
swift scripts/motion_render.swift SPEC.json --still 48 --png OUT/stills        # check one frame first
swift scripts/motion_render.swift SPEC.json --mov OUT/name_1920x1080.mov       # ProRes 4444 with alpha; refuses an existing file
swift scripts/motion_render.swift SPEC.json --size 1080x1920 --mov OUT/name_1080x1920.mov
swift scripts/motion_render.swift SPEC.json --png OUT/png                      # PNG sequence fallback
```

The JSON spec is the editable source of the graphic. Keep it in `<project root>/graphics/<name>/` next to its renders, and record it in `editing/titles.md`. To change a graphic, edit the spec and render to a **new file name** for each revision (`name_v02_1920x1080.mov`), then import it fresh and replace the clip in Premiere. A render overwritten in place is not picked up: in the 2026-11-26 sandbox the stale render reached `export_sequence` itself, not just frame exports, so check a revised graphic in the exported file (`tests/title_exit_check.py` for a title exit). Relinking to the same name is untested. Never paint over a render.

`--mov` refuses a path where a file already exists; `--replace` overrides that for an earlier render of the same graphic that has not been imported (the new movie is swapped in only when complete). The renderer refuses any output (`--mov`, `--png`, `--still`) inside a folder whose name contains "footage", also through a symlink.

Spec in brief (full list in the script header):

- `size`, `fps`, `frames`, `background` (`null` for transparent), `layers`.
- Positions are fractions of the frame from the top left. Sizes and offsets are pixels at a 1080-pixel short side and scale with the output.
- Layers: `text` (font, size, tracking, color, position, align, `stagger` in frames per letter, `mask` to reveal by sliding from behind its own box), `line` (from, to, width), `rect` (plates and bars), `image` (a photo inside a fixed window).
- `animate`: keyframes for `opacity`, `fade`, `x`, `y`, `scale`, `reveal`, `draw`, `tracking`, each `{"f": frame, "v": value, "ease": name}`. Eases: `linear`, `inCubic`, `outCubic`, `inOutCubic`, `outQuart`, `outExpo`, `outBack`, or `bezier(x1,y1,x2,y2)`.
- **Exits: use `fade`.** On staggered text `opacity`, `x` and `y` are delayed per letter, so an exit written with them finishes late (stagger × letter count frames after its last key) and can run past the end of the graphic. `fade` applies to the whole layer and is never staggered. The first sandbox card had exactly this fault: label and rule faded, the title did not.
- A worked example: `~/Movies/_prmcp-sandbox/graphics/chapter-card/chapter-card.json`.

Checked on 2026-11-26 in the sandbox: a 96-frame 1920×1080 card renders to PNG and ProRes together in 4.9 s on the first run, which includes compiling the script; quote timings only after the first compile, and per resolution. The movie is ProRes 4444, `yuva444p12le`, tagged BT.709, exactly 30 fps and 96 frames, and matches the PNG sequence frame for frame (alpha and colour, 67 dB or better). Alpha is straight. Missing fonts fall back silently in CoreText; the script prints a warning, so read its output.

Checked in Premiere 26.3 on 2026-11-26 (sandbox sequence, card on V2 over picture): the movie imports as "Straight Alpha", composites with clean edges, is frame-accurate (Premiere's frame at 1.5 s matches renderer frame 30 because the card starts at 0.5 s on the timeline: sequence time minus clip start, times 30) and keeps its colours within one code value (`#C9A46A` read back as `#C8A36A`). Do not make ProRes alpha with FFmpeg for Premiere without testing: an Adobe bug report (acknowledged, reported on Premiere 26.5.2 and 27.1 beta on macOS 27; not tested here on 26.3) says such files import opaque on Apple Silicon.

Not checked yet:

- A full patch card (white, black, mid grey, saturated colours, a soft 50% shape) through import and H.264 export. Only two colours over black were compared.
- PNG sequence import through the connector (`importAsNumberedStills`). If used, set the clip's frame rate to 30 with Interpret Footage.
- The portrait and square renders inside portrait and square sequences.

Limits: no blur, glow, 3D, path animation or tile maps. One line per text layer; stack lines as separate layers. Use one delivery format (ProRes or PNG) per film, because Premiere may treat stills and video differently in colour.

## Art direction: fix once per film

Write a short style sheet in `editing/titles.md` before making any graphic, then derive every graphic from it:

- At most two typefaces and three sizes. Choose the typeface first; it should belong to the world of the film.
- Off-white (about 235–245, not 255), near-black, and one accent colour taken from the footage.
- One reveal style, one family of easing curves, one direction logic. Match a graphic's direction to the movement in the shot under it.
- Margins and a grid for each format.
- Decide graphics against the music: entrances land on a beat, a phrase or a cut. An ease-out entrance starts on the beat; it does not end on it.

Build the title, one lower third and one marker first and show the director stills before animating the rest.

## Motion defaults at 30 fps

Starting points from general practice, to tune by eye with the director. They are not measured from any designer's work.

| Item | Default |
|---|---|
| Entrance | 15–20 frames, `outCubic` or `outQuart` |
| Exit | 10–12 frames, `inCubic`, or cut with the shot |
| Move from A to B, full-frame wipe | 20–30 frames, `inOutCubic` |
| Opacity-only change | 6–9 frames |
| Stagger | 2–3 frames between lines, 2 between words, 1 between letters; whole cascade 15 frames at most |
| Text slide | 24–60 px, from behind a mask |
| Photo push | 3–6% scale over the whole clip, linear |
| Hold after settling | at least 45 frames, or words ÷ 3 seconds plus 15 frames |
| Overshoot (`outBack`) | an optional playful accent; assess readability and tone |

These are restrained starting values, not aesthetic prohibitions. Anticipation, overshoot and elastic type can express humour or rhythm when motivated; preserve reading time and a coherent motion vocabulary.

## Layout and legibility

| Format | Keep text inside | Sizes |
|---|---|---|
| 16:9, 1920×1080 | 96 px from the sides, 80 px from top and bottom; nothing essential in the lowest 120 px or the bottom-right corner | title 96–160 px, lower-third name 44–56, minimum 28 |
| 9:16, 1080×1920 | x 90–990, y 270–1250; titles inside the central 1080×1350 | title 90–140 px on stacked lines, minimum 40 |
| 1:1, 1080×1080 | 72 px margins | as 16:9, checked at phone size |

The 9:16 figures are a cautious reading of third-party guides, because Instagram publishes no official safe zones. Check the Reel in the app preview.

Recompose for each format; never scale a 16:9 graphic into 9:16. `--size` renders the same spec at another shape, which is right for centred single lines only. The sandbox chapter card at 104 px nearly touches the edges at 1080 wide: for portrait, give it its own spec with stacked lines or a smaller size. Legibility comes from a soft scrim or a darker shot, not from shadows or outlines.

## Element recipes

| Element | Use when | Avoid when | Restrained default |
|---|---|---|---|
| Title, chapter card | the film has parts, or needs a name | it would interrupt a moment | small tracked label, thin rule drawing 26 frames, title rising from a mask with 1-frame letter stagger; over black or a held shot |
| Kinetic typography | words carry the idea and there is no voice | there is speech or busy picture | one phrase at a time, word stagger, cut with the music's phrases |
| Lower third | a person or place needs naming once | everyone is already known | two lines, left aligned on the grid, optional thin plate; 18 frames in, hold, 12 out |
| Location marker, map | geography is part of the story | it is decoration | a dot with one small `outBack` pop and a label; routes as a line draw over a still map the director provides |
| Split screen, multi-panel | two things happen at once, or a comparison | to fit more footage in | native Premiere crop and position; panels on the grid, equal gutters, `inOutCubic` 24 frames |
| Animated photographs, contact sheets | stills are part of the material | the still adds no change of viewpoint, time or meaning | `image` layer in a fixed window, 3–6% push, straight cuts between photos |
| Graphic match transition | two shots share a shape or direction | the match is forced | usually a straight cut on the matching frames; a graphic only if a shape must bridge them |
| Film borders, textures | the treatment is analogue or archival | as a default look | a purposeful border or lawful texture; evaluate scale, intensity and consistency within the chosen passage |
| Text reveal, mask | any title | — | `mask: true` with a `y` slide, or `reveal` for a wipe |
| Logo, brand graphic | a brand film with supplied assets | personal films | the supplied artwork as an `image` layer, fade and small scale settle |
| Product, software demo graphic | pointing at part of a screen | — | `rect` highlight and a `line` callout drawing on, then a label |

Rows that say "native Premiere" are built in Premiere, not rendered. Generated graphics go to a video track above the picture, on their own track so they are easy to replace.

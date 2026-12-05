# Opening study principles (from one director-approved animated opening)

Source: one approved animated opening study (about 45 s, 16:9, a group of four people, comic-page direction), studied
from its rendered frames, its build sources and audio measurements. Nobody listened; sound claims are measured.
Tags: [O] observed in the artifact or its sources; [I] inferred (why it likely worked, or a generalisation).

## A. Workflow
1. [O] Three original concepts as still style frames (title, one character, one vertical each), each with a written
   idea, type, palette, background system, motifs, transitions, sound, vertical plan and risks; one recommendation with
   a reason. The chosen one becomes a short animated study for approval before any full-length work.
2. [O] The brief demanded a new identity after a rejection for recycled looks: reuse the engineering, never the skin.
3. [I] Approve motion, not stills: the study proved timing, jokes and sync that frames cannot show.

## B. Transferable creative principles
1. [O] Each character gets a setup panel and a punchline panel; the caption states the intent, the next image
   contradicts it, a second caption lands the timing.
2. [O] The punchline is a change of medium: the setup is stylised (tinted print), the payoff is the real full-colour
   cut-out breaking out of its panel over the gutter.
3. [O] Name a character only after the joke; the title card arrives on the next bar.
4. [O] One identity kit per character, used everywhere: a colour, a motivated motif (drawn from something true in their
   photos: a shirt pattern, a pose), an action word, a name entrance, an index number.
5. [O] Same skeleton per character block (equal bars, same beat positions), varied surface: every name enters differently
   (stamp, slide-with-speed-lines, rise-through-mask, letter-by-letter), reveal edges change direction per block.
6. [O] Teach the grammar before using it: the cold open scores the future panel gutters as thin lines, then the panels
   cut in along them.
7. [O] Introduce the cast as coloured silhouettes before faces: mystery plus a colour key the viewer learns early.
8. [O] Bookend: the closing title reuses the roll-call geometry, now filled with photos; the colour key pays off as the
   cast list.
9. [O] A deadpan narrator speaks only in caption boxes; captions never explain the joke. A callback across blocks
   rewards attention. [I] Mark humorous captions as humour, not fact, for the director.
10. [O] Action words land on the action frame (the frame of impact, the frame of take-off), never on an arbitrary beat.
11. [O] Accent restraint: one impact is real footage, so it alone gets the loudest effect; names after the first are
    silent; wipes get no whoosh because the music's phrase lifts already carry them.
12. [O] Spend silence once: a 0.5 s music dip right before the best joke.
13. [O] Start the music where its phrase lifts land on the structure (first character, middle, title); place events on
    bar downbeats, not every beat.
14. [O] Two typefaces only (heavy condensed italic display, high-contrast italic serif for captions); display type has a
    stroke and an offset coloured ghost instead of drop shadows.
15. [O] Three easing curves only: overshoot for anything that lands, ease-out for reveals and registration, ease-in-out
    for wipes. Short durations (0.16-0.42 s) so the hold is long and readable.
16. [O] Empty panels are never empty: they hold the character's moving motif field.
17. [O] Honest resolution: stills at 2x or less, low-resolution video kept small and played on twos; cut-outs create
    motion without enlarging.
18. [O] Texture lives at a lower frame rate (grain re-rolled 12x a second) for a hand-made feel.
19. [I] Escalate inside a block with a rule of three (same caption stem, increasingly absurd object).

## C. Reusable technical capabilities
Model terms: titles (motion presets), panels/layouts, masks/cut-outs, SFX-word graphics, beat-anchored timing.

| Capability | Status in SPLICE 87 | Mapping to the backend-neutral production model |
|---|---|---|
| Deterministic procedural page, seekable, exports its timed events [O] | Present: `web_render.py` (render/stills/events/readcheck); events merge in `av_timeline.py` | element `op: graphic.web`, editability `rendered-overlay`, editable_source = page; events -> event timeline |
| Subject cut-outs with stored source offset [O] | Present: `subject_mask.py`, `subject_qa.py` | `mask/cutout` asset with `anchor_in_source` so it can register over its own panel |
| Breakout: cut-out leaves its printed panel with ghost and overshoot [O] | Missing as a recipe (nearest: `photo.cutout-depth`, `type.behind-subject` in `creative_recipes.py`) | `panel.breakout {panel_id, cutout_id, t, scale_to, offset, ghost_color}`; native: masked panel clip + cut-out clip keyframed above it |
| Slanted, jittered comic panels revealed by a moving straight edge; page re-cuts on the beat [O] | Missing (`layouts.py` has diptych/triptych/quad/bands, rectangular) | `layout.panels[] {polygon, reveal: {dir, t, dur}, content}`; native: polygon mask + animated linear wipe mask |
| Two-plate tinted print of stills and video frames with live registration [O] | Partial: style `risograph` in `creative_styles.py`; no per-clip plate op | `look.duotone-plates {ink, shadow_ink, reg_from_px, reg_dur}`; render per clip, or a native colour-map + offset duplicate |
| SFX-word graphic (stroked display word, ghost, overshoot pop) on an action frame [O] | Missing as a component in `motion_kit.py` | `title.sfx_word {text, anchor: event_id or source_frame, preset: pop}`; also emits a sound cue |
| Caption box that opens then types; tagline slab [O] | Partial: `motion_kit.py` title reveals (`type`), `motion_lifecycle.py` | `title.caption {preset: box-type, cps}`; fix: first glyph on the box's first frame |
| Name entrances (stamp, slide + speed lines, rise through mask, letters) [O] | Partial: `motion_lifecycle.py` vocabulary (rise, sweep, words, none); stamp missing | `title.motion_preset` per element, `motion_lifecycle.py variety` as the audit |
| Footage as frame-exact image sequences; a source frame pinned to a film time [O] | Missing as a helper (done by hand) | `clip {src_frame_anchor: N, at: event/beat}`; native: clip start = t - N/fps |
| Music start chosen so phrase lifts hit the structure; beat/bar grid [O] | Present: `music_analysis.py`, `click_track.py`, `music_measure.py` | `music.start_offset`, `beats[]`; elements anchor `{beat: k}` |
| Events -> anchored sound cues, one strategic dip [O] | Present: `sound_plan.py from-events/check/render`, `sfx_cues.py`, recipe `sound.silence` | `audio.cues[]` anchored to event ids; `silence` region + music automation |
| Join choice with a reason [O] | Present: `transition_select.py`, `transition_render.py` | `join {chosen, rejected[], override_reason}` |
| Picture/sound onset verification [I] | Present: `av_timeline.py verify` (not run on the study) | evidence keyed to element ids |
| Procedural motif fields (wobble lines, radial spikes, moving stripes, breathing halftone) [O] | Missing as components | `background.field {kind, colors, seed, speed}` rendered by the web backend |
| Masthead from per-person columns plus slab sweep [O] | Partial: `layouts.py quad/tiles`, `motion_kit.py title` | layout + title preset; vertical gets its own layout |

## D. Lessons and defects to encode
- [O] Caption boxes opened 0.1 s before their first letter, so an empty box showed for about 3 frames each time.
- [O] Measured: musical onsets fall about 0.15 s after the integer-second visual hits on several downbeats; verify
  sync by onset measurement and a click track before calling a study final.
- [O] Only a still exists for the vertical format; a vertical study needs its own layout.

## E. Backend dependence
- [O] The approved study used no Adobe application: a browser canvas page rendered frame by frame, ffmpeg for
  encoding and the mix, platform person segmentation for cut-outs, and system fonts (a portability and licence point).
- [O] Adobe-specific only downstream: placing the rendered study and the cuts in a native editor project.
- [I] FableCut/MLT can carry: the rendered overlay as an alpha clip; footage clips with source-frame anchors and on-twos
  speed; keyframed position/scale/rotation for breakouts and title presets (as in Benchmark 001 v2); text clips for
  captions and names; music offset, volume and dip automation; anchored SFX clips. Still need a rendered pass or new
  ops: jittered polygon masks with an animated wipe edge, per-pixel two-plate print, procedural fields, grain.

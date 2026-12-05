# Rendered transitions

`scripts/transition_select.py` decides which join serves a cut; `scripts/transition_render.py` renders the chosen
join, only when its source conditions hold, and writes the sound that belongs to it. This is **independent rendering
with ffmpeg**, not a native Premiere or After Effects transition: each `transition.json` records the native route for
an editor who wants an editable version.

## Use

1. Describe the join as for `transition_select` and add the media: `out.src`, `out.t_out` (seconds in the outgoing
   source where the plain cut would leave it), `in.src`, `in.t_in` (where it would enter the incoming source), and
   the join's timeline `t`. Name the join in `"transition"`, or let `choose()` pick.
2. `python3 scripts/transition_render.py render JOIN.json --out DIR [--fps 30] [--size WxH]`.
   Exit 2 with the missing conditions means the join does not earn the effect: cut instead, never force it.
3. Place `DIR/transition.mov` from `placement.timeline_in_s` to `timeline_out_s`; trim the outgoing shot to
   `out_ends_s` and start the incoming shot at `in_resumes_s` (freeze-intro inserts its frames instead).
4. Take the cues: `transition.cues.json` per join, or one plan for the film with
   `python3 scripts/transition_select.py plan editing/joins.json --cues editing/transition.cues.json`, then
   `sound_plan.py check` and `render` as usual.

The join's times must lie inside the sources (`out.t_out` <= duration, `in.t_in` < duration) and at least half of
each side's frames must be real source frames, or the render is refused. Cue plans (`cues`, `plan --cues`) run the
same join checks, so they never carry cues for a refused join, and a freeze-intro shifts every later cue by its
inserted frames.

Evidence the join does not state (motion, luma, hue) is measured from the sources with `transition_select.features`
and recorded under `conditions.measured`; absent evidence is never assumed.

## Methods

| Method | Frames (30 fps) | Cut | How it is made | Sound cue |
|---|---|---|---|---|
| whip | 8-14 (12) | middle; blur peaks on the frames either side | hard cut, then 9 x 3 shifted copies accumulated along the measured pan (mirrored borders), copy spread and travel peaking at the cut, scale ramp to 1.1 | whoosh (`air-soft`) leading 4-8 frames so its peak lands on the cut; no hit after |
| zoom-through | 10-16 (14) | middle | A scales 1.0 → 2.6 ease-in on its subject, B 1.5 → 1.0 ease-out, 3-frame overlap, zoom-blur accumulation (`params.radial_blur: false` to drop it) | air swell building into the cut |
| directional-wipe | 10-20 (14) | middle | soft-edged matte (8 %) moved with an ease; direction from `params.direction`, coordinates (eastward → left to right, northward → bottom to top) or dates (later → left to right). Refused without one | air across the frame, peaking at mid-wipe |
| dissolve | 12 fast, 20 medium, 30 slow | middle | crossfade over source handles on both sides | none: an l-cut note |
| dip | fade 5-8, held colour 3-6, fade 5-8 | middle of the held colour | fade to black (or `params.color: white`), held beat, fade in | a beat of silence over the held colour |
| photo-video | 24 hold + 10 dissolve | middle of the dissolve | the photograph held with a 3 % push, its subject registered on the footage's subject (error recorded), then dissolved into the footage (or the reverse) | none: a j-cut note for the footage's own sound |
| freeze-intro | 24-90 (45) | frame 0 | the incoming frame at `in.t_in` held with a 5 % push on the subject; lay the lower third over it separately | soft shutter on the freeze |

Frame counts scale with `--fps`; `params.frames` overrides within each range. Missing source handles are held from
the nearest frame and listed under `handles`.

## Limits

- Whip blur is synthetic: it hides a cut between two real pans, it does not create one. Static shots are refused.
- Zoom blur is an accumulation of zoomed copies, not optical; sources soften past about 2.6x.
- Output is a flat ProRes clip, not an editable Premiere transition. Native application evidence is not claimed.

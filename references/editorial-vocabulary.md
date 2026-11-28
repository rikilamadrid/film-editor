# Editorial vocabulary

A working vocabulary for a creative editor, made permanent at a director's request after a brief that said "the films rely too heavily on hard cuts". Each technique has an emotional job. Use it when the job is wanted, never to fill a quota. **Sometimes a simple cut is the best choice.**

Check `references/capability-matrix.md` for the current proof level before promising a technique, and `references/premiere.md` for the recipes.

## Routes (how to do it here)

| Code | Route | Notes |
|---|---|---|
| **N** | Native Premiere through the connector | `apply_transition` (Cross Dissolve, Dip to Black/White, others from `get_effects_list kind:videoTransitions`); `set_clip_transform` with `time`, or `add_keyframe` (Motion: Scale, Position, Rotation; Opacity) then `set_keyframe_interpolation` with `ease` or `bezier`; `set_clip_speed` (constant speed, `reverse`); crop, opacity and blend mode in `set_clip_transform`; `apply_effect` + `set_effect_property` (Gaussian Blur, Lumetri). Editable in Premiere. |
| **X** | FCP XML written by an agent and imported | `transitionitem` (Cross Dissolve, Constant Power), Basic Motion (scale, centre, rotation) with keyframes. Premiere's own XML round trip keeps Motion, transitions and Lumetri; SDR Conform must be reapplied. Easing is applied afterwards by the Premiere operator with `set_keyframe_interpolation`. |
| **R** | Rendered locally, imported as a clip | `scripts/motion_render.swift` (type, plates, photos in windows; eased `x`, `y`, `scale`, `opacity`, `reveal`; ProRes 4444 with alpha). ffmpeg for video compositions (grids, diptychs, split screens), `xfade` transitions (fade, fadeblack/white, dissolve, wipes, slides, circleopen/close, radial, zoomin, hblur, custom expressions), speed ramps (`setpts` per segment), freezes (`tpad`, `loop`), reverse, grain (`noise`), blur and halation (`gblur` + blend), `zoompan`. Keep the source script next to every render; give each revision a new file name. |
| **—** | Unavailable here | Tracked masks and rotoscoping, subject mattes (so no automatic text behind people), true depth parallax, optical-flow retiming in Premiere. Say so; do not imitate badly. |

Defaults for every move: **eased, never linear** (ease in and out, or ease out on arrival); no enlargement past about 115–120% of a 1080p source in a 1080p frame (more softens visibly); respect source frame rates (24 fps sources ramp and freeze in 24 fps steps; don't slow 30 fps footage below about 80% without frame blending, which makes it judder).

## 1. Dissolves and dips

| Technique | Purpose | Use when | Not when | How |
|---|---|---|---|---|
| Short dissolve (6–12 frames) | softens a join without saying "time passed" | two shots of one place or one feeling | on action that needs a cut | N, X |
| Long dissolve (1–3 s) | intimacy, memory, time passing | the end of a day, a quiet look, a photograph becoming life | in fast passages; more than a few per film | N, X (needs handles: check them) |
| Dip to black | a chapter ends; a breath | between days, before an ending | as decoration | N (demonstrated) |
| Dip to white / flash | a memory, a shutter, a bright change | a photograph taken, a new day | repeated flashes | N (demonstrated), R |

## 2. Cutting grammar

| Technique | Purpose | Use when | Not when | How |
|---|---|---|---|---|
| Match cut: shape, movement, colour, composition | links two places or moments into one thought | a real rhyme in the footage (a round window to a round plate) | forced rhymes the viewer cannot see | N; check the frame pair |
| Cut on action | invisible continuity, momentum | a gesture or a step that carries across | when the action should complete in one shot | N |
| Eyeline and reaction | relationship: who looks at whom | a look followed by what or who is seen; a companion's reaction after an action | inventing geography the footage lacks | N |
| Insert | detail, texture, a breath | a hand, a cup, a sign | as filler | N |
| Ellipsis and jump cut | time compressed, playfulness | a long walk or climb | when continuity matters | N |
| Parallel editing | two threads, comparison | two people's cameras, two places at once | without a clear rule | N |
| Long take | trust, presence, a complete action | a dance move, a kiss, a laugh that builds | when nothing develops | N (just don't cut) |
| Invisible transition | a seamless change of place | a full-frame occluder (a passer-by, a pillar, a dark doorway) | when the occluder is partial | N cut at the occluded frame; masks are — |

## 3. Camera moves made in the edit

| Technique | Purpose | Use when | Not when | How |
|---|---|---|---|---|
| Push-in | attention, intimacy, discovery of a detail | architectural detail, a face, a photograph | on every still; on soft footage | N/X Motion scale keyframes, eased; R for photos |
| Pull-out reveal | scale, context, awe | monumental spaces, a reveal of where we are | when the wide frame has no resolution to spare | N/X (start enlarged, ease out to 100%) |
| Digital pan / animated reframe | follows interest within a frame; portrait from landscape | a wide frame with a clear subject path | fast pans (judder) | N/X position keyframes, eased |
| Punch-in | emphasis, comic beat | a reaction, a joke landing | more than once in a passage | N (cut to a scaled copy) |
| Zoom transition between compositions | one image becomes the next | two compositions sharing a point (a plate centre, a window) | as a template whoosh-zoom | R (xfade zoomin, zoompan) or N scale keyframes on both sides |
| Motion matching | movement continues across a cut | two shots moving the same direction and speed | opposing directions | N/X keyframes matched across the cut |
| Parallax | depth in a photograph | a cutout supplied, or a foreground crop over a background | without real layers | R only with layers; true depth — |

## 4. Time

| Technique | Purpose | Use when | Not when | How |
|---|---|---|---|---|
| Speed ramp | energy change on a musical accent | a movement that peaks on a downbeat | constantly; as a creator signature | R (setpts segments; demonstrated as rendered day ramps); N constant speed only |
| Selective slow motion | savour a gesture | high-frame-rate sources, or a short moment | on 24/30 fps footage below about 80% | N `set_clip_speed`, R |
| Freeze frame / hold | a photograph inside the film; a punchline | a meaningful frame, on an accent | on a blurred frame | R, or N (exported still) |
| Rhythmic repetition, stutter | play, emphasis | a gesture worth repeating, justified by the music | without a reason | N (razor and duplicate), R |
| Reverse | surprise, a rewind | only when the action reads well backwards | when it looks like an error | N `reverse`, R |
| Stop-motion photo sequence | tactile rhythm, memory | 3–5 related photographs on beats (a common director taste) | single isolated inserts | R (demonstrated) |

## 5. Graphic and photographic transitions

| Technique | Purpose | Use when | Not when | How |
|---|---|---|---|---|
| Masked or occlusion reveal | a new place opens from within the old | an object crosses the frame | without a real occluder | R for static shapes; tracked — |
| Luma, exposure, blur transitions | dreamy or bright change of state | memory, a new day | as a pack | R (xfade hblur, fadewhite, custom expr); N blur keyframes |
| Shape wipe (circle, rectangle) | graphic play, a postcard logic | circular architecture to round plates | with no shape in the footage | R (circleopen/close, rectcrop) |
| Frame expansion to full screen | a small frame becomes the world | a photo or a panel grows into live video | without a link between the two | R, N scale keyframes |
| Photographic transition | a lived moment becomes a keepsake | photos animating into and out of live video | on every clip | R (demonstrated) |
| Reflections, pedestrians, architecture as natural wipes | elegant, found transitions | the footage offers them | forced | N cut on the covering frame |

## 6. Composition and layout

| Technique | Purpose | Use when | Not when | How |
|---|---|---|---|---|
| Split screen, diptych, triptych | a relationship neither frame shows alone; several perspectives | two people's views; one place at several scales; a rich architectural detail as an evolving triptych | arbitrary panels with equally busy action | R (demonstrated), N (scaled clips on V2/V3) |
| Animated grid, asymmetric layout | editorial composition, variety | mixed formats (vertical and square together) | the same layout repeated | R |
| Multiple crops of one shot | rhythm, scale play | architecture with repeating detail | on faces | R, N |
| Animated contact sheet, layered photo and video | memory, abundance | a day summed up | crammed | R (demonstrated) |
| Picture-in-picture, frame within frame | a window into another moment | a doorway, a phone, a print | as decoration | N (static demonstrated), R |
| Compositions that evolve | panels enter, change zoom, release to full frame | staggered entrances on phrases | all at once | R |
| Counting structure | the picture performs a count: 1, 2, 3, 4 panels, one musical cell each | a short vertical film whose subject has a number (an age, a set) | long films; a count without meaning | N (`layouts.py count_structure` + edit_build); see `creative-structures.md` |

## 7. Typography and graphics

| Technique | Purpose | Use when | Not when | How |
|---|---|---|---|---|
| Kinetic, art-directed type | voice, wit, chapter | few words on a phrase | random type, many fonts | R (motion_render; demonstrated typewriter) |
| Text behind subjects | depth, integration | a static shot with a clean occluding shape you can mask by hand | moving subjects (needs mattes) | R static only; tracked — |
| Interface-inspired minimal graphics | a gesture the film shows (a player, Play) | it sets the music or rhythm | as an overlay gimmick | R (demonstrated) |

## 8. Texture and look

| Technique | Purpose | Use when | Not when | How |
|---|---|---|---|---|
| Selective grain | tactile, analogue warmth | memory passages, photographs | everywhere, heavily | R (`noise`) |
| Halation, restrained leaks | warmth, nostalgia | a few bright night moments | as a filter on everything | R (gblur + screen blend); Premiere native — not proved |
| Double exposure | two moments in one mind | a face and a place, briefly | busy over busy | N (opacity, blend mode on V2), R |
| Black-and-white interlude | a pause outside time | a short passage with a reason | as a cheap "artistic" switch | N Lumetri saturation 0 (by index), R |
| Aspect-ratio shift | a change of register | a dream, a memory, a chapter | constantly | N crop, R matte |

## Restraint (what to avoid)

No vlog transition packs, constant ramps, excessive zooms, repeated flashes, overused whooshes, fake shake, random type or anything with an "iMovie or CapCut template" feel. Every device must be readable as a choice, not a preset. A strong film may use only a handful of these, each once and well. Vary vocabulary across a film; never repeat the same device on the same kind of join more than twice in a row.

## Example opportunities in a city travel film (not a checklist)

Dissolves for intimacy and passing time; push-ins on architectural detail; pull-out reveals of monumental spaces; circular architecture matched to round plates; a rich architectural detail as an evolving triptych with staggered entrances and zoom levels; photos animating into and out of live video; reflections, pedestrians and architecture as natural wipes; moments where several perspectives coexist; a music-player composition flowing into the opening footage; rhythm through duration, movement and composition; a complete dance or other key human moment uninterrupted.

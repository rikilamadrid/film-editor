# Wave 05: blind creative review, benchmark 001 ("Eight Minutes to the Coast")

Reviewer: independent agent (film editor / motion designer role). Blind: only the brief (`benchmark-001-spec.md`), the sources and
`map/facts.json` were read. Films: `w05-review/blind/film_{A,B}_{16x9,9x16}.mp4`. Date: 2026-12-05.

## Method
- Frames: 1 fps contact sheets of all four files. Dense A-over-B strips at 10 fps (intros 0-1 s, 1.6-2.4 s; captions 14.8-16 s,
  17.3-18.7 s; end card 40.8-42.2 s), 5 fps / 2.5 fps on the map (7.6-15.2 s), 30 fps on the scarf and whip joins (32.7-33.3 s,
  34.85-35.25 s), 15 fps on the mask and sun joins (36.5-37.7 s, 38.5-39.7 s), 10 fps on the collage entrance. Full-resolution
  stills for the map labels, the attribution and the whip.
- Per-frame A-vs-B PSNR (luma, 480 px) to find where the films actually differ.
- Audio (**measured, not listened to**): ebur128 integrated/LRA/true peak, silencedetect (-45 dB, 0.15 s), RMS envelopes at 250 ms
  and 50 ms windows, A-minus-B residual after gain match, scene-cut detection (`select='gt(scene,0.3)'`).

## Headline
The two films are the same edit. Same shot order, cut times, plates, card layout, follow-subject framing and almost the same mix
(A is 0.1 dB louder, and the residual between the two mixes is below -23 dB everywhere except 37.75-38.75 s and the last 0.3 s). The creative
differences are all in the finishing: the map, the transitions, the title behaviour, the collage camera and 9:16 typography. On
almost every one of those, B is the more careful, more on-brief film. A has one bolder move (a real whip), but it is badly executed.

## Scores (1-10)
| Criterion | A | B |
|---|---|---|
| Originality | 5 | 5 |
| Composition | 6 | 7 |
| Typography | 5 | 6 |
| Motion quality | 5 | 6 |
| Visual variety | 6 | 6 |
| Geographic accuracy | 6 | 7 |
| Photographic storytelling | 5 | 5 |
| Audiovisual sync (measured) | 6 | 6 |
| Editorial coherence and pacing | 6 | 6 |
| Aspect-ratio adaptation | 6 | 7 |
| **Overall creative** | **5.5** | **6.3** |

## Where they differ (timestamps)
Map (8-15 s)
- A 16:9 @08.2-15.0: the "ILLUSTRATIVE ROUTE" label is drawn on top of the burned-in attribution line ("...public domain. Route
  is illustrative."), and both become unreadable. B moves the label clear of the attribution, to the right.
- Counter vs route. B's counter follows the drawn geodesic distance: 24 km at the moment the line reaches Sintra (11.73 s), and 27 km
  at 12.0 s, which matches 24 + 9.7 x 0.31. A's counter runs on its own clock: it shows 25 km with the line already past Sintra
  @11.2 s and 29 km @12.0 s. Shown side by side, A's number does not describe the line.
- B draws the route dashed, which reads as "illustrative, not a road". A's solid red line looks like a road route.
- A 9:16 @12.6-15: label plates sit on their markers. SINTRA covers its dot, and CABO DA ROCA overlaps the route end. The title plate
  runs edge to edge with no margin. B offsets the plates, so all three markers stay visible (Cabo da Roca in accent green as the
  destination), and gives the plates rounded corners and a margin.
- Both films: label order and relative positions match `facts.json` (Cabo da Roca west of and slightly south of Sintra; Lisbon
  south-east). Nothing is invented. Both lose the attribution: in 9:16 the push takes the burned-in attribution off frame by
  about 12.5 s (it is visible for about 4 s, not the whole section), and in 16:9 its left edge is clipped from about 14 s ("ade with Natural Earth").

Transitions
- Whip @35.0. A uses a true whip with motion blur, but the blur is stepped (5-6 discrete ghost copies, strobing) and a dark
  vertical sliver flashes at the left edge @35.1. B builds the paper-slide pan the brief asks for: a clean hard-edged
  panel push. It is less kinetic, but it belongs to the paper world.
- Mask @37.0. A uses a hard-edged iris with a thin halo and shows a white crescent artefact as it opens (@37.2). B's iris is feathered. It is
  clean, but the soft edge goes against the paper-cut look. On style this is a draw; on execution B is better.
- Scarf @33 and sun disc @39: these are the same in both. The swoosh crosses over a crossfade, and the sun disc is a dissolve whose sun
  roughly lands.

Titles and collage
- End card @41.0: B pops it (scale-up with overshoot) as the brief asks. A fades it. B sets the credits (@43.4) on a paper strip, and
  A sets them as bare text.
- Intro pops @0/2/4/6: B starts the pop from a visibly smaller scale, so it reads as a pop. A's pop is mostly a fade.
- Collage 23-31 s: B adds a slow push across the section, which gives the slideshow some motion. A's camera is locked off. B's cards
  overlap their neighbours' edges a little more, but no centre is covered.
- A 9:16 @41-44.6: the two-line title plate nearly touches both frame edges. B leaves margins.

Audio (measured, not listened to)
- A -16.4 LUFS and B -16.5 LUFS integrated, LRA 4.6 LU for both, true peak -2.6 / -2.8 dBTP. All within spec. H and V share a
  bit-identical mix in each film.
- The kicks on the intro downbeats (0/2/4/6, about -12.5 dB against a -20 dB bed) land on the portrait pops. Map section: transients at
  8.0, 9.0 (pin) and 10-14 every 1 s. Action section: hits on every half second. Payoff @39.0 is the loudest moment in both (-5.4 dB
  RMS at 50 ms). Both films then drop to a quieter bed (-21 to -28 dB) in the closing section, which is the only real dynamic contrast.
- Neither film has the planned silence pocket at 38.5-39.0 s. The 50 ms RMS stays between -13 and -23 dB, with the snare roll
  continuing, so the payoff is not set up by a held breath.
- Tail: A fades to true silence (-80 dB @44.95; silencedetect from 44.85). B only reaches -53 dB at the last frame. The brief asks
  for "decays to silence at 45.0", so A is marginally closer.
- I found no ducking under titles in either film (the brief asks for none, and there is no voice).

## Shared strengths
- The cast intro is clean and warm. Each portrait is a paper card with a torn edge, the palette is consistent, and every intro is
  locked to a downbeat.
- The motif carries through: the red scarf is on Ana's portrait, trails behind all three runners, sweeps across the 33 s join and
  flies on the post in the closing plate.
- The 9:16 is genuinely recomposed. Portraits are full-width with the name below, the runners are followed from the ground-truth
  tracks (the subject stays framed in every sampled frame), the collage is a 2-column stack and the sunset plate is a tall composition.
- Loudness, cut timing and the beat structure are disciplined.

## Shared flaws (these keep both films far from "proud")
- Everything fades. Names fade rather than slide up, titles fade in and out, and the closing titles fade away @44.6. The paper-object
  language promised by the art direction (cards that stand up, slide and flip with contact shadows) appears only in the plates'
  borders, never in their motion.
- Dead space and slideshow pacing. The collage opens on one small card in the top-left corner of an empty pink page for a full
  second (@23-24, and the page is mostly empty until about 26 s). Then come 8 identical fade-pops at 1 per second, then a 2 s static hold on a
  real HDR-looking sunset photo (@31-33). That photo breaks the flat illustrated world just before the emotional climax.
- Generic titles. "Leave the city" and "Chase the sunset" are identical cream boxes in the same top-centre spot. There is no variation
  in scale, rotation or placement, and no interaction with the picture.
- The closing plate is thin. The runners are tiny, the headland is a flat rectangle, a stray dark line sits on the left horizon
  (@39.5-45), and the last 0.4 s is an empty hold.
- The riso and halftone texture is barely perceptible; the frame mostly reads as clean vector art with a vignette.
- Story beats "travel" and "remember" are thin: there is no car, no Beto at the wheel, Dara's music never appears, and Chen's photos are not
  framed as his.

## Distance to "proud" and what would close it
- A is about 4.5 points away. It needs to fix the collisions (label over attribution in 16:9, plates over markers in 9:16) and tie the
  counter to the line, redo the whip with continuous blur and no edge flash, add the end-card pop, and give the 9:16 plates margins. After that it
  still carries all the shared flaws.
- B is about 3.5 points away. Its finishing is mostly right, so the gap is direction, not polish. In priority order:
  1. Give titles physical paper motion (stand up or slide, with a shadow that grows, and exit by sliding off), and vary caption
     placement.
  2. Re-pace the collage: start with 2-3 cards, land the cards on the beat taps, and move the camera between clusters.
  3. Treat the sunset photo as a polaroid card, or replace it with the illustrated plate, so the world stays consistent.
  4. Cut the music at 38.5-39.0 so the 39 s impact lands out of silence.
  5. Keep the attribution on screen for the whole map section, independent of the push.
  6. Make the riso grain visible, and give the closing plate a real headland and larger figures.

## Verdict
B is the stronger film creatively. Confidence is moderate-high (about 75%). The two films share about 90% of their decisions, so the margin
is narrow and rests on finishing. B wins on map legibility and accuracy, 9:16 typography, on-brief transitions and title pops. A's
only clear edges are the bolder whip, which is flawed in execution, and a cleaner audio tail.

## Unblinding (added by Harness C after the review was written)
A = Kdenlive/MLT, B = FableCut. The reviewer read only the brief and the films.

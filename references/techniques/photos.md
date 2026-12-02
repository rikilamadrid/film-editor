# Photography and mixed-media cards

Ingest with `scripts/photo_ingest.py` (incremental ZIP or folder ingest, SHA-256 dedup, verified EXIF only), and read
`references/photography.md`. Verify contact-sheet picks against the rendered card. Unlabelled grids caused off-by-one
picks in production.

## PH1 · A photograph carries a beat
- **What:** a still is chosen for a job:
  - **context** (where, when, who);
  - **personality** (a face, a gesture);
  - **a bridge** between two moving scenes;
  - **a pause** (time stops).
- **Build:** name the job in the paper edit.
- **Leave out when:** a still would only fill a gap in footage.

## PH2 · Hold and breathe (not Ken Burns)
- **What:** hold a strong photo for 4–7 s with a 5–10 % push toward its meaning (a face, a hand, a sign) (Utah 0:01–0:06
  [obs]).
- **Build:** set the push direction from the content's `focus` point, not the image centre. Use `photo_card` hold
  or R `image` scale and x/y.
- **Leave out when:**
  - in a fast montage (static, 0.7–1.5 s per image);
  - when the photo's composition is the point (no movement at all);
  - pans across faces;
  - a different direction on every photo.

## PH3 · Photo cards and frames
- **What:** a print with a border, a soft shadow and a few degrees of tilt. Variants:
  - polaroid with caption;
  - taped corners (JFK 0:26 [obs]);
  - a rounded black pad for mixed archive (Utah 12:52 [obs]);
  - an oval medallion for a portrait (Utah 0:37 [obs]);
  - a torn edge.
- **Build:** K `photo_card` (the style sets frame, border, shadow and tilt). It drops or slides in, settles with a slight
  overshoot, and the sound is S `paper-land` or `tap`.
- **Leave out when:** the film's identity is clean-editorial (no frames); or the photo is a full-frame landscape that
  should breathe.

## PH4 · Accumulating layouts (stack, contact sheet, grid)
- **What:** photos arrive one at a time (every 1.5–3 s) into a stack, row, grid or scatter; then one is chosen and the
  others dim.
- **Job:** abundance, a period of time, selection ("of all these, this one").
- **Build:** K `photo_stack`, `contact_sheet`, or `layouts.py count_structure` for native layouts.
- **Leave out when:** more than about 9 visible at once on a phone.

## PH5 · Photo ↔ footage match
- **Ways:**
  - cut from live action to the photograph taken at that moment;
  - freeze on an honest frame and reveal a print border;
  - a photo comes to life by cutting to the clip from the same place.
- **Build:** N (capability D: the video-to-photograph cut is demonstrated). Match framing with `render_match.py`; use S
  `shutter` only if a camera was really used.
- **Leave out when:** the photo and clip are not the same moment or place; never pretend they are.

## PH6 · Cut-out restaging and layered depth
- **What:** a subject cut from a photo is placed on other backgrounds (a sketch, a texture, a map), or a photo is
  separated into 2–3 depth layers with gentle parallax (JFK 7:04 [obs]).
- **Build:** supplied alpha cut-outs (manual extraction, capability M), then R `photo` layers with camera `z` values
  for parallax (the parallax must stay under ~3 % of the frame).
- **Leave out when:** cut-outs would look cheap at the available resolution; or with family photos of people the
  director hasn't approved for stylisation.

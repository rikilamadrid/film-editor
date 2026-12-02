# Graphic design cards

## GR1 · An art direction system per film
- **What:** before any graphic is made, one style file fixes the film's type roles, palette roles, map language,
  photo frame, annotation hand, texture, motion eases and sound palette (`editing/art-direction.json`, written by
  `motion_kit.py style`).
- **Job:** every graphic belongs to this film, and this film looks unlike the last.
- **Build:**
  - Choose a family as a seed (night-atlas, sand-relief, archive-desk, field-notebook, clean-editorial,
    travel-journal) for the film's subject and feeling. Then vary it: `--seed`, and swap fonts or palette per the
    footage's own colours.
  - The style history refuses to reuse the previous film's exact look unless the director asks.
- **Evidence:** the corpus keeps a consistent system inside each film but changes it across eras and series (Vox orange
  and teal, later amber and coral with serif cards [obs]).
- **Leave out when:** never. Even a film with no graphics has a title style.

## GR2 · Type roles and hierarchy
- **What:** five roles, each with one job:
  - **display** (condensed heavy sans for single punch words);
  - **label** (tracked caps, small, for maps and tags);
  - **editorial** (old-style or transitional serif for titles, cards and credits);
  - **mono** (typewriter for evidence, dates and captions);
  - **hand** (for "you are here" and personal notes).
- **Use:** two roles per film at most, three on rare occasions.
- **Rules:**
  - one idea per frame;
  - generous negative space;
  - a max line length (`maxWidth`) so nothing clips;
  - legible at phone size (`--check --strict` on 16:9 and 9:16).
- **Evidence:** condensed caps for diagrams, serif for titles and credits, handwritten "I'm Right Here", and mono
  captions in Shorts [obs].
- **Leave out when:** the hand role in serious subjects, unless it is the director's own voice.

## GR3 · Meaningful colour (subject, counter-party, accent)
- **What:** the palette has roles, not just colours:
  - **ground** (background);
  - **ink** (text);
  - **subject** (us, the protagonist, the place we care about);
  - **counter** (the other side, a danger, the past);
  - **accent** (one highlight colour);
  - **land** and **water** for maps.
- **Evidence:** orange vs teal (Vox Borders), red vs blue at borders (Georgia, Korea), a single accent per film [obs].
- **Build:** the style roles are used by every K component. Ink on ground must be ≥ 4.5:1 contrast (the kit checks this).
- **Leave out when:** colour coding would imply a conflict that isn't there (a family film needs no "counter").

## GR4 · Annotation marks (arrow, circle, underline, bracket)
- **What:** marks drawn on top of a picture to direct the eye:
  - a hand-drawn arrow plus a short handwritten label;
  - a pen circle around a person or a word;
  - an underline sweep;
  - a bracket grouping items.
- **Build:** K `annotate` (R `path` and `ellipse` with wobble, `draw`, `arrow`), with S `pen-draw` for the stroke time
  and `tap` at the end.
- **Timing:**
  - circles draw in 0.4–0.8 s with an overshoot of about 0.1 of a turn;
  - arrows in 0.3–0.6 s;
  - labels follow 0.2 s after.
- **Evidence:** a red pen ring around a suspect (JFK 0:53, 7:16 [obs]); an orange arrow plus "I'm Right Here" (Korea
  0:40 [obs]).
- **Leave out when:** the image already directs the eye. More than one mark on screen at a time (except brackets
  over lists).

## GR5 · Document read-along
- **What:** zoom into the exact sentence in about 1 s, sweep a flat highlighter bar behind the words, blur or dim the
  rest of the page, and add a pen circle on a name if needed.
- **Evidence:** JFK 0:19–1:08 (coral bar, blurred page, two reports contradicting each other) and CIA 16:41 (yellow
  swipes about 1.5 s apart) [obs].
- **Build:** K `document` with the scanned letter, postcard, ticket or diary page. Text must be real and legible in the
  source; never retype or alter a document's words.
- **Use when:** family letters, tickets, diaries, newspapers, maps with handwriting.
- **Leave out when:** the document is unreadable (show it as a photo, PH3); or private text the director hasn't approved.

## GR6 · Texture and depth (paper, grain, vignette, shadow)
- **What:** subtle procedural paper, film grain, vignette, card shadows and depth blur, giving physicality.
- **Build:** R `texture` (paper, grain, vignette, generated, licence-free); `effects.shadow`; `pitch` and `tiltShift`
  for depth.
- **Leave out when:** clean-editorial films; and never stack every texture at once. Pick one that means something (paper
  for archives, grain for memory).

## GR7 · Titles that belong to the film
- **What:**
  - a masked rise, type-on, tracking settle or handwritten reveal, chosen from the film's motion system;
  - placed in the shot's negative space (`references/motion-design.md`, local ink pool);
  - a black beat or sound accent marks its arrival.
- **Build:** K `title` (never clips; `--check --strict` for both orientations).
- **Regression guard:** `tests/test_motion_render.py` keeps the title-position bug from returning (text drawn after map
  labels moved).
- **Leave out when:** a title would interrupt a continuous opening; then put the title over the first held wide or at
  the end.

# Publication: thumbnails, titles and descriptions

Load at stage 13, once a film is creatively approved and before anyone uploads it. Output folder: `<project root>/exports/thumbnails/`. Creative approval of a film is not permission to publish it. Keep the two apart (section 6).

## 0. Default: two cover assets per finished video

Every finished video ships with **one YouTube thumbnail (16:9) and one Instagram cover (vertical)**, both built on a **real frame of the finished film**, unless the director explicitly disables them (record it in `editing/state.md`). Never invent an unrelated poster when a strong real frame exists. Text and a light design treatment may be added but stay grounded in the footage.

Deliverables per video, in `exports/thumbnails/`: the final YouTube thumbnail, the final Instagram cover, the source frame and timecode used for each (in the spec JSON), and optional alternates when two strong directions exist. Sections 1 to 4 govern the YouTube thumbnail and the exploration of concepts; section 3b adds the Instagram cover; section 3c is the selection and verification practice for both.

## 1. Thumbnail art direction

- **Use only real material.** Every image comes from the trip's own footage and photographs. No AI-generated or AI-altered people, faces, bodies or places, and no stock imagery.
- **Choose frames that flatter and feel true.** Look for open eyes, a natural expression and a finished gesture, and pick a moment that is actually in the film. Avoid unflattering angles, mid-blink frames, cut-off chins and motion-blurred faces. Never use an image the people in it would not want shown. Check `editing/creative-continuity.md` for moments the director liked.
- **Use the best source available, but the picture must be in the finished film.** The base is a moment of the finished video. Extract it from the export (what viewers see), or from the original clip at the same moment with the film's crop and grade reproduced (read-only: extract to a new file outside `01 - Footage/`). Original photographs are fine for alternates and for non-default concepts, not for the default pair. Export frames are compressed and graded twice, so prefer the source where it is the same shot. Extracting frames locally is allowed. Sending frames to a cloud model needs the per-environment approval recorded in `editing/state.md`.
- **Treat the image photographically without changing who is in it.** Exposure, white balance, contrast, crop, grain, vignette and the film's grade are allowed. Do not reshape faces or bodies, smooth skin, swap expressions, replace skies, or add or remove people. Skin must look like skin.

## 2. Three genuinely different concepts

Make three concepts that differ in kind, not just in colour or crop:

| Concept | Idea | Typical form |
|---|---|---|
| **A, Cinematic** | a still from the film that could be a poster | one strong frame, wide or medium, at most a small title, a letterbox feel |
| **B, Editorial** | the magazine cover or the contact print | a confident crop or a photo pairing, a clean grid, refined type |
| **C, Contemporary** | the graphic language of the film's titles | bold type from the film, a cut-out or collage of real photos, the film's accent colours |

File names: `Thumbnail A — Cinematic.jpg`, `Thumbnail B — Editorial.jpg`, `Thumbnail C — Contemporary.jpg`, plus the reviewer's pick copied to `Recommended Thumbnail.jpg`.

## 3. Typography and readability

- **Use the film's own type identity:** its typefaces, colours and graphic marks (title cards and specs in `editing/titles.md` and the graphics JSON). Never use a random display font or a template look. Use at most about four words, or no text at all if the image carries the thumbnail.
- **Keep the bottom-right corner clear** of key content, because YouTube puts the duration badge there.
- **Check readability at small sizes.** Downscale each thumbnail to about **360×202** (desktop) and **168×94** (mobile) and look at both. The subject, the expression and any words must still read, on light and dark backgrounds. If they don't, simplify; don't just enlarge the text.

## 3b. The Instagram cover

- **Format:** vertical 1080×1920 JPG, sRGB, from the real frame (reframe or crop of the film's vertical picture, or of the 16:9 one with the subject kept whole).
- **Grid-safe:** the profile grid is 3:4 today and was 1:1 historically. Keep all key text and faces inside **both** centre crops of the 1080×1920 cover: 3:4 is y 240 to 1680, 1:1 is y 420 to 1500.
- **Mobile legibility:** short text that reads at phone size and at grid-tile size; it reflects the film's identity, not a generic promo.
- **Text for both assets:** identify the film quickly with the child's or main subject's name and age, a place or concept, a short subtitle or theme, and a year or chapter label. Concise and elegant, never overloaded (YouTube still about four words at most).
- **YouTube thumbnail intent:** the strongest representative frame, emotionally clear and striking at small size, uncluttered, short high-contrast text saying what the video is about; cinematic, not clickbait.
- **Design:** refined typography consistent with the film's own titles. Subtle treatment only: text, contrast help, a soft backing shape if needed. Never cover important faces or emotional action. Clean editorial over flashy promo.

## 3c. Frame selection and verification

- **Evaluate several candidate frames** (extract them from the export, locally) and choose intentionally. The film's best frame is not always the best thumbnail frame: choose for emotion, representativeness, clean composition and readability with text at thumbnail size.
- **Score candidates locally:** Apple Vision face capture quality and face position (the production's Vision tooling), a sharpness measure on the face region, and an aesthetics score. Measurements inform the choice; they do not make it.
- **Measure the finished asset:** text clearance from the face box (no overlap, record the gap in px), WCAG and APCA contrast of the text against the real background behind it, and Apple Vision OCR (`scripts/ocr_frames.swift`) on the asset at phone full-screen size and at profile-grid tile size (about 390 px wide). The text must be read back correctly at both.
- **Privacy:** when the environment does not permit viewing family frames (see `SKILL.md`, frame viewing), verification is by these measurements only, and the director looks at the image. Say so in the hand-off; never present measurements as a visual judgement.

## 4. Specification, sources and review

- **Output:** YouTube 1280×720 (16:9) JPG, sRGB, **under 2 MB** (YouTube's limit); Instagram cover 1080×1920 JPG, sRGB. Check with `sips -g pixelWidth -g pixelHeight` and the file size.
- **Recorded source:** each spec JSON names the source frame, its film timecode and the version of the film it came from.
- **Editable sources:** keep the files that rebuild each thumbnail in `exports/thumbnails/source/`. That means a spec JSON per concept (source image paths with timecodes or photo IDs, crop, grade, type, colours, positions) plus the render script, so a revision means editing the spec and re-rendering to a new file name.
  - Thumbnail renderers: `scripts/thumb_render.swift` and a generic `scripts/cover_render` (frame scoring, typography overlay, readability check) (to be added; see `docs/roadmap.md`).
  - Until they exist, use the project's own render script and keep it with the specs.
- **Contact sheet:** put the three concepts side by side at full size and at both small sizes, as `exports/thumbnails/Contact Sheet.jpg`.
- **Independent review:** a reviewer who did not make the thumbnails chooses the strongest. Criteria: readable at small sizes, true to the film, flattering and authentic, distinct from the other two, no clickbait. The reviewer copies the winner to `Recommended Thumbnail.jpg` and fills in "Recommended:" with a one-line reason. The director has the final word.

## 5. Title and description

Write them in `exports/thumbnails/YouTube Metadata.md`.

- **Titles:** three options in different directions, for example the film's own title with a searchable phrase, a line from the film's voice, and a plain descriptive one. Then **one recommendation** with a one-line reason. Balance being findable with having personality. No clickbait, no capitals for shouting, no emoji bait. Keep it within about 60 characters so it isn't cut off.
- **Description template:**
  1. A short personal note, like one you would send with a home film: warm, understated, first person. Not tourism copy and not marketing. Mention only places and moments that are in the film and verified in the catalogue; leave out places marked "?".
  2. Place and date, for example "Lisbon, May 2025".
  3. Accurate credits, starting with music as "Music: Artist — 'Title'". Add album, label or composer only when a local file or licence verifies them.
  4. A few relevant hashtags, 3 to 5.
- **Instagram:** the same note, shortened to a caption, and the same credit rules.

## 6. Rights note (for the director, not for pasting)

At the end of the metadata file, add a separate **Publication rights note** that keeps **creative approval** apart from **publication rights**:

- the creative status (for example "approved <date>");
- for each music track: commercial, library or original; the licence held, if any, with proof, as recorded in `editing/export-spec.md` (see "Soundtrack licensing" in `references/delivery-qa.md`);
- for a commercial recording without a licence, state plainly that it is **not cleared** and needs a sync licence and a master-use licence, or a publishable version with original or licensed music;
- what to expect if it is uploaded as it is (Content ID: muted audio, blocked regions, claims).

Never claim clearance an agent cannot verify.

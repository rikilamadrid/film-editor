# Creative Lab

The Creative Lab gives SPLICE 87 creative judgement that runs by default: how graphics arrive and leave, which join
serves a cut, which sounds are earned and exactly where they sit, and which technique fits a moment. Read this page
when choosing techniques for a film; do not load the recipe index whole.

## Use in a production (stage 1-6, without being asked)

1. **Tone once per film.** Put `"tone"` (calm, nostalgic, neutral, energetic, comedic, tense) in
   `editing/art-direction.json` under `motion`. The kit's title lifecycle, the transition choice and the sound
   proposals all read it.
2. **Find techniques per moment, briefly.**
   `python3 scripts/creative_recipes.py find --intent <memory|introduce|place-change|...> --tone <t> --has photos=8,video,place --used <ids so far>`
   prints at most five lines; `show <id>` the one you will use. A recipe needing media you do not have is not offered.
   Record the choices (and the `--used` list grows) so no single device dominates the film.
3. **Choose joins from evidence.** Describe each significant join (intent, tone, pace, the two shots) in
   `editing/joins.json`; measure motion, brightness and colour with
   `python3 scripts/transition_select.py features CLIP --side out|in --at S`; then
   `python3 scripts/transition_select.py plan editing/joins.json`. A cut wins unless something is clearly better;
   each result carries its native route and how the sound should behave. Render the chosen joins with
   `python3 scripts/transition_render.py render JOIN.json --out DIR` (refused when the conditions do not hold) and
   collect their cues with `transition_select.py plan editing/joins.json --cues editing/transition.cues.json`.
4. **Plan sound with anchors.** `python3 scripts/sound_plan.py from-events editing/events.json --tone <t>` proposes a
   small, motivated plan; edit it, then `sound_plan.py check` (unplaced cues are dropped with a reason) and
   `sound_plan.py render` (designed stem plus an editable native audio fragment that keeps location audio separate).
5. **Graphics leave on purpose.** Every kit title, lower third, chapter and location card has a lifecycle chosen by
   tone and graphic index (`references/motion-kit.md`, Lifecycle). `motion_lifecycle.py variety` on the film's
   graphics list catches monotony before review.
   Photographs vary too: compositions (editorial, split, scrapbook, polaroid-row) and entrance-matched photo exits;
   `motion_lifecycle.py variety --photos` on the film's photo treatments catches a slideshow.

## Creative identity across films

The style hash refuses only an exact repeat of a whole look. `scripts/creative_identity.py` compares a film with the
director's previous films facet by facet, so a near repeat is caught too: the same paper ground, the same push on
every photograph, the same map look or title treatment.

- `creative_identity.py backfill` (once; read-only) catalogues previous productions from the production roots and
  `productions.json`; `creative_direction.py record` adds each delivered film. The catalogue is
  `FILM_EDITOR_HOME/identity-catalogue.jsonl`, private data that never enters the repository.
- `creative_identity.py check --project ROOT` prints, per facet, repeat / close / distinct with the evidence
  (`ground #e6d8ba paper 0.34 vs #e3d6b6 paper 0.34 (ΔE00 1.1), like <film>`), in-film monotony, and alternatives
  distinct from history. It exits 2 when a facet repeats one of the last five films (`--window N`);
  `creative_direction.py check` runs it whenever a catalogue exists.
- Thresholds: ground ΔE00 < 3 with the same texture kind is a repeat (what a viewer cannot separate on graded video),
  < 8 close; palette roles averaging ΔE00 < 5 repeat, < 10 close; categorical facets repeat when 80 % of at least
  three attributes match, close at 60 %. Transitions and sound (small vocabularies) are close at most. The same push
  on every card, as in two recent films, is a repeat habit.
- A deliberate reuse is written in `editing/creative-direction.md`: `Reuse <facet> from <film>: <reason>` (facets:
  ground, palette, typography, motion, photos, maps, titles, transitions, style, sound), or
  `Same look as <film>: approved by director` for everything.
- Limits: it reads what the art direction and the render manifests record, not the pixels of the finished film; a
  look built by hand in Premiere or After Effects is invisible to it.

## What is here

| Piece | File | Status |
|---|---|---|
| Recipe index (progressive disclosure) | `references/creative-lab/recipes.json`, `scripts/creative_recipes.py` | working (K) |
| Title lifecycle | `scripts/motion_lifecycle.py`, renderer exit properties | working (K) |
| Photo compositions and photo lifecycle | `photo_stack` layouts, `motion_lifecycle.py` photo exits and `variety --photos` | working (K) |
| Footage inside photo slots (`photo.footage-in-frame`) | `{"video": ...}` slots in `photo_card` / `photo_stack`, renderer photo `frames` | working (K; synthetic clips) |
| Kinetic words timed to speech (`type.kinetic-words`) | `motion_kit.py render kinetic_words`, word times from the transcribe.py cache | working (K; whisper.cpp times approximate) |
| Transition selection | `scripts/transition_select.py` | working (K) |
| Transition rendering (source-gated) and their sound cues | `scripts/transition_render.py`, [transitions.md](transitions.md) | working (K; independent ffmpeg render, not native) |
| Sound cue planning | `scripts/sound_plan.py` | experimental (synthetic tests) |
| Subject cut-out, type behind the subject, 2.5D depth | `scripts/subject_mask.py`, kit `type_behind` / `cutout_depth` | working (K; Vision on generated figures only) |
| Map treatments (chosen per film, Natural Earth only) | `scripts/map_treatments.py`, `motion_kit.py treatments` | working (K); topographic experimental |
| Style library (compose, borrow facets, style frames) | `references/creative-lab/styles/`, `scripts/creative_styles.py` | working (K); riso and light table experimental |
| Creative identity across films (fingerprint, catalogue, near-repeat check, suggestions) | `scripts/creative_identity.py` | working (K; synthetic productions) |
| Shared audiovisual timeline (merge, to-cues, verify placement) | `scripts/av_timeline.py`, `references/creative-lab/timeline.md` | experimental (synthetic tests) |
| Procedural web backend (optional: node + playwright-core + local Chrome) | `scripts/web_render.py`, `scripts/web/render.mjs`, `references/creative-lab/web-backend.md` | working (rendered on this Mac; skipped without the backend) |
| Swiss-grid kinetic type, CRT / scanline overlay (web demonstrations) | `assets/web/kinetic-swiss/`, `assets/web/crt-overlay/` | working (rendered on this Mac) |
| Research record | `references/research/creative-lab-2026-12.md` | — |

Status words follow the recipe index: **verified** (native or production evidence), **working** (implemented and
tested, kit or synthetic), **experimental** (partial, or not run in its native application), **reference**,
**planned**. A script existing is not a status; native After Effects or Premiere claims need application evidence
recorded by the operator (`docs/adobe-validation.md`).

## Adding a recipe

Add a record to `recipes.json` with every field (`creative_recipes.py check` lists them), point `implements` at the
real component, registry capability, card or script, and state the evidence in `validation`. `check` refuses broken
references and a `verified` status without native or production evidence.

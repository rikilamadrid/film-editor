# Creative intelligence: find relationships, then make an edit

Use alongside `craft.md`, `advanced-craft.md`, `creative-reference.md`, `motion-design.md` and `sound-and-music.md`; reuse their tools and existing catalogues. This method adds editorial judgement, not another analysis pipeline. Operational truth lives in `capability-matrix.md` and `premiere.md`.

## Start with a point of view

Write one sentence about what the audience should feel or understand. Choose the governing contrast: public/private, motion/stillness, spectacle/gesture, anticipation/release, or another supported relationship. Identify the human moment that must survive every refinement.

Inventiveness is not effect density. A graphic flourish, an awkward pause and an unadorned glance can each be the boldest choice. Do not impose fixed quotas on matches, titles or silence; judge their purpose, contrast and cumulative fatigue in this film.

## Discover relationships without reanalysing everything

Read the canonical clip/photo index and existing notes first; process only new assets or evidence needed for a specific join. Preserve stable identifiers. Form small groups by movement direction, gesture, composition, focal position, shape, palette, subject, sound, contrast and emotional association.

Keep a short relationship card for each serious candidate:

```json
{"id":"R07","purpose":"turn public spectacle into a private joke","a":{"asset":"V076","in":0.3,"out":5.3},"b":{"asset":"P014","frame":null},"relationship":"gesture / photograph counterpart","evidence":{"frames":[],"motion":"unverified","audio":"local measurements only","metadata":"capture dates checked"},"anticipation":"viewer expects another landmark","payoff":"the familiar person answers the frame","cut_anchor":"source gesture apex; verify at ±2 frames","method":"native cut + still hold","status":"candidate","reject_if":"photo is unrelated or gesture is cropped","proof_export":null}
```

The example is a schema, not a finding about a real photograph. Never invent a photo, sound, same-day event, eyeline or causal relationship. Distinguish a graphic association from a claim that two shots show continuous action.

Inspect outgoing/incoming boundary frames at the intended crop, plus enough local motion information to test direction and speed. Record actual source times and actual timeline readback. A shared object alone does not make a useful match; attention should land somewhere deliberate.

Choose the few relationships that advance the premise. Build a short versioned study, inspect its export, then accept, revise or reject it. Keep unused cards in the archive rather than turning them into director decisions.

## Anticipation, payoff and rhythm

Show enough of an action to create an expectation; cut at the moment the next image can complete, interrupt or reinterpret it. Protect the response after a joke or intimate gesture. Use a callback only if its later context changes its meaning.

Match action for continuity; juxtapose for thought; repeat for recognition; break the pattern for surprise. A sound can announce arrival before picture or keep a place in memory after picture leaves. Vary density within a passage instead of turning the whole film into one tempo.

For every technique ask: **What is gained? What is lost if it is removed?** Compare the expressive version with the simple cut. Keep the technique when it improves story, rhythm, atmosphere, humour or emotion; remove it when it merely advertises the editor.

## Photography and moving images

When photos arrive, catalogue incrementally without altering originals or metadata. Record stable photo IDs, path, hash, orientation, dimensions, capture time/zone and uncertainty, colour profile, duplicate group and relation to video IDs. Hash equality proves exact duplication; visual similarity and burst grouping only nominate near duplicates. Keep RAW/JPEG/HEIC pairs and alternate edits distinguishable.

Look for missing moments, alternate viewpoints and aftermaths, not just prettier versions of video. The shift from moving image to photograph should mean something: choosing a memory, stopping on a gesture, comparing two looks or revealing what was outside the frame.

Use contact sheets as editorial sequences, diptychs/triptychs as comparisons, and layered prints as a point of view. Paper borders and postcard notes should belong to the film's world. Avoid a routine pan across every still. A static photo can be the release after movement.

Label video-derived stills as such in production records. Never pass them off as supplied photographs. Match aspect ratio and subject position intentionally; allow portrait and landscape to coexist as designed compositions. Check a proposed photograph-to-video match against both capture metadata and visible detail before implying one moment.

Import only selected assets when the editor holds the Premiere lease. Original photographs remain local-only unless their specific environment's recorded visual permission covers the intended derivative; do not infer original-image upload permission from approval of downscaled video frames.

## Typography, graphics and sound belong to the scene

Design the complete composition before animation: subject, negative space, type hierarchy, crop and reading order. Give text a role—voice, chapter, joke, label or visual counterpoint. Time its entrance to a meaningful gesture, sound or reveal; its disappearance must not erase the emotional payoff. Handwriting should be the director's or an explicitly designed annotation, not fabricated personal testimony.

Prefer native editable picture, still placement, transforms and audio. The existing motion renderer is appropriate for type reveals, photographic windows and graphic transitions: retain its JSON source and state that the resulting movie is prerendered, not native editable text. Tracked foreground masking needs an actually demonstrated method; do not confuse a rectangular graphic reveal with a subject matte.

Build sound in layers: location bed, selected synchronous detail, deliberate accent, music and meaningful space. A shutter belongs to a photographic event; a paper turn belongs to a page-like change; a whoosh needs perceptible motion or an intentional metaphor. Footsteps, transport, typing and mechanical sounds should have a locatable cause unless deliberately nonliteral.

Keep source/creator, original URL, licence/version, retrieval date, attribution, modifications and intended use with every imported effect/music asset. No assumed reuse rights from a reference soundtrack. Locally synthesized sounds are authored effects, not recordings of the trip. Measure peaks and transitions locally; measurements do not prove sound identity, comic timing or listening quality.

Music synchronization means phrasing and expressive anchors, not compulsory cuts on beats. Musical breaks, room tone and complete silence are all available choices when intentional. Do not turn a preference for room tone into a ban on silence; check whether the silence reads as dramatic purpose or accidental missing audio.

## Colour: correction before personality

First establish source interpretation and output colour space, then correct exposure/white balance shot by shot, preserve skin, match neighbours, and only then shape a palette. An HDR-to-SDR conform is a technical transform, not a creative grade. Native SDR Conform was demonstrated for HLG clips in a real project; verify each source and avoid applying it again to already conformed or SDR imagery.

For example, for an autumn city of pale stone, test warm limestone, restrained amber/gold and burgundy against cool slate skies and deep green; retain believable skin and blue-hour separation. This is a project palette, not a universal LUT. Protect faces/windows in backlight rather than warming every pixel. Check matched frames and scopes/measurements before and after export.

Selective colour, film-inspired contrast, grain and halation require a purpose and a demonstrated path. Keep subtle texture stable through an intentional passage; avoid hiding mismatched cameras, damaged highlights or poor exposure with an overlay. Never claim final skin matching or calibrated colour from downscaled contact sheets alone.

## A small living creative radar

At a new project's creative stage, or on explicit radar request, check the library date. If the last pass is over 90 days old, discover **three** exceptional recent works spanning different disciplines or regions; include one outside the established creator circle. Prefer finished original work published in the last year. Give emerging creators consideration based on the work itself. Keep tutorials, advice and template demos in the craft references. Retain dates and label older discoveries accurately. Use the director’s pinned references in `~/.film-editor/library/INDEX.md` and their taste in `~/.film-editor/creative-profile.md` before this supplementary scan.

For each keep only: direct work link, creator/date, evidence actually inspected, one editing decision, one transferable principle, one possible application and one reason not to use it. Separate creator statement, third-party description, inspected frames, measured timing and inference. If playback is inaccessible, say so; published chapter times are not observed cut times.

Use the existing `~/.film-editor/library/` entries/index, not a second database. Keep reusable methodology here and personal taste/evidence in that canonical data location. Refresh on the above triggers; do not silently create cron jobs or claim a continuous background service. A chosen technique must earn its place through a rendered application, not through documentation alone.

## Review remains curated

Respect the project's option count and existing approval gates. Refinements replace the current representative preview only after preserving its prior sequence/export. Archive research, discarded techniques, capability notes and comparisons. Present the film, its concept and the few decisions the director actually needs; never begin an unselected full-film treatment because a technique became available.

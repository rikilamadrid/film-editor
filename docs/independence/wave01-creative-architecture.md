# Wave 01 / Specialist 03: application-independent creative architecture

Branch `feat/project-independence` at 1.18.0, 2026-12-05. Read-only study; nothing installed or run.
Labels: **V** verified (read in this repo, or on a fetched page in this session), **C** claimed (general knowledge or a
search snippet, not read at source), **U** unknown. Paths are repo-relative.

## 1. Inventory of what already exists

### 1.1 Existing representations (the seeds of a shared production representation)

| Representation | Where | What it carries | Coupling |
|---|---|---|---|
| Editorial INTENT json | `scripts/edit_build.py:12-36` | chapters, items (clip/card/stack), mode, frame, gain, a_lead, v_delay, crop, music | none; stdlib + ffmpeg (V) |
| Resolved PLAN json (`<name>.plan.json`) | `edit_build.py:5-8`; consumed by `render_match.py`, `frame_track.py`, `reframe.py`, `native_build.py` | absolute in/out, framing, gains, ids, `techniques`/`features`/`role` declarations | plan is app-neutral; `native_build.py` adds Premiere-only fields (`keyframes`, `look`, `lumetri`, validated at `native_build.py:2112-2133`) (V) |
| FCP7 XML + `.native.json` | `edit_build.py:7-9` | an editor-importable timeline (an interchange format already) | FCP7 XML is Premiere-flavoured but importable elsewhere (C) |
| AV event timeline v1 | `scripts/av_timeline.py:17,79-123`; `references/creative-lab/timeline.md` | typed point/region events (`cut`, `graphic-in`, `beat`, `dialogue`, `sfx`...), `merge`, `to-cues`, `verify` (onsets vs plan, 20 ms) | none (V). It is an event/clock layer, not a clip/track model |
| Recipe index | `references/creative-lab/recipes.json` + `scripts/creative_recipes.py` | per-technique `fit`, `needs`, `parameters`, **`routes` {kit, native, independent}**, `implements`, `licensing`, `validation`, `status` (verified/working/experimental/reference/planned) | route names already imply a backend concept; no common contract (V) |
| Style records | `references/creative-lab/styles/*.json`, `scripts/creative_styles.py:48` | colour/type/motion/transition/map/photo/sound grammar, `art` overrides in the kit schema, a `backends` key, provenance | app-independent (V) |
| Art direction json | `scripts/motion_kit.py:1-12` (`editing/art-direction.json`) | one style per film feeding every graphic | independent; it is the kit's own schema (V) |
| Studio capability registry | `assets/studio/registry/<id>.json`; `scripts/studio.py:18-23` | `id, section, app, status working/verified/experimental/planned, requires, command, evidence, editable_source` | closest existing "capability manifest"; per capability, not per backend (V) |
| Capability matrix | `references/capability-matrix.md` | D/S/M/A statuses for editing techniques with evidence keys P,K,G,S,H,Y,X,I,V | Premiere-centric prose (V) |
| Review/evidence record | `scripts/story_review.py`, `brief_check.py`; contract in `references/studio-evolution-interfaces.md:1-30` ("the plan is the interface") | dated JSON bound to master sha256 | independent (V) |
| Backend manifests | `scripts/web_render.py:321` (`{"backend":"web","backend_version":"1",...}`); `splice.py:436` reports `backends.web_render` | produced-asset manifest with backend id | the only "backend" in code today (V) |

### 1.2 Modules: what each does, coupling, candidate role

| Module | Produces / represents | Coupling | Role |
|---|---|---|---|
| `av_timeline.py` (628 l.) | merged event clock for picture+sound | independent | **core of representation** (events); extend with clip model links |
| `edit_build.py` (641) | intent -> plan -> FCP7 XML/EDL | plan independent, XML Premiere-oriented | core (plan) + adapter (XML exporter) |
| `native_build.py` (2314) | plan -> editable Premiere sequence via MCP | **Adobe/Premiere-coupled** | backend adapter `premiere-native` |
| `premiere_client.py`, `premiere_levels.py`, `session.py` leases | MCP bridge, deny list, leases | Adobe | adapter internals |
| `adobe_ae*.py`, `adobe_ps*.py`, `adobe_recipe.py` (44 l., "never runs an app"), `adobe_render.py`, `adobe_delivery.py` | typed JSX packages, aerender, AME journal | Adobe | adapters `after-effects`, `photoshop`; experimental (V: `docs/architecture.md` Adobe section) |
| `motion_kit.py` (4440) + `motion_render.swift` (1675) | titles, lower thirds, maps, photo compositions -> PNG / ProRes 4444 alpha + `cues.json` | **independent of Adobe; macOS-only (Swift/CoreText)** | specialist engine `kit-swift`; its content JSON + art direction are representation candidates |
| `motion_lifecycle.py` (729) | entrance/hold/exit choice, variety audit | independent | core policy (library) |
| `layouts.py` (250) | diptych/triptych helpers returning edit_build items | independent | core (plan helpers) |
| `map_treatments.py` (402), `geodata.py` (343) | cartographic palettes; Natural Earth fetch with SHA-256 and ATTRIBUTION (`geodata.py:33`) | independent | data/fact layer + engine input |
| `creative_styles.py` (384), `creative_recipes.py` (240), `creative_direction.py` (334), `technique_search.py`, `references/techniques/INDEX.md` | style library, recipe finder, direction gate, technique registry (the "one registry" per studio-evolution doc) | independent | **recipe/style registry layer exists** |
| `transition_select.py`, `transition_render.py` (802) | join choice from measured features; ffmpeg-rendered join + cues | independent (ffmpeg) | engine `ffmpeg-composite` |
| `sound_plan.py` (590), `sfx_cues.py` (452), `sfx_synth.py` (685; licence "original, generated by SPLICE 87", `:33`) | anchored cue plan, SFX stem, procedural SFX | independent; ffmpeg only | audio engine (done; see 2.5) |
| `audio_qa.py` (1210), `verify_export.py`, `delivery.py` | loudness/true-peak gates, independent delivery QA (`verify_export.py:1-25`: -16.5 LUFS youtube, TP -2 dBTP) | independent | evidence layer |
| `reframe.py` (464), `frame_track.py` (337), `vision_dense.swift`, `subject_mask.*`, `subject_qa.py` | subject-aware 16:9<->9:16 plans in native-builder plan format | independent (Vision = macOS) | plan transforms |
| `render_match.py` (203) | expected-vs-exported shot correlation, edge scan | independent (ffmpeg) | **backend-agnostic validator** (needs only plan + export) |
| `web_render.py` (452) + `scripts/web/render.mjs`, `package.json` (playwright-core 1.65.1) | page contract `READY/render(t)/DUR/EV/TEXTS`, frame-by-frame Chrome render, sandboxed loopback, seeded `Math.random`, events -> av_timeline | independent; optional node+Chrome | engine `web`: proven path for Motion Canvas-like or MapLibre pages (`references/creative-lab/web-backend.md`) |
| `studio.py`, `story_review.py`, `run_status.py`, `resource_ledger.py`, `storage_plan.py`, `cleanup.py`, `archive_*`, `vault*` | catalogue, review, resource gates, retention, archive | independent | evidence + archive layers |
| `orchestrate_plan.py` | not present (U: orchestration lives in `references/orchestration.md`, `run_status.py`, `lifecycle.py`) | | |
| `docs/architecture.md`, `docs/capabilities.md` | 4-layer picture; Premiere connector is "the only timeline bridge" (`architecture.md` Adobe section) | prose | to be rewritten around backends |

Existing schemas for timelines/edits: **no JSON Schema files** (V: none found by name); schemas are code-validated dicts
(`av_timeline.validate`, `native_build.validate_plan`, studio `STATUSES`). Dataclass-based models: none observed.
Proposal 3.3 therefore adds the first formal schemas.

### 1.3 Provenance conventions already in repo (V)

`LICENSES/THIRD-PARTY.md` lists each adapted file with upstream path, commit, copyright and MIT text.
`references/creative-lab/upstream-lemo-opuscar.md` records the rule set: no CC BY-NC text; MIT snapshot `8814b84`
(2026-10-29) docs and code reusable with notice; v2.0.0+ docs are CC BY-NC 4.0 (code stays MIT, films CC BY 4.0);
ideas learned not copied; nothing upstream executed; credit line "Adapted from Lemo-Opuscar by Lemomo (LemoLab), MIT".
`recipes.json` carries `licensing` per recipe ("original implementation; no third-party assets"). Keep three
provenance classes distinct in every manifest: **adapted (MIT notice)**, **original (written without the NC source)**,
**learned idea (no text)**.

## 2. Creative engines: research

| Engine | Licence | Automation fit on macOS | Verdict |
|---|---|---|---|
| Motion Canvas | MIT (V: prior record `references/research/creative-lab-2026-12.md`, repo LICENSE read 2026-12-05) | TypeScript scenes; rendering is editor/browser driven, **no official headless CLI found** (V, same record). Could be driven through the existing Chrome path if a scene is exported as a page with `render(t)` (C, untested) | candidate; needs spike. Not a hard dependency |
| Remotion | **Source-available, not OSI open source.** V (https://github.com/remotion-dev/remotion/blob/main/LICENSE.md, fetched): free for an individual, for-profit organisations of up to 3 employees, non-profits, and evaluators; larger for-profit companies need a Company License; resale/relicensing of derivatives prohibited. C (search snippets, e.g. https://snapcn.dev/remotion-license-pricing): Company pricing about $25/seat/month creators plus about $0.01/render automators, $100/month minimum; sources disagree, confirm at remotion.pro. U: whether personal film-making by the repo owner stays "individual" if SPLICE 87 is distributed to others | `npx remotion render` headless via Chrome (C). Each *user* of SPLICE 87 would need to satisfy the licence themselves | **flag**: usable by the owner as an optional external engine; must NOT be vendored, pinned as a default dependency, or required by an MIT skill that others install. Prefer Motion Canvas or the existing web path |
| Blender | GPL-2+/3 for the app (C). Rendered output and your own scenes are not GPL; a script that `import bpy` runs inside Blender and is conventionally treated as GPL-bound when distributed together (C: confirm). Keep scripts as data-driven generators run by a user-installed Blender; never bundle | `blender -b -P script.py -- args`, `-E CYCLES/BLENDER_EEVEE`, Apple Silicon Metal (C) | strong for 3D, parallax, 2.5D, synthetic footage; optional external engine |
| MapLibre GL JS | BSD-3-Clause (V: prior record, repo LICENSE) | pure web; fits `web_render.py` (page contract: `render(t)` drives `map.jumpTo`, wait for `idle`). The sandbox aborts all non-local requests (V: web-backend.md), so tiles/style must be **local**: a PMTiles/MBTiles slice served from the page folder, or a one-time allowed fetch recorded in a manifest (U: needs a spike; WebGL under software raster is slow but deterministic, V statement in web-backend.md) | candidate engine `maplibre-web` |
| Map data | Natural Earth: public domain, already fetched with SHA-256 (V `geodata.py`). OpenFreeMap: MIT project, OSM data via OpenMapTiles, commercial use allowed, no key, attribution text "OpenFreeMap (c) OpenMapTiles Data from OpenStreetMap" **required for video** (V https://openfreemap.org/, fetched). OSM data: ODbL, attribution "(c) OpenStreetMap contributors" (V prior record line 50; C otherwise). Protomaps extracts: ODbL via OSM (C) | | Default stays Natural Earth; add OSM-derived only with burned-in attribution and a manifest entry |
| OpenTimelineIO | Apache-2.0 (C, not confirmed on the fetched page). Python package `opentimelineio`; built-in adapters otio_json/otiod/otioz; `OpenTimelineIO-Plugins` adds AAF, ale, burnins, cmx_3600, fcp_xml, maya_sequencer, svg, xges; extra fcpx_xml, hls_playlist (V https://opentimelineio.readthedocs.io/en/latest/tutorials/adapters.html). kdenlive adapter: **not listed** there (U; C that a contrib/community one exists) | Carries tracks, clips, source ranges, transitions, markers, gaps, free-form `metadata` dict. Does **not** model effects, keyframes, text layers, nested compositing, Lumetri, mixing automation: these ride in `metadata`/ effect stubs and are lost in exchange formats (C, standard OTIO scope; the fetched page says nothing about limits, U) | **use as an optional interchange target, not the source of truth.** A new package dependency conflicts with the stdlib-only rule (`docs/architecture.md` section 3), so keep it behind an optional adapter like the web backend |
| Audio (ffmpeg) | LGPL/GPL by build (C) | `loudnorm` (EBU R128 two-pass), `sidechaincompress`, `afade`, `acompressor`, `alimiter` all native ffmpeg filters (C). In repo: `afade` in `plan_preview.py:261-264`; loudness/true-peak measurement and gate in `audio_qa.py`, `verify_export.py`; ducking planned in `sfx_cues.py` (`--dialogue-lufs`), dialogue-protect 6 dB in av_timeline; synthesis in `sfx_synth.py` (original licence) | Audio is largely covered. Gap: a **backend-neutral mix spec** (stem levels, duck rules, fades) that renders the same in ffmpeg and as native audio fragments (`sound_plan.py render` already writes "editable native audio fragment") |
| lemo-opuscar | MIT code at all versions; docs MIT to `8814b84`, CC BY-NC 4.0 from v2.0.0 (V: repo record checked 2026-12-05; fetched README confirmed code MIT, rest of licence list not read in this session) | not executed (rule 4) | continue current rules; no new reuse needed for this wave |

## 3. Proposed architecture

### 3.1 Layers mapped onto existing modules

| # | Layer | Exists today | Gap |
|---|---|---|---|
| 1 | Creative direction | `creative_direction.py`, `creative_intelligence.md`, technique INDEX, `brief_check.py` | none |
| 2 | Media / fact intelligence | `analyze_footage.py`, `media_catalog.py`, `transcribe.py`, `music_analysis.py`, `geodata.py`, `fact_check.py`, `photo_ingest.py` | place-fact record (coordinates, source, licence) per map element |
| 3 | Editorial + AV plan | `edit_build.py` INTENT/PLAN, `layouts.py`, `reframe.py`, `av_timeline.py`, `sound_plan.py` | the PLAN has no schema, no version field, and carries Premiere fields |
| 4 | Recipe / style registry | `recipes.json` (routes kit/native/independent), `creative_styles.py`, Studio registry | routes are strings, not typed adapter references |
| 5 | **Production representation** | fragments (above) | **missing as one object**: a `production.json` that references the plan, event timeline, art direction, element realisations and sources |
| 6 | Backend adapters | `native_build.py` (Premiere), `adobe_*` (AE/PS), `motion_kit`+Swift, `web_render`, `transition_render`, ffmpeg preview (`plan_preview.py`) | no common interface, no backend manifest |
| 7 | Render / review evidence | `render_match.py`, `verify_export.py`, `audio_qa.py`, `story_review.py`, `subject_qa.py` | evidence not keyed to element or backend |
| 8 | Delivery / archive | `delivery.py`, `adobe_delivery.py`, `vault*`, `archive_*`, `cleanup.py` | none for this wave |

### 3.2 Minimal new pieces (nothing else is needed)

1. `references/independence/schemas/production.schema.json` (+ `scripts/production_model.py`, stdlib validator in the style of `av_timeline.validate`): top-level `{version, fps, size[], formats[], sources[], timeline_ref, events_ref, art_direction_ref, elements[], deliveries[]}`. `elements[]` generalises plan items. Do not rewrite the plan: wrap it, and add `version` and `app_hints` to the plan, moving `keyframes/look/lumetri` under `app_hints.premiere`.
2. `backend.manifest.schema.json` + one manifest per backend (`references/independence/backends/<id>.json`), read by `studio.py` as additional registry entries (reuse `STATUSES` mechanics; extend, do not fork).
3. `scripts/backend_plan.py` (resolver): for each element, chooses a backend from `recipes.json routes` and the manifests, writes `realisation` records, and refuses unsupported ops with a reason (the `creative_recipes.py find` pattern: "a recipe needing media you do not have is not offered").
4. Thin adapter protocol: `capabilities() -> manifest`, `plan(element) -> ops | Unsupported(reason)`, `build(production, out) -> artifacts + readback`, `verify(artifact) -> evidence`. First adapters are wrappers around existing code: `premiere-native` (native_build), `fcpxml-export` (edit_build), `kit-swift`, `web`, `ffmpeg-composite`. OTIO export is a later optional adapter.
5. Evidence key: `evidence[].element_id + backend + artifact_sha256`, so `story_review.py` observations and `render_match.py` results attach per element.

### 3.3 Backend capability manifest (schema sketch)

```json
{"schema": "splice87.backend/1", "id": "kit-swift", "kind": "creative-engine|editor|compositor|audio|exporter",
 "version_probe": "motion_kit.py check", "platforms": ["macos-arm64"],
 "deps": [{"name": "swift", "required": true, "licence": "Apache-2.0", "bundled": false}],
 "ops": {"supported": ["title", "lower-third", "map.route", "photo.collage"],
         "unsupported": [{"op": "text.native-editable", "reason": "rendered movie; JSON source is editable"}]},
 "output": {"formats": ["png-seq", "prores4444-alpha", "cues.json"], "editability": "rendered-overlay"},
 "manual_interventions": [{"op": "tracked-mask", "who": "editor", "doc": "capability-matrix.md"}],
 "validation": {"status": "render-validated", "evidence": ["tests/test_motion_render.py"], "date": "2026-12-05"},
 "resources": {"cpu": "1 core", "ram_mb": 1500, "gpu": "none", "disk_per_min_mb": 800, "concurrency": 1,
               "needs_network": false, "needs_app_lease": null},
 "portability": {"requires_app": false, "os": ["macos"], "reproducible": "seeded, same sha256 (U: verify)"},
 "licence_flags": ["none"]}
```

**Validation status vocabulary** (ordered; each needs evidence of exactly that kind, map to existing `status`):

| Status | Meaning | Maps from existing |
|---|---|---|
| researched | read about, nothing run | `reference` |
| implemented | code exists, not exercised | `planned`/`experimental` |
| synthetic-tested | passes tests on generated fixtures | recipes "K" / `working` |
| render-validated | produced pixels/audio, measured independently (`render_match`, `verify_export`) | "G" evidence |
| native-tested | opened, read back and edited in the real app (disposable project) | capability-matrix D under P |
| production-proven | used in a delivered film, reviewed | `verified` |

Rule: a status may be claimed only with an evidence path; never skip upward. Adobe AE rendering today is `implemented`
(V: `docs/architecture.md`: "experimental until a native render is observed"); `web` is render-validated (V:
README table "rendered on this Mac"); `kit-swift` is render-validated with no production proof (V recipes "K").

### 3.4 Native editable vs externally rendered overlay, per element

Each `elements[]` entry has `realisation`:

```json
{"id": "title-03", "op": "title", "backend": "kit-swift", "editability": "rendered-overlay",
 "editable_source": {"path": "graphics/title-03.json", "engine": "kit-swift", "sha256": "..."},
 "native_equivalent": {"backend": "after-effects", "status": "implemented"},
 "artifact": {"path": "...mov", "sha256": "...", "alpha": true}, "cues": "...cues.json"}
```

`editability` values: `native` (cuts, transforms, volume keyframes in an editor), `native-parametric` (a text layer or
MOGRT whose parameters stay live), `rendered-overlay` (alpha movie; editable only via the retained source JSON), `baked`
(flattened, no source). This mirrors the repo's existing wording ("Rendered type/graphic movies are editable through
their retained JSON/source assets, not as native text", `capability-matrix.md`) and the Studio `editable_source`
field. Cleanup must count `editable_source` as required (as `roadmap.md` already says).

## 4. Benchmark 001: "Eight Minutes to the Coast" (about 45 s)

Purpose: one reproducible film run through every backend combination, scored on the same evidence. No private footage.

### 4.1 Source set and legal route

| Class | Source | How obtained | Licence record |
|---|---|---|---|
| Four characters | procedural figures (flat vector portraits, 4 colour identities) | generated by a script (Pillow-free: Swift/CoreGraphics or Blender); seeded | original, CC0 dedication by the repo owner |
| Map | Natural Earth 10m/50m, already fetched (`geodata.py fetch --verify`) | public domain | `ATTRIBUTION` string, SHA-256 in manifest |
| Real places | candidate route **Lisbon -> Sintra -> Cabo da Roca** (all in Portugal; short, famous, in 10m populated places or checked by name) | coordinates from `geodata.py place`, cross-checked against a second public source (Wikidata or OSM) at build time; distances computed by haversine in the manifest, never typed. U: chosen places must be confirmed present in the data | per-fact source+date in a `facts.json` |
| Action footage (15-23 s) | synthetic: ffmpeg `testsrc2`/`mandelbrot`/`life` is too abstract; use a Blender-rendered moving-subject scene (a figure running through a tiled street, scripted camera whip) plus a procedural wide landscape strip for the 9:16 reframing test | `blender -b -P gen_action.py` with pinned version and seed (C feasibility); fallback pure ffmpeg `drawbox` subject on a `gradients` ground | original; generator committed |
| Photos (collage) | 6-8 stills: Blender/ffmpeg-rendered and **Wikimedia Commons CC0/PD** images chosen by file page (each licence URL and author stored) | manual selection, fetched once, hashed | per-file licence record. Avoid Pexels/Pixabay/Unsplash for a *redistributed* benchmark: their licences are bespoke, not CC0 (C) |
| Video clips for collage | 2-3 short Blender renders; optional NASA or Internet Archive public-domain clips with page-level check (C: confirm per item) | | per-file record |
| Music | synthesized by Python/ffmpeg (`sine`, simple chord stems, 100 BPM, 4/4, 45 s) so `music_analysis.py` sees real beats | script | original |
| SFX | `sfx_synth.py build --seed 7` | | "original, generated by SPLICE 87" (V) |
| Voice | none (text only), or `say`-free: no TTS asset shipped | | |

`benchmarks/001/` holds generators, `sources.lock.json` (sha256, licence, URL, tool versions) and nothing large; media
is regenerated, never committed. Each generator is deterministic (seed in the lock); a rerun must match hashes for
procedural assets and frame-count for engine renders (pixel hashes only on software raster, per web-backend.md).

### 4.2 Story brief

Four friends (Ana, Beto, Chen, Dara) leave the city for the westernmost point of the continent. Spine: **leave ->
travel -> chase the sunset -> remember -> arrive**. Motif: a red scarf (graphic match opener -> closer). Tone
"energetic, warm"; style choice recorded in `art-direction.json` (e.g. `swiss-motion` base, `vintage-collage` facets
for the collage, `map-explainer` treatment).

### 4.3 Shot list (both 16:9 1920x1080 and an independently composed 9:16 1080x1920, 30 fps)

| Time | Section | Content | Engine candidates | Hard check |
|---|---|---|---|---|
| 00-08 | four character intros, 2 s each | figure + name lower third, kinetic typography, hit on beat 1/5/9/13 | kit-swift, web (Swiss type), Remotion/Motion Canvas optional | graphic-in within 1 frame of beat; reading time met (`story_review qa`) |
| 08-15 | map | Lisbon -> Sintra -> Cabo da Roca route draw, labels, distance counter, attribution burned in | kit-swift `map.route`, maplibre-web | coordinates equal `facts.json`; attribution visible >= 1.0 s; route honesty flags (V manifest) |
| 15-23 | action with reframing | 8 s run/street chase, 3 cuts on motion | edit_build + `reframe.py` + `frame_track.py` | subject inside crop in 9:16 (`render_match` + `subject_qa`) |
| 23-31 | collage | 5 stills + 2 clips: scrapbook, polaroid-row, footage-in-frame | kit `photo_stack`, layouts | no card covers an earlier focus box (kit test); lifecycle variety audit |
| 31-39 | transitions, masks, match cuts | 4 joins: scarf graphic match, whip pan, mask reveal, luma/shape match | `transition_select/render`, Blender depth-parallax for one | cut-frame accuracy; measured features justify each join |
| 39-45 | closing | sunset wide, scarf callback, end card, tail silence | kit, ffmpeg | callback frame similarity; last frame hold; no black beyond 0.5 s |

Vertical edition is **recomposed** (own crops, own type sizes, own map framing), not scaled: its plan has its own
element list; shared elements keep ids with a `format` axis.

### 4.4 Delivery and measurement protocol

1. Run per backend combination: **A** Premiere-native + kit overlays (today's baseline); **B** independent only (ffmpeg + kit + web, no editor); **C** B plus one engine swap (Blender parallax or MapLibre). Same `production.json`.
2. Deliver H.264 (and ProRes 422 master), 16:9 and 9:16, bt709, -16.5/-16 LUFS targets, TP <= -2 dBTP (`verify_export.py` presets, V).
3. Machine measurements, recorded in `evidence/` with the master sha256: `verify_export.py` (size, fps, duration, colour, black, loudness); `audio_qa.py` (passage loudness, clipping); `render_match.py` (shot-to-source correlation, edges); `av_timeline.py verify` (sfx onsets within 20 ms); `story_review.py qa` (text safe area, reading time); wall time, peak RAM and disk via `resource_ledger.py`.
4. Human/independent review: `story_review.py review-init` record bound to master sha256, reviewer not the builder.
5. Reproducibility: second run on the same machine, compare plan hash, event timeline, frame count, audio duration, procedural-asset hashes.

### 4.5 Scoring criteria and their evidence

| Criterion | Evidence |
|---|---|
| Correctness of timing and sync | `render_match`, `av_timeline verify`, frame-accurate cut report |
| Creative variety / non-template look | `motion_lifecycle variety`, `creative_recipes --used` list, review observation |
| Map factuality | `facts.json` vs `geodata.py` and second source; attribution frame capture |
| Reframing quality (9:16) | `subject_qa`, per-shot subject-in-frame ratio from `frame_track` |
| Audio quality | `audio_qa` gate, LUFS/TP numbers, no clipping, dialogue-duck check |
| Editability retained | count of elements by `editability`; round-trip: edit one title in `editable_source`, rebuild, only that artifact hash changes |
| Backend interchangeability | same `production.json` builds with A, B, C; diff report lists per-element differences and manual interventions |
| Reproducibility | step 5; `sources.lock.json` matches |
| Licence cleanliness | every asset has a lock record; no flagged engine bundled (Remotion, Blender scripts) |
| Cost | wall time, RAM, disk per backend |

## 5. Risks, unknowns, sequencing

- **U**: Motion Canvas headless path, MapLibre under the network-blocked sandbox, Blender bpy GPL boundary, OTIO licence text and kdenlive adapter, Remotion status for a distributed MIT skill. Each needs a one-day spike before it becomes a manifest `implemented` entry.
- Premiere remains the only native-tested editor (V). Other editors enter as `fcpxml-export` -> `researched` until opened in the real app.
- `native_build.py` is 2314 lines of Premiere-specific logic: wrap it, do not split it, in wave 1.
- Suggested order: (1) schemas + validator wrapping current plan, (2) manifests for the five existing backends with honest statuses, (3) `backend_plan.py` resolver in dry-run, (4) benchmark generators, (5) run A and B, (6) spikes for engines.

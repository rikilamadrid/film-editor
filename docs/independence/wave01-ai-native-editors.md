# Wave 01 - AI-native editors: OpenChatCut and FableCut

Date: 2026-12-05. Method: shallow clones in `/Volumes/WORKPRINT87/04 - Production Scratch/SPLICE87 Independence/upstream/{openchatcut,fablecut}` (nothing installed or run), plus `gh api` and Remotion's pricing page.
Tags: [V] verified in source/docs (path cited), [C] claimed by README/marketing, [U] unknown.

## Comparison

| | OpenChatCut | FableCut |
|---|---|---|
| Licence | AGPL-3.0-or-later [V] `LICENSE`, `package.json` | MIT [V] `LICENSE` |
| Stars / age | ~3.5k, created 2026-07-15 [V gh] | ~0.84k, created 2026-07-06 [V gh] |
| Commits last 90 d | ~364 [V gh] | ~249 [V gh] |
| Contributors / open issues | 30 / 26 | 12 / 7 |
| Stack | TS, React 19, Remotion 4, Electron, SQLite store | Plain JS, zero npm deps, Node >=22, browser UI, ffmpeg |
| Project store | SQLite (`server/storage/sqlite-store.ts`), opaque; ProjectDoc v3 | Plain `project.json` + `media/` [V] |
| Write whole project directly | No documented import. Only tool ops (`occ edit --ops @file.json`), batched in one atomic draft | Yes: write `project.json`, bump `revision`; UI hot-reloads [V `CLAUDE.md` L4, L220] |
| Agent interface | MCP (HTTP), Agent Skill, `occ` CLI | MCP (stdio, 28 tools), REST, direct file edit, `llms.txt` |
| Headless render | Yes: `occ render` (Remotion, no GUI) [V `cli/commands/render.ts`] | Only via headless Chrome/Edge started by the server [V `export-jobs.js`]; no pure CLI |
| Masks / mattes / blend | Not seen in ProjectDoc types; GLSL fx incl. circle-mask [V]; mattes [U] | Masks (bezier, keyframed), track mattes, blend [V `CLAUDE.md` L413-414, README] |
| Motion paths, text on path, SVG anim | Motion-graphic clips from code (`code?: string`, `clipTypes.ts` L145), `svg` kind [V]; motion path [U] | Motion path, text on path, CSS-keyframed SVG rendered frame-accurately [V README L253, L327] |
| Tracking / reframe | `src/tracking`, `src/reframe` dirs [V] | Motion tracking, `fablecut_reframe` [V README] |
| Audio ducking | `duckDepthDb`, anchor/follower tracks [V `trackTypes.ts`] | `fablecut_auto_duck`, mixer, buses, fx [V] |
| Verdict | **SURVIVE (conditional)** | **SURVIVE (primary candidate)** |

## OpenChatCut

1. Licence and costs. Code is AGPL-3.0-or-later [V]. A closed "OpenChatCut Pro" desktop edition exists [C README header]. Official plugins are MIT; community plugins carry their own licence [C README L246]. Depends on Remotion [V `package.json`: `@remotion/*` 4.0.542], the core of preview and render. Remotion Free licence covers individuals and companies up to 3 people, unlimited commercial use; larger teams need paid Company licence, $25/seat/month or $0.01/render with a $100/month minimum [V remotion.dev/docs/license/pricing.md]. A solo creator qualifies. AGPL only bites if the app is exposed as a network service to others; personal local use is fine. Paid AI is optional: BYOK providers, Fal.ai generation, AssemblyAI; local whisper.cpp ASR and MediaPipe are bundled [C README L317, L385, L578]. The core timeline, local projects and manual edit need no cloud [C].
2. Project format. `ProjectDoc {version:3, assets[], mediaFolders[], timelines[], activeTimelineId, designStyle?}` [V `src/editor/projectTypes.ts`]. A Timeline has `fps,width,height,items[],trackOrder,tracks{},transitions[],markers[],captions,linkGroups,multicamGroups` [V `timelineTypes.ts`]. Item kinds: `motion-graphic|audio|video|image|text|gif|svg|solid|sequence` [V `clipTypes.ts` L142]. Keyframes on x,y,scale,scaleX/Y,rotation,opacity,borderRadius,volume with easing incl. bezier [V L76-89]. Transitions: 17+ GLSL types plus custom-shader and audio cross-fade [V `transitionTypes.ts`]. Effects `ClipEffect{assetId,overrides}` [V]. The schema is rich, but it is stored in SQLite and the version is explicitly "will continue to evolve" [C README]. `occ project show --doc` can export the doc; no write-doc command exists [V `cli/main.ts` usage]. Complete project in one go: only via `occ edit --ops @file.json --apply` (a list of tool calls in one session, one undo step) or `occ tools call`. That is batch, not file-first. Number of tool names on disk: ~20 manage_/edit_/add_ families plus import_assets/import_folder [V].
3. Agent integration. MCP Streamable HTTP at `localhost:5199/api/external-mcp/mcp`, token-protected [V `server/mcp-token.ts`]; `npx skills add 0xsline/OpenChatCut` installs one router Skill plus 26 in-app skills [C README L400]. MCP flow: `begin_edit_session` -> edits on draft -> `review_edit_session`; the MCP bridge needs the app running, `occ` works offline [V `cli/main.ts` header]. Local only; export/generation tools are not exposed in sessions [C]. Local media import by path (`browse_local_media`, `import_assets`) exists for the desktop app; browser sessions need `AGENT_IMPORT_ROOTS` [C].
4. Rendering. Remotion server-side render with bundled headless Chromium, FFmpeg, VideoToolbox H.264 on macOS, ProRes/VP8/WAV codecs; `occ render --out f.mp4 --resolution 1080p` with no app, browser or MCP [V `cli/commands/render.ts`]. Also FCPXML and Jianying export [V]. This is the strongest headless story of the two.
5. Creative capability. Keyframes, GLSL transitions and effects, captions, motion graphics from code (arbitrary React/Remotion, so animated SVG and typography are plausible), multicam, colour grade scopes, beat detection, tracking and reframe dirs [V directories]. Masks, track mattes, blend modes and motion paths: not found in `clipTypes.ts` (only FlexCrop and `circle-mask.frag`) [V grep]; treat as [U]/absent. Photo compositions: image kind + keyframes + `sequence` nesting [V types].
6. Maturity. 3.5k stars, ~364 commits/90 d, 30 contributors, 26 open issues [V gh]. Enormous `verify` suite (hundreds of `*.verify.ts`, `package.json` `test:serial`) [V]. macOS: Electron installers on Releases, VideoToolbox tuning doc (`MACOS-RENDER-TUNING.md`) [V]. Footprint: Node 24, npm install of a very large dependency tree, Chromium, whisper, MediaPipe models; Docker option [C].
7. Blockers. (a) No file-first project writing: SQLite store and a schema declared unstable; building a 1000-clip project means a large `--ops` batch of tool calls, closer to today's Premiere pain, though in one atomic local session. (b) No masks/mattes/blend [U]. (c) Remotion licence changes. (d) Rapid churn (364 commits/90 d) means breakage between versions. Verdict: SURVIVE only as backup, because `occ` render + `occ edit` give offline batch control. Test whether `--ops` handles several hundred ops fast and whether tool-op vocabulary covers keyframes/transitions/effects/text.

## FableCut

1. Licence and costs. MIT [V `LICENSE`]. Zero npm dependencies [V `package.json`]. Requires system ffmpeg and a Chromium-family browser (Chrome/Edge) [V `export-jobs.js` L21; README]. No Remotion. Optional online services: Openverse/Freesound music and SFX search [C README L169]; transcription path `fablecut_transcribe` [U which engine; check]. No paid AI required: the agent is the user's own Claude/MCP client. No commercial restriction seen. Author is a single account (`ronak-create`), young project.
2. Project format. Documented in `CLAUDE.md` section "project.json schema" (L299+, 3026-line manual; docs also at fablecut.space/docs, `docs/llms.txt`). Shape: `{name,width,height,fps,revision,panSchema,tracks[],buses[],master,media[{id,kind,src,duration,...}],clips[{id,mediaId,kind,track,start,in,duration,props,keyframes{prop:[{t,v,ease}]},fx[],transitionIn/Out,parent,linkGroup}],comps[],sequences[],markers[],outputs[],delivery,exportFrame}`. Clip kinds: video, audio, image, svg, text, adjust, shape, null, comp [V]. An external program can write the complete file then bump `revision`; "Direct file editing of project.json works too and is equivalent" to MCP [V CLAUDE.md L163]. Also `fablecut_set_project` (whole doc) and `fablecut_patch_project` (ops, refuses locked clips) with `revision` guard [V `mcp-server.js` tool list]. UI hot-reloads in ~150 ms via SSE [C]. Media paths must be under `./media` or `./library`, never raw URLs [V schema comment], so import needs copy/symlink or `fablecut_import_media`.
3. Agent integration. MCP stdio (`fablecut mcp`, 28 `fablecut_*` tools incl. get/set/patch_project, import_media, export, frame, scopes, silence, beats, reframe, highlights, auto_duck, captions, transcribe, versions, workflows, docs) [V `mcp-server.js`, `cli.js`]; REST API; direct file. Local server on `localhost:7777` [V `cli.js`]. `fablecut_frame` renders a still the model can look at (visual self-check) [V README L349].
4. Rendering. Fast export: a browser renders every frame (canvas) plus offline audio mix, ffmpeg encodes; WebCodecs variant; batch multi-output; queue [V README L376-390]. Headless: `fablecut_export` runs "in a headless Chrome/Edge the server starts" and returns the file path [V README L389, `export-jobs.js`]. So headless = no GUI window, but it needs the server + Chrome, no single-command CLI render. Deterministic frame-accurate for SVG [C]. Speed on a 1080p multi-minute film [U].
5. Creative capability (CLAUDE.md/README). Keyframes with easing and motion-path handles; masks (rect/ellipse/bezier, add/subtract, feather, keyframed); track mattes and blend modes (CLAUDE.md L413-414, "Track mattes and blending"); shape layers with trim paths, null objects, parenting; text on path, motion blur; CSS-@keyframes SVG frame-accurate; compositions (nested); 33 animation presets, templates; motion tracking and subject-following reframe; transitions (fade, slide-*, more in schema); full audio mixer (buses, fx chains, LUFS normalise, auto-duck, effect automation); colour scopes. Largest verified overlap with the SPLICE 87 needs of the two candidates. Quality of each (e.g. typography polish, tracking robustness) [U] until rendered.
6. Maturity. 844 stars, created 2026-07-06, ~249 commits in 90 d, 12 contributors, 7 open issues [V gh]. 63 test files under `test/` (`node --test`) [V]. Version 1.23.1. Platform: Node + browser, macOS fine; ffmpeg required. Footprint tiny (~40k lines JS, no install step beyond Node and ffmpeg). Fast churn, one-maintainer risk.
7. Blockers. (a) Render depends on the browser canvas: speed, memory on long 4K timelines, and codec/ProRes limits [U]. (b) Browser-side limits on very large media; proxies exist. (c) Not a mature NLE; typography/fonts limited to bundled `library/fonts` [V package files]. (d) Bus factor. None fatal. Verdict: SURVIVE to Wave 02 as primary candidate: only candidate where an external program writes a complete multitrack project as a plain file.

## Wave 02 test plan

Common: clone stays read-only; run each tool in a throw-away dir on the scratch volume, with 6 tiny test media (2 video with audio, 1 music, 2 stills, 1 SVG). Permission needed to install/run Node deps (OpenChatCut) and ffmpeg/Chrome presence.

FableCut (primary):
1. `node server.js` from clone (no npm install) with `FABLECUT_DATA_DIR=<scratch>`; confirm ffmpeg and Chrome found via `fablecut_status` or `/api`.
2. Copy test media into `<scratch>/media/`; generate `project.json` with a script: 3 video tracks, 3 audio tracks, 1 bus; clips of video, image, svg (animated), text; keyframes (scale, opacity, x/y with motion path); one mask; one matte; a blend mode; transitionIn/Out; audio fx; `revision` bumped.
3. Open `localhost:7777`: verify the timeline shows every clip, editable by hand (drag, trim); no schema error / doc-guard rejection (`doc-guard.js`).
4. Make a hand edit in the UI, then confirm `project.json` on disk updated and `revision` increased (save).
5. Stop and restart the server, reopen: project identical.
6. `fablecut_export` (or REST) with `where:"headless"`: time the render, ffprobe the output (resolution, fps, audio loudness, A/V sync), check frames with `fablecut_frame` against the render.
7. Stress: ~300 clips, 4 minutes 1080p: render time, memory, failures.

OpenChatCut (backup, only after FableCut result):
1. `npm install` in scratch copy (needs approval), `occ project new`, `occ where` to find the data dir.
2. Write one `ops.json` with import_assets, add clips, keyframes, transitions, effects, text; `occ edit --ops @ops.json --apply`; time it.
3. Open the app (`npm run dev`), verify editability; reopen after restart; `occ render --out test.mp4`.
4. Probe for masks/mattes/blend in tool schemas (`occ tools ls --json`).

Pass bar: step 2-3 succeed without per-clip calls, step 6 render matches the preview, and a full multitrack project is generated from a single script.

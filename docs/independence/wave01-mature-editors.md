# Wave 01 - Mature editors (Specialist 02): DaVinci Resolve Free, Kdenlive + MLT

Date: 2026-12-05. Feasibility research only; nothing installed or run. Upstream repos shallow-cloned (read-only) to
`/Volumes/WORKPRINT87/04 - Production Scratch/SPLICE87 Independence/upstream/<owner>_<repo>` (and `mlt`).
Tags: VERIFIED = read in source/primary page by me; CLAIMED = stated by a secondary source or a README, not reproduced; UNKNOWN.
Note: that volume writes AppleDouble `._*` files that corrupt git pack indexes; I deleted `._pack*` inside the clones only.

## 1. Comparison

| | Resolve Free 21.x | Kdenlive 26.08 + MLT 7.4x |
|---|---|---|
| Programmatic project construction | No official route in Free (see 2) | Yes: project is plain XML text |
| Headless render | No (needs app + Studio API, or GUI Deliver) | Yes: `melt project.mlt` / `melt -consumer avformat` |
| Edit-after-generation in a GUI | Yes, via FCPXML/OTIO import (manual menu step) | Yes, if the Kdenlive XML properties are right |
| Licence for SPLICE 87 (MIT, generate+call only) | Proprietary freeware; we only import files by hand | GPL/LGPL, no linking: no obligation on our MIT code |
| Cost | 0 | 0 |
| Apple Silicon | native | arm64 dmg (Kdenlive); Homebrew bottle for MLT |
| Verdict | ELIMINATE as automation backbone; interchange-target only | SURVIVE |

## 2. DaVinci Resolve Free

Version. Product page lists "DaVinci Resolve Studio 21", Studio USD 295 (VERIFIED, blackmagicdesign.com/products/davinciresolve/studio).
Community reports builds 21.1.x (21.1 released 2026-09-08, CLAIMED via CG Channel/DigitalProduction headlines; CG Channel page returned 403) and 21.2.0 Free tested by emircbngl README (CLAIMED).

Official scripting status in Free (the decisive finding):
- Pre-21.1: external scripting (`DaVinciResolveScript`, `scriptapp("Resolve")` from outside) was already Studio-only; the in-app Workspace > Scripts menu ran Python/Lua in Free. CLAIMED (Blackmagic forum 2018/2020 threads, samuelgursky README "Blackmagic gates external scripting to Studio", which tested free 21.0.3.7 in-app bridge).
- Resolve 21.1: "We have moved the ability to script in Python to the Studio version." (VERIFIED quote as reproduced by Puget Systems, pugetsystems.com/?p=49790, 2026-09-10; I could not read the Blackmagic release notes themselves, so primary text = CLAIMED). 21.1 notes also: "Advanced scripting now requires DaVinci Resolve Studio" and the manual marks "External scripting using" and Workflow Integrations "Studio only" (CLAIMED via davinciresolveclub.com).
- Free 21.1+ residue: Lua console and Lua files in Workspace > Scripts still exist; Python gone (CLAIMED, multiple user reports compiled at davinciresolveclub.com). Whether Lua can reach the `resolve` object is CONTRADICTED: kingjamesch and emircbngl say yes (Console; emircbngl: 21.1.2+ menu-script Lua loses file access, so only typed Console Lua works, via macOS Accessibility UI typing), Aedelon says no (Lua sandbox "cannot reach the Resolve API", tested free 21.1.2). Net: UNSTABLE and shrinking with each point release.
- Official MCP: YES, but Studio only. Resolve Studio 21.1 ships a built-in MCP server (File > Setup AI Assistants; Claude Desktop, Claude Code, ChatGPT Codex; exposes essentially `run_script_unsafe`, per Aedelon README). CLAIMED via digitalproduction.com 2026-09-08, ymcinema 2026-09-17, emircbngl, Aedelon. Not available in Free.

Interchange (what Free can import; File > Import > Timeline is a GUI action, not gated):
- FCPXML (1.x), EDL (CMX3600), OTIO, AAF, DRT/DRP (Resolve-native; DRP is a project archive, undocumented, not safe to generate). Import of FCPXML/EDL into Free on 21.2.0 measured by emircbngl (CLAIMED, 198-clip cut). Fidelity: cuts, track layout, speed, basic transforms/opacity survive; titles, third-party effects and transitions are lossy (CLAIMED, general knowledge; UNKNOWN for our content, must test).
- Fusion `.comp`/`.setting` are Lua-table text and can be written by a program; loading on the Fusion page or dropping onto a clip is GUI-driven. Fusion page exists in Free; Studio adds some tools/Neural features. UNKNOWN whether import works headlessly (it does not without scripting).
- So a timeline CAN be built by generating FCPXML/OTIO, but a human must click Import, then Deliver. No sanctioned headless render, no sanctioned automation.

Automation verdict for Free: ELIMINATE as an agent-driven editor. Residual legitimate use: SPLICE 87 emits FCPXML/OTIO/EDL and the user opens it in Resolve for finishing/grade (one manual import). Do NOT build on the Lua-console or Accessibility-typing paths: they depend on behaviour Blackmagic removed in 21.1 and keeps narrowing.

## 3. What Studio would unlock (report only; we never purchase)

| Capability | Free | Studio (USD 295, one-time) | Relevance |
|---|---|---|---|
| External scripting (Python/Lua, `fuscript`, remote API) | no | yes (VERIFIED product page) | Key: enables 1 script = whole project |
| Built-in MCP server | no | yes (CLAIMED) | Replaces Premiere MCP |
| Headless/remote render | no | scripting-triggered render queue; no true headless CLI (UNKNOWN) | Needs GUI app running |
| Max res / fps | UHD / 60 fps | 32K / 120 fps (VERIFIED) | Free is enough for films |
| H.264/H.265 GPU encode+decode, 10-bit pro codecs | limited (CLAIMED: no HW H.265 in Free) | yes (VERIFIED) | Big on Apple Silicon: Free H.265 playback/export weak |
| Neural Engine (Magic Mask, face recog, voice isolation, music remixer, dialogue separator) | no/limited | yes (VERIFIED list) | Nice-to-have |
| Fusion extras, Resolve FX (45+, UltraNR, SuperScale) | basic | yes (VERIFIED) | Optional |
| Fairlight | core in Free | + immersive/Atmos, AI audio (VERIFIED) | Optional |

## 4. Community MCP bridges (source inspected, not run)

| Repo | Licence | Connects via | Last commit | Tested Resolve | Notes / decision |
|---|---|---|---|---|---|
| samuelgursky/davinci-resolve-mcp | MIT | Official external scripting API (Studio); in-app Python bridge for Free <=21.0.x | 2026-12-04 (v5.7.16) | Studio 19.1.3, 20.3.2, 21.0.2; Free 21.0.3/21.0.4 via bridge. Free 21.1: "unconfirmed" | Active, most complete (361 methods). Needs Studio. Studio-only on current Resolve. |
| kingjamesch/davinci-resolve-mcp | MIT | In-app Lua bridge + external Python MCP; 33 tools + `run_lua` | 2026-10-31 | 21.1.2 free or Studio (claimed) | Contradicted by Aedelon on Lua sandbox; fragile. Not relied on. |
| emircbngl/davinci-resolve-mcp-free | MIT | Studio API, Lua bridge (<=21.1.1), Console typed via macOS Accessibility (21.1.2+), FCPXML, UI automation | 2026-11-24 | 20.3 Free, 21.2.0 Free (self-reported) | No licence/activation circumvention found (grep + README); uses only Blackmagic's own Console. Legit but fragile; Accessibility-UI typing. Not a foundation. |
| EddieRivers/davinci-resolve-mcp-free | MIT (fork of hiteshK03) | In-app Python bridge, loopback | 2026-07-02 | Resolve 18+ (claimed), predates 21.1 | Python bridge dead on Free 21.1. ELIMINATED as obsolete (not for circumvention). |
| legionsound/open-fusion-mcp | MIT | External scripting API (Studio) to Fusion page | 2026-10-01 (v0.2.0) | Studio 21.1.0.14, Apple Silicon | Studio only; "free edition does not allow external scripting". Fusion-comp focused; useful reference if Studio ever bought. |
| Aedelon/davinci-mcp | Apache-2.0 | External scripting API (Studio 21.1+); optional bridge for free 21.0.x | 2026-11-25 | Studio 21.1; free >=21.1 explicitly unsupported | Candid README; confirms Free 21.1+ dead. Studio only. |

EXCLUDED for circumvention: none found. All use Blackmagic's own interfaces; none patch Resolve, spoof Studio, or bypass activation.
Caveat: none of them make Free a supported automation target; all of them survive only on Studio.

## 5. Kdenlive + MLT

Versions: Kdenlive 26.08.3 (2026-11-07; VERIFIED listing, kdenlive.org/categories/release; macOS arm64 dmg `kdenlive-26.08.3-arm64.dmg` present at mirrors.mit.edu/kde/stable/kdenlive/26.08/macOS/, VERIFIED listing; 26.08.2 dmg = 144 MB, VERIFIED Content-Length). MLT master 7.43.0 (VERIFIED, CMakeLists.txt, commit 2026-11-27); Homebrew `mlt` stable 7.42.0, bottles arm64_tahoe/sequoia, includes `melt`, deps ffmpeg/qtbase/opencv/frei0r (VERIFIED, formulae.brew.sh API; install footprint likely 1-2 GB with deps, UNKNOWN exact).

Licences:
- MLT core: LGPL-2.1 (VERIFIED, `COPYING`, README "LGPL multimedia framework"; Homebrew lists LGPL-2.1-only). Some modules are GPL (`src/modules/plusgpl`, `qt/gpl`; VERIFIED dirs). Kdenlive itself: GPL (CLAIMED, v2+/v3; confirm in Wave 02).
- SPLICE 87 only writes text files and spawns `melt`/`kdenlive` as separate processes: no linking, no derivative work, so MIT is unaffected. Do not vendor MLT/Kdenlive code or bundle binaries in the repo; if ever redistributed, GPL source offer applies. Our docs may cite them freely.

Project format:
- Plain MLT XML (VERIFIED DTD at `src/modules/xml/mlt-xml.dtd`, `consumer_xml.c`): `<profile>`, `<producer>`, `<playlist>` (tracks, with `<entry in out>` and `<blank>`), `<tractor>`/`<multitrack>`, `<transition>`, `<filter>`. `melt` plays and renders this directly. VERIFIED.
- A `.kdenlive` file is MLT XML plus `kdenlive:*` properties and a `main_bin` playlist; recent versions also wrap sequences in tractors with `kdenlive:uuid`/`kdenlive:docproperties.*` (including `version`, `kdenliveversion`, `uuid`). CLAIMED from knowledge of the format; I did not find a spec. UNKNOWN: the minimal property set for a project that opens clean and editable in 26.08. This is the Wave 02 core question. Strategy: save a small project from Kdenlive, diff, then generate by template.
- Kdenlive 25.04 rewrote OTIO import/export in C++ (CLAIMED, ubuntuhandbook.org); effects/transitions/metadata do not round-trip (CLAIMED, KDE forum/bugs 503692). Do not rely on OTIO as the route into Kdenlive; direct XML is better.

Feature coverage (MLT source, VERIFIED unless noted):
- Compositing: `qtblend` transition+filter (`transition_qtblend.cpp`, keyframable geometry/rotation/opacity), `composite` and `affine` in core; `luma`, `mix` transitions. Titles: `kdenlivetitle` producer (`producer_kdenlivetitle.c`, Qt, XML title content), plus `qtext` and `typewriter`. Subtitles: `plus/filter_subtitle`. Masks: `mask_start/apply`, `rotoscoping` (GPL), opencv tracker.
- Keyframes: pervasive in `.yml` metadata; MLT animation string syntax `frame=value;frame~=value` with interpolation (discrete/linear/smooth). 
- Audio: `volume`, `panner`, `mono`, `mix` transition, `swresample`/`avformat` (LADSPA, rnnoise module present) for ducking, EQ, loudness. Speed: `timewarp` producer (`avformat`/`plus`, CLAIMED name) and kdenlive `framebuffer` (VERIFIED `producer_framebuffer.c`); time remap in newer MLT (UNKNOWN location).
- Headless caveat: Qt-based titles/qtblend need Qt platform plugin; `QT_QPA_PLATFORM=offscreen` normally works (CLAIMED), test on macOS. Fonts and LUT/colour handling (no true colour management like Resolve) are weaker; HDR phone footage tone mapping is UNKNOWN.

Apple Silicon: Kdenlive arm64 dmg is native; MLT bottle is arm64. 24 GB RAM is ample for 1080p/4K proxy edits.

## 6. Verdicts for Wave 02

- Resolve Free (automation): ELIMINATE. Reasons: Python scripting removed from Free in 21.1 (Puget quote), official MCP is Studio-only, community Lua/Console workarounds contradict each other and depend on a closing gap.
- Resolve as FCPXML/OTIO/EDL import target: KEEP as secondary, zero-cost export format (optional human finishing). Needs only a one-time manual import test.
- Kdenlive/MLT: SURVIVE (primary). Scriptable by file generation, headless via `melt`, LGPL/GPL-safe for an MIT generator, native on Apple Silicon.
- Bridges: all Studio-dependent or obsolete for Free; none excluded for circumvention; none adopted.

Biggest risks: (1) minimal valid `.kdenlive` property set is undocumented and version-sensitive; (2) Qt titles/qtblend headless on macOS; (3) colour/HDR fidelity and codecs (H.265 10-bit phone footage) via MLT/ffmpeg; (4) Kdenlive 26.08 vs bottled MLT 7.42 version drift (melt render vs Kdenlive render differ); (5) Resolve scripting policy could move again, so never depend on it.

## 7. Wave 02 minimal test plan (Kdenlive + MLT)

Install (needs user approval; free): `brew install mlt` (melt 7.42, large dependency set ~1-2 GB, UNKNOWN) and Kdenlive 26.08.3 arm64 dmg (~145 MB download, ~500 MB-1 GB installed). Alternative: use the MLT bundled inside Kdenlive.app (`Contents/MacOS/melt`, CLAIMED) to avoid version drift and skip brew.
Steps:
1. Fixture: 3 short clips (video, audio, one phone HDR HEVC), 1 image, 1 music track under 20 s each.
2. Round trip seed: create a tiny project by hand in Kdenlive (2 video tracks, 2 audio, one transition, one title, one keyframed opacity, one speed change), save, copy `.kdenlive`; reduce it to a template.
3. Generator: Python script writes a `.kdenlive` from a JSON edit list (tracks, clips with in/out, qtblend keyframes, kdenlivetitle, volume/fade, speed). Validate against `mlt-xml.dtd`.
4. Run `melt project.kdenlive -consumer avformat:out.mp4 vcodec=libx264 acodec=aac` headless; verify with ffprobe and frame-grab (duration, A/V sync, title visible, keyframe motion).
5. Open the generated file in Kdenlive: all clips resolve in the bin, tracks and effects visible and editable, nudge a clip, save, reopen, re-render; diff XML.
6. Record: minimal required `kdenlive:*` properties, any warnings on open, Qt offscreen behaviour, HEVC 10-bit/HDR handling, render speed on M-series.
Pass: generated project opens without repair, edits persist through save/reopen, and `melt` render matches within 1 frame. Optional 20-minute Resolve check: import a generated FCPXML (and OTIO) into Resolve Free by hand; note what survives.

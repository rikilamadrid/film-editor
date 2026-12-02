<p align="center">
  <img src="docs/branding/symbol.svg" width="72" height="72" alt="SPLICE 87 symbol: a spliced film fragment numbered 87">
</p>

<h1 align="center">Film Editor</h1>

<p align="center">
  Creative filmmaking intelligence for AI agents.<br>
  <sub>By Lamadrid Labs</sub>
</p>

<p align="center">
  <a href="https://github.com/rikilamadrid/film-editor/releases"><img alt="Release" src="https://img.shields.io/github/v/release/rikilamadrid/film-editor?include_prereleases&color=ECA76A&labelColor=141414"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/github/license/rikilamadrid/film-editor?color=777777&labelColor=141414"></a>
  <a href="https://github.com/rikilamadrid/film-editor/actions/workflows/validate.yml"><img alt="CI" src="https://github.com/rikilamadrid/film-editor/actions/workflows/validate.yml/badge.svg"></a>
  <a href="https://agentskills.io/specification"><img alt="Agent Skills: validated with skills-ref" src="https://img.shields.io/badge/Agent_Skills-validated-F0EDE5?labelColor=141414"></a>
</p>

Film Editor is an open-source [Agent Skill](https://agentskills.io) that gives a coding agent such as Claude Code the working knowledge of a film editor. It covers how to read footage, find the story, propose treatments, cut to music without cutting to every beat, design titles, mix sound by function and deliver files that pass QA. It also gives the agent the tools to do that work in **Adobe Premiere Pro** on your real timeline.

It is for people who make films from their own footage, such as travel films, family films, reels and short documentaries, and who want an editor who argues for each cut, not a montage generator. You stay the director. The agent proposes, explains each choice in terms of story and feeling, and waits for your approval at each gate.

What sets it apart from ordinary video automation:

- **Editorial judgement first.** A 13-stage workflow from brief to delivery, backed by references on shot grammar, pacing, structure, music editing, sound design, colour, typography and motion. Every technique has a "when not to" and a verified or unverified status.
- **Native Premiere editing, not an FFmpeg stand-in.** Through the [prmcp](https://github.com/zahediamrei/prmcp) connector the agent clones sequences, places and trims clips, keyframes and eases motion, adds captions and exports. It reads the timeline back after every change.
- **Measurement where it counts.** Local scripts catalogue footage, map music phrases, profile and gate audio loudness, and verify exports (frame size, rate, colour tags, loudness, true peak) independently of Premiere's own report.
- **Safe with your work.** Originals are read-only. It works on duplicated, versioned sequences with checkpoints and a single-editor lease, and never claims an edit or export succeeded until it has checked.

Film Editor is not a language model, a video generator or a replacement for Premiere Pro. It equips an agent you already use with filmmaking knowledge, workflows, scripts and connections to your editing software.

## What it can do today

| Area | What the agent does | Status |
|---|---|---|
| Creative direction | Brief, three treatments that differ in kind, openings and endings designed as deliverables, creative review of exports | Verified in production |
| Footage discovery | Technical catalogue with downscaled frames, contact sheets and near-duplicate groups; shot catalogue with your notes | Verified (`analyze_footage.py`) |
| Story and editing | Paper edit, rough and fine cuts, J/L-cuts, pacing passes, alternates on cloned sequences | Verified in Premiere 26.3 |
| Music-driven editing | Tempo, phrase and section maps; cutting on phrases, not every beat; music edits measured at the splice | Verified (scripts); listening stays with you |
| Motion graphics and type | Titles, chapter cards and lower thirds rendered as ProRes 4444 with alpha, eased keyframes, safe areas | Verified on macOS (Swift renderer) |
| Creative intelligence by default | Per-film creative direction and art direction, technique cards chosen by narrative job (and the ones left out), a gate before the paper edit, a style history so films don't repeat a look | New in 1.11 (`creative_direction.py`, `technique_search.py`, `references/techniques/`) |
| Maps, annotation and archive motion | Globe arrivals, route maps from Natural Earth (actual or declared symbolic), region highlights, map windows onto footage, hand-drawn annotations, document read-alongs, photo cards and stacks, in six distinct style families | New in 1.11 (`motion_kit.py`, `geodata.py`); demonstrated in a plan-rendered film; Premiere build pending |
| Designed sound for graphics | Original generated SFX placed from each graphic's cue sheet; quiet, spaced, humanised | New in 1.11 (`sfx_synth.py`, `sfx_cues.py`); measured, not heard |
| Colour | Rec.709 SDR delivery, HLG sources conformed with Premiere's SDR Conform, colour-tag checks | Verified on one production's HLG sources |
| Sound | Tracks organised by function, designed transitions, passage-by-passage loudness, audio gate | Verified (scripts and FCP XML import) |
| Platform versions | YouTube 16:9 and Reels 9:16 (native portrait footage first) | Verified; square 1:1 specified and checked by QA, not yet produced |
| People and action | Who is on screen per used window (attributes, never recognition), the director's protected corrections, subject QA for a cut, whole-shot framing and subject-aware reframes, moments found from cheers and laughter, action montages, eyeline and cutaway search | Verified in two personal productions; optional local VLM and macOS detectors |
| Plan-built cuts | Editorial intent to FCP XML (diptychs and triptychs, J-led sound, delayed picture, peak cap per shot), source ranges validated against the media, render checked shot by shot | Verified in Premiere 26.3 (`edit_build.py`, `render_match.py`) |
| Published films | Takeout ZIP import, standalone visual library, optional URL discovery and authorised acquisition, source recovery, measured assessment, three-mode plans, labelled previews and Premiere packages | Local import/catalogue tested with synthetic fixtures; URL/remaster evidence below; live Premiere remaster application pending |
| Film Vault | External-volume registration, copy-first archive/restore, checksum verification, offline dependency reports, incremental Takeout and unified catalogue | Local tools; synthetic test evidence and production-specific migration reports; Premiere reopening separate |
| Delivery | Export presets, `verify_export.py` QA, publication package (default YouTube thumbnail and Instagram cover on real frames of the finished film, titles, rights note) | Verified (export QA); publication package documented |

Each Premiere technique's exact status is in [`references/capability-matrix.md`](references/capability-matrix.md). Features in development are listed in the [roadmap](docs/roadmap.md), not here.

## Film Vault — archive, restore and browse

Keep completed productions on a configured external drive while preserving their editable project, footage,
creative assets, final films and production records. Film Editor verifies the mounted volume UUID and its vault
marker, copies first, then verifies paths, counts, sizes and SHA-256 checksums. A disconnected drive fails safely;
it never creates a replacement vault folder on your internal disk. **Archive, verify and restore never delete anything**; local reclamation is a separate, token-confirmed step that moves only re-verified identical files to the Trash.

From the installed skill directory:

```sh
python3 scripts/vault.py register "/Volumes/Archive Drive"
python3 scripts/vault.py archive "/path/Completed Film" --destination "01 - Film Library/Travel/Completed Film"
python3 scripts/vault.py verify "01 - Film Library/Travel/Completed Film"
python3 scripts/vault.py restore "01 - Film Library/Travel/Completed Film" --destination "/path/Working Copy"
python3 scripts/vault_catalogue.py
```

Configuration stays in `FILM_EDITOR_HOME/vault.json` (default `~/.film-editor/vault.json`), outside this repository.
Archives keep a checksum manifest beside a `data/` directory containing the original relative structure. Restore
makes another verified copy; relinking and actual reopening in Premiere are separate checks. Internal relative
symlinks can be preserved without following them; external harness links require explicit, recorded exclusions.

The unified local catalogue brings archived productions and historical films together. Incremental Takeout scans
observe completed ZIPs across batches, exclude browser partials, and keep the export incomplete until every expected
part is imported. See the [Film Vault guide](docs/film-vault.md) for download safety, portable references, dependency
checks and cleanup approval.

Try “Archive this completed film to Film Vault”, “Show me all my travel films”, or “Restore this archived film so I
can create another cut”. The vault is archival storage, **not an independent backup**. Local removal needs your
explicit approval after the verified migration report; logical file bytes do not predict exact APFS space recovery.

## YouTube Archive & Creative Remastering

Start with your **Google Takeout ZIPs** and build a private visual film library before choosing one film to
revisit. Film Editor inspects the archives, preserves the exported media bytes, records provenance and technical
measurements, and creates a standalone catalogue with real-frame thumbnails and local previews. No Google account
connection is needed for this workflow.

Install using the [quick start](#quick-start) below. From the installed skill directory, with Python 3.11+ and
`ffmpeg` / `ffprobe` available:

```sh
python3 scripts/takeout_import.py inspect "/path/My Archive/Takeout" --project "/path/My Archive"
python3 scripts/takeout_import.py import "/path/My Archive/Takeout" --project "/path/My Archive" --thumbnails
python3 scripts/archive_catalogue.py --project "/path/My Archive"
```

Open `/path/My Archive/catalogue/index.html` in your browser. Originals, ZIPs, manifests and thumbnails stay
outside the public skill repository. An empty Takeout folder is reported as blocked; it never produces invented
films or recommendations.

| Capability | What to expect |
|---|---|
| Takeout import | ZIP structure and integrity checks before extraction; disk-space estimate; checksums, byte-identical deduplication, metadata reconciliation, resumable local manifest and technical characteristics |
| Visual library | Large real-frame thumbnails, local video previews, search, sorting, filters by year/category/quality/status, details, archive statistics and metadata-based collections; standalone HTML without external services |
| Optional URL discovery | Channel URL or `@handle`, playlist, video URL or ID; metadata-only discovery through optional yt-dlp, a Data API key or saved JSON |
| Source recovery | Camera originals → project/master export → Studio/Takeout → authorised YouTube copy; read-only fingerprint search of folders you name, acquisition with provenance |
| Faithful restoration | Preserve every shot, its order, timing and frame while evaluating technical improvements |
| Creative remaster | Improve pacing, colour, typography, transitions and sound while respecting the story; discuss structural changes explicitly |
| Director's cut | Propose alternative narrative structures and contemporary editing approaches as separate versioned editions |
| Premiere | Editable FCP XML and a planned connector apply list; generated offline, with live end-to-end remaster application still pending verification |
| Publishing preparation | Approved master, editable project, real-frame thumbnail, title, description, credits, music-rights assessment and technical QA; upload remains a separately approved action |

Catalogue browsing and lightweight triage do not start a remaster. **You choose the first film.** Then the agent
analyses the complete original, investigates better sources, proposes treatments and experiments, builds an editable
Premiere sequence, and arranges independent review before delivery. Automated technical plans are starting points;
story, taste and music-rights decisions need editorial and director judgement. Finished deliverables follow the default YouTube thumbnail and Instagram cover policy unless explicitly disabled.
Instagram video editions are prepared when requested.

Try:

> Import my Google Takeout ZIPs and build a private film catalogue. Do not start remastering yet.
>
> Recommend five films from my actual archive, with reasons based on metadata and representative frames.
>
> Restore this film faithfully, then propose a separate creative remaster or director's cut.

Takeout needs no yt-dlp, API key or OAuth. Optional URL discovery and authorised downloading have separate
requirements; no OAuth subsystem or automatic publishing is included. See the complete
[YouTube Archive & Creative Remastering guide](docs/youtube-archive.md) for commands, limitations and privacy.

## Quick start

**You need** macOS, an agent that supports Agent Skills (tested: Claude Code), Python 3.11+ and `ffmpeg`. For timeline editing you also need Adobe Premiere Pro and [prmcp](https://github.com/zahediamrei/prmcp) installed separately.

```sh
git clone https://github.com/rikilamadrid/film-editor.git
cd film-editor
./install.sh          # links ~/.agents/skills/film-editor and ~/.claude/skills/film-editor to this clone
./install.sh status
```

Or use the [Skills CLI](https://github.com/vercel-labs/skills) (tested with `skills@1.9.1`). It installs a copy rather than a clone, so update it with that CLI, not `install.sh`:

```sh
npx skills add rikilamadrid/film-editor -g -a claude-code
```

**Check that it is loaded.** In Claude Code, run `/film-editor` or ask "Which skills do you have for film editing?". The answer should name `film-editor`.

**First task.** Open your agent in a film's project folder (one holding your `.prproj`, or a `CLAUDE.md` describing the film; see [`examples/project/CLAUDE.md`](examples/project/CLAUDE.md)) and try:

> Catalogue the footage in `01 - Footage` and tell me which moments could open a 60-second vertical reel.

The skill establishes the project, runs the local analysis without touching the originals, and comes back with candidates and its reasons.

**Connect Premiere** once per machine, then once per project:

```sh
python3 ~/.agents/skills/film-editor/scripts/session.py connector --node "$(command -v node)" --server /path/to/prmcp/dist/server.js
python3 ~/.agents/skills/film-editor/scripts/session.py link --project "/path/to/My Film"
python3 ~/.agents/skills/film-editor/scripts/session.py startup --project "/path/to/My Film" --expect-project "My Film.prproj"   # Premiere open, panel open
```

`startup` is the mandatory check the agent runs at the start of every production: `get_status` connected and naming the active project, every denied tool refused, and the exclusive Premiere lease taken and verified. Without `READY`, it does no Premiere work. (`preflight` runs the first two checks alone.)

Full instructions, including project-only installation: [Getting started](docs/getting-started.md).

## Example prompts

Good requests name the material, the deliverable and the feeling, and leave the editing decisions to the conversation.

- "Turn my weekend travel footage into a 45-second vertical reel that feels unhurried. Use the portrait clips where you can."
- "Analyse these recordings and identify the strongest moments for a short documentary. Tell me what story they suggest before cutting anything."
- "Improve the opening, pacing and typography of my Premiere sequence *Lisbon YT fine v03*. Work on a copy."
- "Explore three creative motion-design treatments for the title of this scene, then build the one I pick."
- "Inspect the colour pipeline: some clips look washed out in the export. Find out whether they are HLG, and fix the SDR conversion."
- "Export the latest version of my film and validate it for YouTube."
- "Resume." (It continues from `editing/state.md`.)

More, with what the agent does in response: [Workflows](docs/workflows.md).

## How it works

```mermaid
flowchart LR
  you([You, the director]) --> agent[AI agent<br/>Claude Code]
  agent -- loads on demand --> skill[Film Editor skill<br/>SKILL.md + references]
  agent -- runs --> scripts[Local scripts<br/>Python · Swift · ffmpeg]
  agent -- MCP --> conn[premiere-connector<br/>prmcp, separate install]
  conn --> pr[Adobe Premiere Pro]
  scripts --> media[(Your media<br/>read-only)]
  scripts --> qa[Verification<br/>catalogues · audio gate · export QA]
```

- **Agent:** the model and harness you already use. Film Editor does not include a model.
- **Skill:** `SKILL.md` (always loaded when relevant, under 150 lines) routes to 25 focused [`references/`](references) loaded only when a task needs them.
- **Scripts:** standard-library Python, Swift on macOS, and `ffmpeg`. They run on your machine.
- **Connector:** an MCP server plus a Premiere panel, installed and licensed separately.
- **Verification:** after every timeline change and every export, the agent re-reads or measures before reporting.

Details: [Architecture](docs/architecture.md).

## Integrations

| Integration | Purpose | Required? | Status |
|---|---|---|---|
| Adobe Premiere Pro | The editing application | For timeline work | Tested on 26.3 (macOS) |
| [prmcp](https://github.com/zahediamrei/prmcp) (`premiere-connector`) | MCP tools for Premiere: edit, keyframe, transition, caption, export, export frames | For timeline work | Tested |
| ffmpeg / ffprobe | Analysis, audio measurement, export QA | Yes | Tested (macOS, Linux CI) |
| Swift (Xcode CLT) | Motion-graphics renderer, frame OCR, person/face and sound-event detectors | Optional | Tested on macOS |
| llama.cpp + a local vision model | Attribute and per-frame questions for subject checks, eyelines and cutaways | Optional | Tested in production |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | YouTube archive discovery and authorised acquisition | Optional | Tested (2026.08.19) |
| YouTube Data API v3 (your key) | Archive discovery without yt-dlp | Optional | Tested against a mock server |
| [osxphotos](https://github.com/RhetTbull/osxphotos) | Apple Photos import by date window or album, with iCloud originals downloaded for that selection | Optional (macOS) | Tested with a mocked osxphotos |
| Apple Photos discovery, per-cut iCloud retrieval | Find media by place or person; fetch only what a cut uses | Optional | In development |
| whisper.cpp | Local multilingual transcription with timestamps | Optional | In development |

Installing Film Editor installs none of these and grants no permissions. Purpose, platforms, permissions and privacy for each: [Integrations](docs/integrations.md).

## Compatibility

| | Status |
|---|---|
| Claude Code on macOS (Apple silicon) | **Tested**: discovery, invocation, activation, references, scripts |
| Codex, other Agent Skills clients | **Supported by design, not tested**: the skill passes the specification; Codex project adapters included |
| Linux | **Scripts tested in CI**; no Premiere on Linux |
| Windows | **Untested** |
| Premiere Pro 26.3 | **Tested** through prmcp in a sandbox and in production |

Full matrix: [Compatibility](docs/compatibility.md).

## Privacy and safety

- Original media is never modified, moved, renamed or re-encoded. Analysis goes to a separate cache.
- Every editing session starts with a project backup and a duplicated sequence. Approved sequences are never edited, and exports are never overwritten.
- One agent session at a time may edit Premiere, enforced cooperatively with leases.
- The scripts run locally. **But your agent is probably a cloud model:** anything it reads, such as a frame, a contact sheet or a transcript, is sent to its provider. So viewing frames or contact sheets needs your explicit, per-project, per-environment consent, recorded in the project. Audio and video files are never uploaded by the skill.
- Your taste and history live in `~/.film-editor/`, never in the skill or this repository.

Details: [Privacy](docs/privacy.md).

## Documentation

- [Getting started](docs/getting-started.md): install, connect Premiere, set up a project, first session
- [YouTube Archive & Creative Remastering](docs/youtube-archive.md): revisit, restore and remaster published films
- [Workflows](docs/workflows.md): travel reels, vertical films, experiments, multi-format productions
- [Architecture](docs/architecture.md) · [Integrations](docs/integrations.md) · [Compatibility](docs/compatibility.md)
- [Privacy](docs/privacy.md) · [Troubleshooting](docs/troubleshooting.md) · [Roadmap](docs/roadmap.md)
- Agent-facing references: [`SKILL.md`](SKILL.md) and [`references/`](references)

## Roadmap

Available today: everything in [What it can do today](#what-it-can-do-today). In development, coming from a long-form documentary production: Apple Photos discovery with on-demand iCloud retrieval, local multilingual transcription with timestamped dialogue search, adaptive frame sampling with cached visual analysis, and incremental ingestion for films that grow over time. They land here once they are generalised, tested and documented. See [Roadmap](docs/roadmap.md).

## Contributing

Contributions grounded in real editing experience are the most valuable: a technique with its "when not to", a Premiere recipe you verified, a QA check that caught a real problem, a media-source adapter, or a test. Read [CONTRIBUTING.md](CONTRIBUTING.md). Report security issues privately as described in [SECURITY.md](SECURITY.md).

## License and credits

A Lamadrid Labs project. MIT License, © 2026 Ricardo Lamadrid. See [LICENSE](LICENSE).

The Premiere connector is [prmcp](https://github.com/zahediamrei/prmcp) (MIT) by zahediamrei, based on [antipaster/Adobe-Premiere-Pro-MCP](https://github.com/antipaster/Adobe-Premiere-Pro-MCP). It is a separate project and is not bundled. Filmmakers and creators named in `references/` are cited as public references; none of their work is included.

Film Editor is an independent project. It is not affiliated with or endorsed by Adobe, Apple, Anthropic or OpenAI. Premiere Pro is a trademark of Adobe.


### Browser-compatible archive previews

When an original uses ProRes, HEVC or another less portable codec, run `python3 scripts/archive_previews.py --project "/path/My Archive"` from the skill directory, then rebuild the catalogue. This creates cached H.264/AAC browsing copies at up to 960×540 in `.film-editor/archive/previews/`, keyed to the verified source checksum. The catalogue labels them as reduced-resolution browser previews; source media remains unchanged. These navigation copies are neither remasters nor publishing masters. Original H.264 with AAC/MP3 (or no audio) is used directly.

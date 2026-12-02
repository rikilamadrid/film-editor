<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/branding/banner-dark.svg">
  <img src="docs/branding/banner-light.svg" alt="SPLICE 87 — Cut from a different frame." width="100%">
</picture>

# SPLICE 87

*Cut from a different frame.*

An autonomous creative studio for filmmaking, art direction, motion graphics, sound design and visual storytelling.

[![Release](https://img.shields.io/github/v/release/rikilamadrid/splice87?color=BD3D27&labelColor=15130F)](https://github.com/rikilamadrid/splice87/releases)
[![CI](https://github.com/rikilamadrid/splice87/actions/workflows/validate.yml/badge.svg)](https://github.com/rikilamadrid/splice87/actions/workflows/validate.yml)
[![License: MIT](https://img.shields.io/github/license/rikilamadrid/splice87?color=777777&labelColor=15130F)](LICENSE)

## What it is

SPLICE 87 is an open-source [Agent Skill](https://agentskills.io). Install it into an agent such as Claude Code and the agent works like a small film studio: it reads your footage and photographs, proposes a creative direction, cuts the film in **Adobe Premiere Pro**, designs maps, titles and motion graphics, supervises music and sound, checks every export, and tidies up the production when you are done.

You stay the director. SPLICE 87 proposes, explains each choice in terms of story and feeling, and waits for your approval before anything important. Your original media is never modified.

It was formerly called **Film Editor**; `/film-editor` still works.

## Install

You need macOS, Python 3.11+, `ffmpeg`, and an Agent Skills client (tested: Claude Code). For timeline editing, also Adobe Premiere Pro with the [prmcp](https://github.com/zahediamrei/prmcp) connector.

```sh
git clone https://github.com/rikilamadrid/splice87.git
cd splice87
./install.sh            # links ~/.claude/skills/splice87 (and the legacy /film-editor) to this clone
./install.sh status
```

Update later with `./install.sh update`. In Claude Code, type `/splice87` or simply describe the film you want. Premiere setup, project-only installs and other agents: [Getting started](docs/getting-started.md).

## Make a film

Open your agent in the folder that holds your material and describe what you want:

> Create a cinematic travel film from these photographs and videos.

SPLICE 87 catalogues the material without touching the originals, proposes an art direction and a structure, and asks before it cuts. It then builds the edit in Premiere, with maps, titles and graphics in a style chosen for this film, music cut on phrases and designed sound, and verifies the export.

## Revise it

Talk about the film, not the software:

> Make the opening more energetic and improve the soundtrack.

Each revision is a new version (`v02`, `v03`, …) on a copy of the sequence. Earlier versions stay until you approve one. Say "resume" in a later session and it continues from where you left off.

## Approve a version

> I like this version. Keep it and clean up the previous ones.

SPLICE 87 marks the version as approved, then shows what it could remove — superseded exports, old timelines, failed builds, outdated graphics, temporary previews — and how much space that recovers, measured from your actual project. Your approved film, source media and everything the approved version depends on stay protected. Nothing is removed until you say yes, and everything removed goes to the Trash with a recovery manifest.

## Finish, archive and clean up

> This is the final cut. Archive it and clean up the production.

SPLICE 87 checks the delivery package (final videos, thumbnail and cover, publication texts, credits and licences) and proposes a closeout with one of three retention profiles:

| Profile | Keeps | For |
|---|---|---|
| **Final cut** (default) | Final films and covers, the editable project reduced to the approved sequences with everything needed to reopen and re-export them, originals, licences and QA records | Most finished films |
| **Full archive** | Everything meaningful, including production history; removes only caches and temporary files | Films you may revisit deeply |
| **Playback only** | Final films, covers and publication documents | Exceptional; asks separately, because it ends timeline re-editing |

Original footage and photographs are never removed by cleanup. Other useful requests: "Show me what is taking up space", "Clean up the experiments", "Clean up without touching originals". Details and safeguards: [Cleanup and archiving](references/cleanup.md).

## Creative capabilities

SPLICE 87 brings a documented creative library: 57 technique cards chosen by narrative job, 14 motion components (route maps, globe arrivals, photo cards, document read-alongs, annotations, titles) in six visual families, music supervision, designed sound, photography and cartographic storytelling. Ask "What techniques would suit this film?" or browse:

- [Capabilities](docs/capabilities.md) — what it can do today, and how well each part is verified
- [Workflows](docs/workflows.md) — travel reels, vertical films, documentaries, archive remasters
- [Technique library](references/techniques/INDEX.md) and [motion kit](references/motion-kit.md)
- [SPLICE 87 Studio](references/studio.md) — a local visual catalogue for comparing looks, hearing the sounds and copying commands (`python3 scripts/studio.py build`)
- [Film Vault](docs/film-vault.md) and [YouTube archive](docs/youtube-archive.md) — optional archival tools

## Supported applications

| | Status |
|---|---|
| Claude Code on macOS | Tested |
| Codex and other Agent Skills clients | Supported by design, not tested |
| Adobe Premiere Pro 26.3 via [prmcp](https://github.com/zahediamrei/prmcp) | Tested; required for timeline editing |
| ffmpeg / ffprobe, Python 3.11+ | Required for analysis, audio and QA |
| Swift (Xcode command-line tools) | Optional; motion graphics and OCR on macOS |
| After Effects, Illustrator, Photoshop | Not supported yet |

Without Premiere, SPLICE 87 still analyses material, plans the film, renders graphics and checks exports, and says plainly that it cannot edit a timeline. More: [Integrations](docs/integrations.md) · [Compatibility](docs/compatibility.md) · [Privacy](docs/privacy.md) · [Architecture](docs/architecture.md) · [Troubleshooting](docs/troubleshooting.md).

## Privacy

Scripts run locally and originals are read-only. Your agent is usually a cloud model, so anything it reads — a frame, a contact sheet — goes to its provider; viewing frames needs your consent per project. Your preferences live in `~/.splice87/`, never in this repository.

## Licence

MIT © 2026 Ricardo Lamadrid · A Lamadrid Labs project · [Brand assets](docs/branding/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

SPLICE 87 is independent and not affiliated with Adobe, Apple, Anthropic or OpenAI. Premiere Pro is a trademark of Adobe. The Premiere connector is [prmcp](https://github.com/zahediamrei/prmcp) (MIT), a separate project.

# Changelog

All notable changes to Film Editor, by Lamadrid Labs. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/):

- **PATCH**: fixes, documentation, branding and non-breaking maintenance.
- **MINOR**: new backward-compatible capabilities and integrations.
- **MAJOR**: breaking changes, with migration instructions.

## Unreleased

Nothing yet. 1.1.0 is reserved for the Media Intelligence capabilities being validated in a documentary production (Apple Photos integration, local transcription, footage analysis and incremental ingestion; see `docs/roadmap.md`).

## 1.0.1 — 2026-11-28

Documentation, identity and repository standards, plus an audio-comparison fix. References, templates, adapters and the installer are unchanged.

### Added
- Film Editor identity by Lamadrid Labs: the mark (`docs/branding/mark.svg`, `mark-light.svg`), a social-preview image and its HTML source, and brand notes.
- Documentation for people in `docs/`: getting started, workflows, architecture, integrations, compatibility, privacy, troubleshooting and roadmap.
- `CONTRIBUTING.md`, `SECURITY.md`, issue and pull-request templates, and Dependabot for GitHub Actions.
- An example project (`examples/project/CLAUDE.md`).
- Tests: an end-to-end smoke test on synthetic media (`tests/test_smoke.py`, also in CI), a relative-link check for all docs, and a version-consistency check between `SKILL.md` and this file.
- Installation through the Skills CLI documented and tested (`npx skills add rikilamadrid/film-editor -g -a claude-code`, skills 1.9.1).

### Improved
- The README is rewritten around what the skill does today: verified capabilities with their status, quick start, example prompts, architecture, integrations, compatibility, and privacy and safety.
- `SKILL.md` metadata names the author (`metadata.author`).
- The publication scan's email pattern no longer mistakes package versions such as `name@1.2.3` for addresses.

### Fixed
- `audio_qa.py compare` no longer reports a band (low, low-mid, presence, air) as different when it sits more than 40 dB below the section's loudness in both files. Near the floor a few dB of change is noise, not an audible difference; this was a false "more low end" on Ubuntu's ffmpeg 8.0.
- `audio_qa.py --self-test` generated its noise signals without a seed, so the same code could pass on one run and fail on the next. All generators are now seeded, and a failing gain-matched comparison prints the notes behind it.

## 1.0.0 — 2026-11-28

First public release, extracted from a private production setup and generalised for any director.

### Kept from the production skill
- The 13-stage editorial workflow with its gates, the craft, sound, colour, motion-design and delivery references, and the capability matrix with verified/unverified status for each technique.
- Scripts: footage analysis, music and beat analysis, audio profiles and QA, FCP XML audio sequences, export verification, storage tiers, reference fingerprinting, the Swift motion-graphics renderer and OCR, and the session guard (register, leases, handoff, project adapters).
- Safety rules: read-only originals, backups and duplicated sequences, checkpoints, the ten-tool deny list, the single Premiere editor lease, and verification before any claim of success.

### Changed
- Layout follows the Agent Skills specification: `references/`, `assets/templates/`, `assets/harness/`. The frontmatter uses only specification fields and passes `skills-ref validate`.
- The director is no longer a named person. A name can be recorded in `~/.film-editor/working-preferences.md`. Private project details, names, measurements and paths were removed or turned into generic lessons.
- Connector adapters are now templates. `session.py connector` records this machine's prmcp paths in `~/.film-editor/connector.json` (or `FILM_EDITOR_CONNECTOR_NODE`/`_SERVER`), and `link` renders them. Without a connector, `link` reports `NOT SET` (exit 3) instead of writing a broken adapter.
- `link` accepts a skill link that reaches the skill through an install symlink.
- Scripts that need ffmpeg report a missing dependency clearly instead of crashing. `audio_xml.py` and `music_measure.py` print usage with `--help`.
- `test_session.py` no longer reads a private project. A real handoff log can be replayed with `--real-log FILE`.

### Added
- `install.sh` with install, update, uninstall and status. It is symlink-only and idempotent, never deletes, and moves an existing install aside only with `--replace-existing`.
- `tests/test_skill.py`: specification and frontmatter checks, reference links, stdlib-only imports, script `--help`, Swift parse, missing-ffmpeg and missing-connector behaviour, adapter rendering, project path safety, installer round trips and a publication scan.
- GitHub Actions: validator, tests and secret scan.
- A "What is required" section in `SKILL.md`: what the skill does without the connector, and that an FFmpeg sketch never replaces a Premiere edit.

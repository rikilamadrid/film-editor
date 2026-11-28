# Changelog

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

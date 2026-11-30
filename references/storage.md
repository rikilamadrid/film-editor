# Storage and asset lifecycle

film-editor manages its own disk footprint. Housekeeping is part of production, not an emergency for the director. There is no daemon: `scripts/storage.py` runs only at the points below, from any harness (Claude Code or Codex) under any account.

## When to check

| Moment | Command |
|---|---|
| Session start | `storage.py status --project <root>` (also shown by `session.py status`) |
| Before importing a large package or batch | `storage.py estimate ...`, or `status --need-gb N` |
| Before any render or export | `storage.py estimate --project <root> --minutes M --res WxH [--prores hq]`. It refuses if the result would end below the critical tier. |
| After export and QA | post-export housekeeping (below) |
| At handoff | `storage.py status`; record the tier in `editing/state.md` |

## Tiers

The base values are free space on the project volume. They scale linearly on disks smaller than 500 GB; a 460 GB disk gives healthy ≥92 · warning <69 · housekeeping <46 · critical <23.

| Tier | Free | Action |
|---|---|---|
| Healthy | ≥100 GB | none |
| OK | 75–100 GB | normal work, with routine post-export housekeeping |
| Warning | <75 GB | keep renders lean: proxies and no duplicate full-resolution copies; plan housekeeping after the next export |
| Housekeeping | <50 GB | run `plan` now and apply its safe entries after verifying exports |
| Critical | <25 GB | **start no large renders, exports or imports.** Plan and apply, then tell the director if it's still critical. |

Tiers are operating targets. They never justify deleting valuable assets.

## Retention classes

`storage.py audit` puts every file into one class.

| Class | Examples | Deletable by housekeeping? |
|---|---|---|
| permanent-source | `01 - Footage`, `02 - Photography`, `03 - Music` (any `NN - Footage/Photo/Music/Audio/Source` folder) | never |
| project-dependency | `.prproj` files, Premiere auto-saves, any file referenced by a `.prproj` (read from the gzip XML) | never |
| final-deliverable | everything in `exports/` | never |
| creative-version | studies, previews, screening media, docs, analysis JSON, QA reports | never by housekeeping; only on the director's explicit request |
| recoverable-intermediate | pre-normalisation `*_premiere_master*`, unreferenced package media (rebuildable by its build script) | only masters whose export is verified identical |
| temporary-render | `reference*.mp4/mov` proof renders | yes, once older than the newest final export |
| cache | frames, contact sheets, proof folders, swift and browser caches, harness scratch for this project | yes. In-project caches are trimmed oldest-first to a 200 MB budget; temp-root caches can be cleared completely. |
| failed-artifact | `superseded/` (defective or replaced exports) | yes when a newer final export of the same film exists. Otherwise keep at most the newest 2 per film. |

`00 - Source/` (acquired and recovered sources for remasters, see `youtube-remastering.md`) is a permanent-source folder by this rule. Analysis proxies in `FILM_EDITOR_HOME/archives/youtube/*/proxies/` are caches you can delete; acquired sources are not.

Temp roots are `/private/tmp/<project-slug>-*` and anything listed in `<project>/.film-editor/storage.json` as `extra_roots`, plus `--extra PATH`, typically the harness scratchpad for this project.

## Post-export housekeeping (after export plus QA)

1. Export QA passes (`verify_export.py`).
2. `storage.py plan --project <root> [--extra <scratchpad>]` writes `.film-editor/housekeeping-plan-YYYYMMDD.json`. Each pre-normalisation master is listed only if `verify-export` shows that its export exists, decodes fully with no errors, has a video stream whose packet md5 is identical to the master's, has audio, and matches the master's duration within ±0.1 s.
3. Present the plan once, consolidated by class with sizes, and apply it after the director's go-ahead: `storage.py apply --plan FILE --yes`. Once the director has approved this routine for a project, later post-export plans containing only masters, temporary renders, caches and failed artifacts can be applied as routine; say so in the report.
4. `apply` re-checks every entry: it still exists, is not a symlink, has the same size, sits inside an allowed root, is still unreferenced by every `.prproj`, is not in a protected class or a source or exports folder, and hasn't been modified in the last hour. It logs each action to `.film-editor/housekeeping.jsonl`.
5. Keep useful QA evidence: the `*.qa.md` and `.qa.json` reports, verify reports, and small contact sheets within the 200 MB QA budget.

The plan never contains anything referenced by a `.prproj`, anything in source or exports folders, anything outside the project and its temp roots, harness task or transcript files, or files modified in the last hour (they may be in use, for example by a running agent).

## Avoiding accumulation

- **One full-resolution copy per film version.** Normalise loudness with a remux into the final file, then delete the Premiere master once verified. Better still, export the master to a temporary path inside `.film-editor/tmp/` and remove it in the same step.
- **Review and analysis** use lightweight proxies: 540-wide reference renders and downscaled frames.
- **Estimate first:** run `estimate` before batch renders or plate builds. Plates use ProRes 422 or a high-quality H.264 intermediate unless alpha is needed.
- **Supersede, don't stack:** a defective export goes to `.film-editor/qa/full-films/superseded/` and is cleaned once its replacement is verified.
- **Bounded retention:** superseded exports at most 2 per film; QA frames and sheets under 200 MB per project; connector checkpoint sequences are capped by the connector at 10 per sequence; Premiere auto-saves are capped by Premiere (set to 20 versions).

## Premiere caches

- **Media cache:** recommend the director turns on Preferences > Media Cache > "Automatically delete cache files older than 30 days" (or "if cache exceeds" a cap such as 20 GB). Change application settings only with the director's permission.
- **Previews and auto-saves** live next to the project. Auto-saves are bounded by `BE.Prefs.AutoSave.MaxProjectVersions`; video previews can be deleted from Premiere (Sequence > Delete Render Files) when space is critical.
- **Never** delete the Media Cache database or preview files while Premiere is open.
- **If Premiere quits:** look for real evidence before blaming disk space: `~/Library/Logs/DiagnosticReports`, `~/Library/Logs/Adobe/Adobe Premiere Pro <ver>/`, and the Sentry minidumps under `~/Library/Caches/Adobe/Premiere Pro/<ver>/SentryIO-db`.

## External archive storage

Use `references/film-vault.md` for persistent external-vault identity, copy-first archive/restore and unified
browsing. `scripts/vault.py status` checks the configured mount, UUID and marker before vault access. Check storage
on the destination volume; never substitute an internal folder when the drive disconnects. Vault commands retain
local sources. Removing completed local copies requires a verified report and explicit director approval; this is
separate from routine cache housekeeping. Film Vault is archival storage, not an independent backup. Report logical
bytes and allocated estimates separately: APFS shared extents make exact physical recovery unknowable beforehand.

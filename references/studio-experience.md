# Studio Experience

A guided way in for someone with no filmmaking, Adobe or engineering background, without taking control away from a professional. One router, `scripts/splice.py`, sits on top of the existing scripts; it orchestrates nothing itself. Phases, leases, storage and lifecycle stay with `scripts/session.py`, `scripts/lifecycle.py`, `scripts/storage.py` and `scripts/production_roots.py`, which it reads.

## Commands

| Verb | What it does | Status |
|---|---|---|
| `start` | create or continue the production brief; prints the next question | automated |
| `answer KEY VALUE`, `skip KEY`, `brief show` | record an answer, take a default, show the brief | automated |
| `status` | production, phase, done work, review exports, open decisions, resources, blockers, one next action | automated |
| `resume` | what is skipped because it is done, then the next step | automated |
| `doctor` | install currency, tools, Adobe apps and leases, the web backend, storage and a proposal | automated |
| `inspire` | a reasoned style menu from the brief (`scripts/creative_styles.py` suggest) | automated |
| `update` | install currency and the update command; never runs it | automated |
| `help` | the syntax for this host and every verb | automated |
| `import`, `edit`, `review`, `export`, `archive` | prints the plain-language request and the existing scripts to use | guided by the agent |

| Host | Explicit form |
|---|---|
| Claude Code | `/splice <verb>` (alias skill `compat/splice`, linked by `install.sh`) or `/splice87 <verb>` |
| Codex | `$splice <verb>` or `$splice87 <verb>` |
| Anything else | plain language ("start a new film", "where are we?", "resume") |

The host is detected the way `session.py` detects the harness (process ancestry, then `CLAUDECODE` / `CODEX_*`). An unknown host is told to use plain language; the short `splice` form is offered only when the alias is installed. `SPLICE87_HOST` overrides detection (tests).

## First run and doctor

First use is the absence of `studio-experience.json` in the data home; `doctor` and `start` write it. `doctor [--json] [--deep]` always exits 0 and says what each missing piece means for the director ("without Premiere I can plan, analyse your material and render graphics, but not cut a timeline"). Adobe leases are read, never taken. Storage comes from `production_roots.py` and `storage_plan.py`; when no production root is configured it proposes one from the drives actually mounted (the external one with most free space, else the internal disk), never a hard-coded volume name, and records nothing until the director agrees. `--deep` also starts the browser for the web backend probe.

## Onboarding and the brief

`start [WORDS] [--project ROOT] [--mode M]` discovers what it can first (folders with photos, videos and archives under the project; Apple Photos libraries by name, never opened) and asks only what cannot be discovered: what to make, involvement, where the material is, story, people, must-have moments, exclusions, look and sound (or "propose it"), platforms; expert mode adds length and music. Each question carries its skip default and why it matters. Questions use no filmmaking jargon; ask them in plain words, one at a time.

`<root>/editing/brief.json` (schema 1, kind `splice87/production-brief`) is the source of truth:

- `answers.KEY` = `{value, source, at}` with source `user` or `default` (a skip; never presented as the director's words); `sources` may carry `confirmed` folders, `direction` may carry style `proposals` with reasons;
- `discovered` (folders and libraries found), `mode`, `gates`, `film_type` (inferred, labelled so), `complete`;
- `protagonists` and `experiences` in `scripts/brief_check.py`'s format, filled only from the director's answers.

`editing/brief.md` is regenerated on every change in the shape of `assets/templates/brief.md`, marking `(default)` and `(found)` values. A newer schema is refused, never rewritten.

## Modes

| Mode | Approval points | Questions |
|---|---|---|
| autopilot | the final film | essential only; found material is used without asking |
| director (default) | creative direction, rough cut, final film | essential and standard |
| expert | every decision, from the brief to the final film | all |

Modes never remove a gate. In every mode: originals read-only, the storage preflight, the Premiere startup check and lease, factual integrity (stamps, dates, places and song titles match the media), privacy and exclusions (asked in every mode), technical and audio QA, and no deletion without an approved plan. The list is `SAFETY_GATES` in `scripts/splice.py`, written into every brief.

## Status and resume

Phases and their evidence are the stage outputs of SKILL.md: a complete brief; `.film-editor/analysis/catalogue.md` or `editing/footage-catalogue.md`; `editing/creative-direction.md` or `editing/treatments.md`; `editing/paper-edit.md`; `editing/review-notes.md`; `exports/delivery.json` or `editing/handover.md`. A `done` task with the phase's id in the session task ledger also counts. `resume` lists what it will not repeat; a phase with no record before a phase that is done is reported, not redone. The next action is a blocker first (a lease held by another session, storage at the restricted or critical tier), then the next brief question, then the first phase after the last one done.

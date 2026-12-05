# Studio Evolution and Creative Lab: ownership and interfaces

Two engineering harnesses work on SPLICE 87 at once. This page says who owns what, so neither builds a second copy
of the other's registry or review.

| Studio Evolution owns | Creative Lab owns |
|---|---|
| Validation of plans, builds and exports; evidence and its binding to the exact artifact | Artistic techniques and reusable creative implementations (motion kit, lifecycle, cartography, transitions, sound cues) |
| Production integrity: native build safety, media presence, resource gates, checkpoints, repair | Context-aware technique selection (`references/techniques/INDEX.md`, `technique_search.py`, creative direction) |
| The review record (`story_review.py`), the delivery gate, the brief check (`brief_check.py`) | The technique registry and its IDs |
| Orchestration of phases, lifecycle enforcement, retention | How an entrance, hold and exit look and are chosen (`motion_lifecycle.py`) |

## Rules

1. **One technique registry.** `references/techniques/INDEX.md` is the registry. `brief_check.py` reads it
   (read-only, through `technique_search.load_index`) to warn about an unknown ID; it never copies or extends it.
2. **One review architecture.** A creative review is the dated JSON record bound to the master's sha256
   (`story_review.py review-init`). Creative Lab output joins it as evidence inside an observation
   (`observations.<category>.evidence`), not as a second record format. A new review category is added to
   `story_review.CATEGORIES` in one change that both harnesses review.
3. **The plan is the interface.** Creative Lab implementations declare what they did on plan items, and Studio
   Evolution checks only those declarations and the geometry:

   | Plan item field | Meaning | Read by |
   |---|---|---|
   | `techniques: ["MP5"]` | technique card IDs the item applies | `brief_check.py` |
   | `features: ["animated-map"]` | opaque capability ids the item provides | `brief_check.py` |
   | `role` (`title`, `map`, `ambient`, `sfx`...) | what the item is for | `story_review.py`, `brief_check.py` |
   | `in`, `out`, `words`, `font_px`, `box`, `anchor` | a graphic's lifecycle and size | `story_review.py qa` |
   | `chapter`, `experience`, `people`, `place`, any variation axis | where the item sits in the story | `brief_check.py` |

4. **Studio Evolution does not pick techniques.** A failing `feature-missing` says the brief asked for something the
   plan does not show; choosing how to deliver it is Creative Lab's.
5. **Reading time: one rule, Creative Lab's.** `story_review.py qa` calls `motion_lifecycle.reading_time` (1.0 s + 0.3 s
   per word) for the title-dwell finding, applied to the readable hold (time on screen minus entrance and exit), so the two checks
   cannot disagree. `--min-dwell-wps N` is an explicit director-set override over the whole time on screen; nothing else changes the rate. Graphic variety stays with `motion_lifecycle.py audit`.


## Orchestration interface for Studio Experience (Harness C)

`orchestrate_plan.py` exposes four stable commands and one file. Studio Experience (onboarding, command routing, first-run configuration, status, resume) should call them, not re-implement them:

| Need | Call | Contract |
|---|---|---|
| Is delegation possible here? How many workers? | `orchestrate_plan.py limits --json` | `max_concurrent_workers`, reasons, workstation sample (read-only) |
| Start a run | `orchestrate_plan.py dispatch TASKS.json --state FILE [--host auto]` | writes the run state; prints `status` plus `host_call` and `fallback` |
| What may start now | `orchestrate_plan.py next --state FILE` | list of items with `mode` (`delegate`/`inline`), model, effort, prompt |
| Status / resume | `orchestrate_plan.py status --state FILE` | `{schema: "orchestration/1", host, total, counts, next, blocked, complete}` |
| Record progress | `start` / `done` / `fail` `--state FILE ID [--project ROOT]` | legal transitions only; `--project` mirrors delegated tasks into `session.py task` |

Rules for callers: the state file is the only source of truth for what ran (resume reads it, never re-plans), schema changes bump `orchestration/N`, a first-run configuration may set the tier/model policy through `--policy` only, and Premiere work is never delegated whatever the caller asks. The file lives in the production's `.film-editor/`, next to the build journal.

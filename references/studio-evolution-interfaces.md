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
5. **Known overlap, to reconcile once both land.** `story_review.py qa` checks that a title has an entrance, an exit
   and enough reading time (`--min-dwell-wps`). `motion_lifecycle.py audit` owns the authoritative reading-time rule
   (1.0 s + 0.3 s per word) and graphic variety. Reconciled: `story_review.py qa` now applies `motion_lifecycle.reading_time` to the readable hold
   (time on screen minus entrance and exit); `--min-dwell-wps` remains as an explicit override.

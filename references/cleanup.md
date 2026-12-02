# Cleanup: versions and closeout

`scripts/cleanup.py` removes superseded work safely: **Inventory → Plan → Approve → Apply → Verify → Recover**.
It never deletes: files are moved to the volume's Trash (or a quarantine folder on the same volume) and can be put
back. It is built on `storage.py` (policy), `vault.py` (Premiere reference scan, keyed tokens, the Trash),
`lifecycle.py` (states, protected productions, sequence graph) and `session.py` (leases). Housekeeping of caches
alone stays with `storage.py plan/apply` (`references/storage.md`); removal of local copies after a verified vault
archive stays with `vault.py reclaim-plan/reclaim-apply` (`references/lifecycle.md`).

## When the director says…

| Words | Command |
|---|---|
| "what is taking up space?", "how big is this project?" | `cleanup.py space --project <root>` (read-only; alias `inventory`) |
| "v04 is approved", "approve v04, keep v02", "clean up the old versions" | `cleanup.py approve-version --project <root> --version v04 [--keep v02] [--film "LIS YT"] --by "<director>"` |
| "the film is final, close it out", "final cleanup" | `cleanup.py closeout --project <root>` (profile `final-cut`) |
| "keep everything editable, just clear caches" | `cleanup.py closeout --project <root> --profile full` |
| "keep only what plays, I won't re-edit this" | `cleanup.py closeout --project <root> --profile playback` (see below) |
| "go ahead" (after reading the summary) | `cleanup.py apply --project <root> --plan ID --confirm TOKEN [--exclude PATH ...]` |
| "did it work?", "how much did we free?" | `cleanup.py verify --project <root> --plan ID` |
| "bring back X", "undo the cleanup" | `cleanup.py recover --project <root> --plan ID [--path REL ...]` |
| "what cleanups are there?" | `cleanup.py list --project <root>` (or `status --plan ID`) |

Present the plan's `summary.md` (grouped by category with counts and sizes, never thousands of names) and wait for
an explicit go-ahead. To cancel, do nothing: an unapplied plan changes nothing. `--exclude` may only keep more;
it matches case-insensitively, and an exclude that matches no candidate refuses the whole apply (a typo never
lets a file go).

## What a plan contains

`<root>/.film-editor/cleanup/<plan_id>/plan.json` and `summary.md`: the approved version, kept versions, profile,
every candidate with its category, reason, size, inode, timestamps and SHA-256, a summary of what is protected and
why, unknown files, Premiere actions, reusable contributions, vault status, a logical size and an honest recoverable
estimate (hard-linked files excluded; APFS clones and snapshots may keep blocks; the Trash frees nothing until it is
emptied), the recovery location, blockers and uncertainties. The token is an HMAC with a per-plan key in
`FILM_EDITOR_HOME/cleanup-keys/`; an edited plan is refused. Planning writes nothing else.

## Classification

Every file is one of: **protected-original** (source folders, camera originals, `.zip` and other archives,
photographs without derivation metadata), **required-final-dependency**, **approved-deliverable** (the delivery
package, publication assets, QA records), **retained-record**, **reusable-contribution**, **redundant**, or
**unknown** (kept). A file is redundant only when all three hold:

1. it is of a derived, regenerable kind (renders, exports, build outputs, caches);
2. metadata attributes it to a version that is not retained: build plans (`*.plan.json`: the outputs they declare,
   `outputs`/`produced`/`renders`/`stills`, and edit_build's same-name `.xml`/`.edl.md`/`.native.json`; anything
   else a plan names is an input, and a folder's name counts for nothing),
   graphics specs (`package.json`, `*.spec.json`), export sidecars (`<file>.json`, `<stem>.qa.json`), or
   `.film-editor/versions.json` artifacts. A name token such as `_v03` alone never counts; a name that contradicts
   its metadata makes the file unknown. Skill caches (`.film-editor/tmp`, `frames`, `previews`, …) and Premiere
   render previews are the only exception;
3. nothing retained references it: no `.prproj` of this production or of any other production under the storage
   policy's `production_roots` (`--also-scan DIR` adds more), no retained build plan or graphics spec, not the
   delivery package, no symlink inside the production.

Version cleanup supersedes only versions **older** than the approved one; newer work in progress is kept.

**Apple Photos evidence.** Inventory and plans annotate protected originals that `photos_verify.py verify` found
byte-identical in Apple Photos (`photos_evidence`, valid while the file's size and modification time are unchanged)
and count them in the summary. It is evidence only, `photos-verified`, never an independent backup: it does not
change any classification or make an original removable.

## Profiles

| Profile | Removes | Keeps |
|---|---|---|
| version cleanup (`approve-version`) | superseded exports, build folders and timeline XML, experiment renders, graphics renders, audio intermediates, photo compositions of older versions; caches | everything else; the lifecycle state does not change; the approval is recorded in `.film-editor/versions.json` |
| `full` | verified caches and temporary previews only | the editable project, deliverables, sources, history, creative assets |
| `final-cut` (default) | the above plus discovery analysis, scratch renders, older auto-saves (newest kept) | final videos, covers, publication assets, the project and every file its retained sequences use, originals, metadata, QA, credits |
| `playback` (exceptional) | also the editable `.prproj`, its auto-saves, and the outputs the approved version's build plans and graphics specs declare (never what they use as inputs; media without derivation metadata is an original) | playback deliverables, covers, publication docs, originals (never removed) |

`playback` removes timeline re-editing. The summary says so, and apply needs a second, separate flag
`--remove-editable-project`; without it apply is refused.

Closeout needs the production **Approved** (or in Local cleanup); a production with no lifecycle record is Active
and is refused. Protected productions are always refused.

**Premiere sequences are never removed offline.** The plan lists `premiere_actions` (sequences of superseded versions).
Run `cleanup.py checkpoint --project <root> --plan ID` (copies the `.prproj` into the plan folder), remove the
sequences through the Premiere connector, save, then make a new plan: files used only by those sequences become
candidates then. Without the connector, report the blocker; the files stay, because apply never moves anything the
project still references.

**Reusable contributions.** Before a `final-cut` or `playback` closeout discards experiments, text specs and notes
(motion specs, art direction, technique notes, graphics specs) are copied, with private paths replaced, to
`FILM_EDITOR_HOME/contributions/<production>/` with an `index.json`. Media is never copied there.

## Apply safeguards (fail closed)

Before anything moves: the token; leases (a project or Premiere lease held by another live session refuses; at
closeout this session's leases are released first, `session.py release_before_cleanup`); the production's
`.prproj` files, build plans and delivery package unchanged since the plan, and no project of another production
new or changed (otherwise the whole plan is stale); a **fresh** classification that still finds every candidate
redundant (references read again now); every candidate's size, timestamps, inode and device as planned, a path
inside the production with no symlink component; no candidate open in another program; and, when the plan relied
on a verified vault archive, the archive re-verified. With no vault configured the vault is skipped. Each file is
re-hashed right before it moves; a mismatch stops the run. Moves are same-volume renames into
`SPLICE 87 cleanup <plan_id>` in the Trash, `--quarantine DIR` (same volume, outside every production), or
`.film-editor/quarantine/<plan_id>/` when there is no Trash; parked files are never scanned again. The bucket is
bound to the plan's key when apply starts, and `recover` trusts only journal entries parked inside it; nothing
is ever emptied or deleted. Every move is journalled in the plan folder: an interrupted apply resumes where it
stopped, and applying a completed plan again reports `already-done`.

## Verify and recover

`verify` checks the retained deliverables (SHA-256, and decoding with `ffprobe` when available), that each
retained project still parses and every media file its retained sequences use resolves, and the vault archive if
used. It writes `recovery.json` (original path, parked path, SHA-256) and reports the measured free-space change
(statvfs, across the apply runs) apart from the logical bytes still parked. `recover` moves files back, refusing a
destination that exists again and checking the SHA-256.

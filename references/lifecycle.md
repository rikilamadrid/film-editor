# Production lifecycle

Every production moves through one permanent lifecycle. The production root (for example the folder that holds
every production, listed in the storage policy's `production_roots`) holds **working productions only**; the Film
Vault holds the **authoritative archival copies**. `scripts/lifecycle.py` records the state and refuses a step whose
conditions are not met.

| State | Meaning | Enter with |
|---|---|---|
| **Active** | the production exists (the default when nothing is recorded) | — |
| **Editing** | cutting is under way | `set editing` |
| **Review** | a cut is with the director | `set review` |
| **Approved** | the director approved the deliverables | `set approved --approved-by NAME --deliverable "SEQ" ...` |
| **Local cleanup** | the vault copy is verified; local copies may now be removed | `set local-cleanup --archive VAULT_RELATIVE` |
| **Archived** | cleanup done (or an explicit exception recorded); the vault copy is authoritative | `set archived` |

Allowed moves: Active → Editing → Review → Approved → Local cleanup → Archived, plus Review → Editing (notes),
Approved → Editing (reopen the cut; `--note` required), Local cleanup → Approved (abandon the cleanup; nothing is
restored) and Archived → Active (restored for a new cut with `vault.py restore`; `--note` required). Anything else is
refused with the allowed next states. Every move records who (`--by`), when, and the evidence.

The director's rule is that a production cannot be marked Archived until its complete external project is verified
and unnecessary local copies have been removed. So the local cleanup is the step recorded **before** the Archived
mark: Local cleanup authorises the removal, Archived records that it is done.

## The guards

**Approved** needs `--approved-by` (the director, recorded) and at least one deliverable sequence name. The
deliverables are what the vault check verifies.

**Local cleanup** and **Archived** both need the vault copy verified. On the registered, mounted, identity-checked
Film Vault (`vault.py`'s UUID and marker check):

1. the archive envelope (`vault.py archive <production> --destination <VAULT_RELATIVE>`) has a valid manifest marked
   verified, and every file in it is re-hashed against the manifest;
2. it holds a Premiere project (`.prproj`), and each deliverable sequence is found in it;
3. every media file those sequences reference (walking the project's object graph from the sequence, so nested
   sequences and subclips count) resolves on the vault with the manifest's size and SHA-256. A reference to the
   original local location resolves to its archived copy in the envelope; a reference to the vault (a relinked
   copy, or media relocated into another envelope) is checked against that envelope's manifest. Media outside both
   the production and the vault refuses: it would not be archived;
4. a full local ↔ vault comparison finds **zero local files without an identical vault copy** (same path or same
   content anywhere in the envelope; links left by `storage.py relocate-apply` count when their target is on the
   vault). Only the lifecycle state file and `.DS_Store` are ignored.

**Archived** additionally needs the local cleanup completed: no local files remain but the state file, or every
remaining file is covered by an explicit exception:

```sh
python3 scripts/lifecycle.py exception --project "<root>" --reason "upload pending" --approved-by "<director>" --keep exports/
```

Kept files must still be identical on the vault (rule 4). The exception is reported at every startup until the
files go.

This tool **deletes no media**. The removal itself is `vault.py reclaim-plan` (read-only proposal) and, after the
director approves the plan, `vault.py reclaim-apply` with the printed token (re-verified against the vault, moved to
the Trash). When Archived is recorded, the record is written beside the vault envelope
(`<VAULT_RELATIVE>/lifecycle.json`, outside `data/`, so the envelope's manifest still verifies) and into the machine
index `FILM_EDITOR_HOME/productions.json`; then only the local state file and empty folders are removed, so the
production root no longer lists the production. If cleanup removed the whole folder, the transition reads the
record kept beside the vault envelope.

## Protected productions

A production named in the storage policy's `protected_productions` is never touched: `set`, `exception`, `verify`
and `show` refuse it, and `status` lists it as protected without reading inside it.

## Commands

```sh
python3 scripts/lifecycle.py status                       # every production in production_roots, plus the index
python3 scripts/lifecycle.py show   --project "<root>"
python3 scripts/lifecycle.py verify --project "<root>" --archive "Productions/My Film"    # the guard, read-only
python3 scripts/lifecycle.py set approved --project "<root>" --by "<agent>" --approved-by "<director>" --deliverable "My Film YT master v03"
python3 scripts/lifecycle.py set local-cleanup --project "<root>" --by "<agent>" --archive "Productions/My Film"
python3 scripts/lifecycle.py set archived --project "<root>" --by "<agent>"
python3 scripts/lifecycle.py validate "<root>/.film-editor/lifecycle.json"
```

Exit codes: 0 ok, 2 refused, 1 usage error.

## At startup and preflight

`storage.py preflight` (step 4 of `session.py startup`) adds a `lifecycle:` note, never a blocker, for every
production in the production roots that is Approved, in Local cleanup, or Archived by exception and still occupies
the production root or internal storage, with its allocated size. Act on it at a safe point: verify the vault copy,
propose the reclaim plan to the director, then record Archived.

## State file

`<production>/.film-editor/lifecycle.json` (schema 1, kind `film-editor/production-lifecycle`): `production`,
`state`, `deliverables`, `archive` (vault-relative), optional `cleanup_exception` (`reason`, `approved_by`, `at`,
`keep`), and `history` (each entry `at`, `from`, `to`, `by`, optional `note`, `approved_by`, `evidence`). The
history must be a chain of allowed moves ending at `state`; an invalid file is refused, never reset.

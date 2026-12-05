# Backends: the production model and capability contract

SPLICE 87 describes a film once, in an application-independent **production**, and decides per element which
**backend** realises it. Premiere is one backend, not the definition of the film. Nothing here changes the Adobe and
Premiere path: `native_build.py`, `session.py` and the connector work exactly as before.

## The production (`references/production.schema.json`, `scripts/production_model.py`)

The format is the neutral edit list the independence benchmark generators consume: tracks, media, clips (in, duration,
fit, keyframed photo moves, `subject_track` reframing), titles with an `entrance` / hold / `exit` lifecycle (the
`motion_lifecycle` vocabulary), shapes, maps, transitions (`overlay`, `mask` mattes), music (fades, `duck`), SFX
(`cue`, `anchor_t`, `relation`, as in `sound_plan` / `sfx_cues`), markers (`av_timeline` event ids, referenced by
`anchor_event`), `variants` (a 9:16 edit is composed on its own, never a crop) and `deliveries`. `version` is optional:
a file without one is a legacy edit list read as version 1, and `production_model.py wrap` prints it with the field.

Each element can record how it is realised: `editability` (`native`, `native-parametric`, `rendered-overlay`, `baked`),
`editable_source` (path, engine, sha256: required for a rendered overlay, because cleanup must keep it), `backend`,
and `provenance.class` (`adapted`, `original`, `learned-idea`, the `LICENSES/THIRD-PARTY.md` conventions).

```sh
python3 scripts/production_model.py validate EDIT.json     # exit 0 valid, 1 problems, 2 unreadable
python3 scripts/production_model.py describe EDIT.json     # counts, operations, editability, variants
```

## Backend manifests (`references/backends/*.json`)

`premiere-native`, `fablecut`, `kdenlive-mlt`, `web-render`, `kit-swift`, `ffmpeg-composite`, `resolve-import`. Each
lists supported operations (with the editability each yields, a validation status and its evidence) and unsupported
operations (with the reason), dependencies with how to detect them, native editing and rendering capabilities,
manual interventions, resources, portability and licence notes. An operation a manifest does not mention is
"untested", never assumed.

Validation status, used per capability and never claimed without evidence: `researched` (read about, nothing run),
`implemented` (code exists, not exercised), `synthetic-tested` (passes on generated fixtures), `render-validated`
(produced pixels or audio, measured independently), `native-tested` (opened, read back and edited in the real app),
`production-proven` (used in a delivered film and reviewed). No capability is production-proven yet.

What the evidence supports today (details in each manifest):

- **premiere-native**: the only native-tested editor (capability matrix, live sandbox validation). No native text or
  shape layers: titles and maps are overlays rendered by an engine.
- **fablecut**: render-validated on the 45 s benchmark in 16:9 and 9:16 (native titles, shapes, transitions, matte,
  audio; project round-trips through the editor). Hand editing in the UI and bit-reproducibility are not demonstrated.
- **kdenlive-mlt**: the headless `melt` render is render-validated. Opening the project for hand editing is not
  reliable (the GUI crashed in the audio path in 3 of 5 opens); treat it as a render recipe. The duck was never
  confirmed audible.
- **web-render**, **kit-swift**, **ffmpeg-composite**: engines. They produce rendered overlays or baked joins and
  stems, editable only through retained sources. A whole-film ffmpeg composite is not built.
- **resolve-import**: researched only. Free-edition scripting has been unavailable since Resolve 21.1, so it is a
  manual import target: a person imports the FCP7 XML by hand. It is never driven and cannot be selected.

## Discovery and planning (`scripts/backend_plan.py`)

```sh
python3 scripts/backend_plan.py discover [--json]
python3 scripts/backend_plan.py plan --production EDIT.json [--prefer ID] [--change-backend "reason"] [--assume ID,ID]
python3 scripts/backend_plan.py select ID --project ROOT [--change-backend "reason"]
python3 scripts/backend_plan.py show --project ROOT
```

`discover` reads PATH, the application folders (`/Applications`, `~/Applications`, or `SPLICE87_APP_DIRS`) and the
environment (`SPLICE_WEB_BROWSER`, `SPLICE87_FABLECUT_DIR`). It launches no application and runs only a bounded
`--version` on command line tools (a GUI app's own executable is never run; Kdenlive's bundled `melt` is). It cannot
tell whether the Premiere connector is up: `session.py preflight` does that, and launches Premiere.

`plan` is negotiation, not a lowest common denominator. The primary backend (an editor or compositor) takes every
operation it can realise itself; the rest go to the best available engine as an overlay the primary places; whatever
no one can do is refused with the reason each backend gave. Operations below `--min-validation` (default
`implemented`) are not offered, and an element whose recorded `editability` would drop is refused rather than
degraded. Exit 0 all resolved, 4 some refused, 3 refused outright. `--assume` plans for a backend you have not
installed yet and says so.

A production's backend is recorded in `editing/backend.json`, written only by `select`. `plan` never writes. A
different recorded backend is never replaced silently: `select` and `plan --prefer` both refuse unless
`--change-backend "reason"` is given, and the reason and the old choice are kept in `history`. If the recorded backend is
not installed, `plan` refuses; it does not fall back to another.

`splice.py doctor` shows the discovered backends in plain words (ready, not installed and why it matters, a recommended
strategy) and stays read-only; `splice.py status` shows the production's selected backend when one is recorded.

## Not in this change

The benchmark generators (`fablecut_project.py`, `kdenlive_*`) stay in the independence branch; moving them into
`scripts/` as adapters is the next change, and adapters are what will let `plan` result be built rather than only
planned. Until then `plan` decides and explains; it builds nothing.

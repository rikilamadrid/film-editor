# Storage planning

Short films were using far more internal disk than their length suggests. This page records where the space goes, what changed and what is not yet done.

## Where the space goes (one 1080p30 documentary, measured)

| Category | Size | Cause |
|---|---|---|
| Graphics | 5.6 GB | Every animated card is a ProRes 4444 render with alpha: about 43 MB/s (688 MB for 15.9 s), so a 16 s card is about 690 MB |
| Superseded exports | 4.0 GB | Every earlier version is kept in full |
| Source | 1.8 GB | Original media (kept) |
| Current exports | 1.1 GB | The deliverables (kept) |

Adobe's own caches were small here (about 1.7 GB), so the cache was not the main cost. The large items are the intermediates SPLICE 87 renders itself, plus kept versions. Adobe's published guidance is to put media cache and scratch on a fast drive separate from the system disk, to edit with proxies and to keep the system volume from filling. That guidance was not re-read for this change; check it against the current Adobe help pages before relying on it.

## What changed

- `scripts/storage_plan.py` estimates a job (only the ProRes 4444 rate is measured; the others are labelled assumptions) (`estimate`), reports bytes per category (`report`), plans which superseded versions to retire (`retention`), and moves files into a manifest-backed holding folder (`hold`) that `restore` reverses. It deletes nothing and never overwrites on restore.
- A job that declares its workload is gated by a requirement sized to that job: 20 GiB of OS headroom plus 1.25 times the estimated output and scratch. The 60 GiB floor still applies to every job that declares no workload.
- Volumes for production files, scratch and media cache are read from `$SPLICE87_HOME/storage.json` or `SPLICE87_PRODUCTION`, `SPLICE87_SCRATCH`, `SPLICE87_MEDIA_CACHE`. That file is personal and never belongs in the repository.
- `spec_key`, `reuse` and `clone` give a render a content address (spec bytes plus kit version), find an existing render with that address, and copy it as an APFS clone that costs no extra space.

## Per-agent accounting and safe cleanup (`scripts/resource_ledger.py`)

Root cause of the large temporary files: every session wrote wherever was convenient, with no owner, no budget and no record, so nobody could say whose files were disposable and nothing stopped two jobs claiming the same free space.

- `scratch_for(agent, production)` gives each agent its own scratch folder with an owner marker. `account` reports bytes by production and agent with the owner state.
- `reserve` / `release` keep one shared, locked ledger of claimed space per volume. A claim that would leave less than the headroom after all other live claims is refused; claims from dead processes expire.
- `sweep` plans disposable bytes only from roots whose owner process is gone and whose marker is stale (6 h). A running owner, a recently touched marker, or a folder with no marker is never swept. Files named in an editable project (`.prproj`, `.aep`, `.psd`, `.jsx`) are protected. `--hold-to` moves files into a holding folder that `restore` reverses; nothing is deleted.
- `graphics` plans older versions of the same graphic (`name_v01`, `name_v02`) beyond the newest one, minus any version a project references. On the On the Road production it found 63 older versions all referenced by editable projects and only 0.99 GiB releasable, so retiring versions alone does not fix that production's 13 GB of graphics. The saving there has to come from rendering less (cheaper codec for opaque cards, stills for static cards).

## Measured: a cheaper codec is not a free saving

A 4 s sample of an opaque-looking full-frame plate (ProRes 4444, 12-bit 4:4:4 with alpha) was re-encoded as ProRes 422 HQ: 173 MB became 116 MB (33 % smaller), but the result differs from the original by only 36.9 dB PSNR, and 4:2:2 subsampling softens coloured type edges. That is not a no-loss change, so SPLICE 87 keeps 4444 for graphics and does not switch codec automatically. Real savings have to come from rendering fewer and shorter intermediates, reusing renders by content address, and holding superseded versions.

## Measured: lightweight Adobe jobs on a 43 GiB-free system volume

| Job | Old rule | New requirement |
|---|---|---|
| Photoshop cover or After Effects project build | refused (60 GiB) | allowed (needs 21.9 GiB) |
| 16 s After Effects alpha card | refused (60 GiB) | allowed (needs 21.0 GiB) |

## Not done

- Nothing yet chooses a cheaper codec automatically: opaque cards could be ProRes 422 HQ and still images need no movie. The rates for those codecs are in the table but only the 4444 figure was measured here.
- Lightweight script jobs (After Effects project builds, Photoshop covers) and the After Effects render declare their workload, so they need about 22 GiB free instead of 60. Other callers and the content-addressed cache are not wired yet.
- Agents are not yet required to use `scratch_for`; the ledger works for those that do, and sweeps never touch folders without a marker.
- No external SSD was available to test, so the configured-volume path is unit-tested only.
- Proxy workflows for Premiere are not implemented.

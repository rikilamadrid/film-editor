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

## Not done

- Nothing yet chooses a cheaper codec automatically: opaque cards could be ProRes 422 HQ and still images need no movie. The rates for those codecs are in the table but only the 4444 figure was measured here.
- Render callers do not yet pass a declared workload or use the content-address cache; only the gate and the tools exist.
- No external SSD was available to test, so the configured-volume path is unit-tested only.
- Proxy workflows for Premiere are not implemented.

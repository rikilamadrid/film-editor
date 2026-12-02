# AME 27 file-queue candidate

Status: **experimental, uninstalled and unverified in Media Encoder**. The repository contains a concrete plain-JavaScript UXP panel and a Python preparation/coordination tool. Offline tests exercise its protocol against AME/UXP doubles. They do not prove that the host loads the panel, grants the selected-folder permissions, accepts an EPR, encodes a file or emits the documented events.

The bounded task is one small `.mov` file to a fresh `.mp4` in the same dedicated working folder, using an existing operator-reviewed `.epr`. It does not import projects or use Premiere Dynamic Link; the installed Premiere 26 / AME 27 mismatch is outside this file-only path. It enqueues **without starting** rendering. All complete-queue control remains manual and coordinated.

## Reviewable artifacts

- `assets/adobe/ame-uxp/manifest.json`: manifest v5, host `ame` ≥27.0, selected-folder filesystem permission only. No network, clipboard, process-launch, code-generation or full-filesystem permission.
- `controller.js`: strict request validation, bounded input fingerprint checks, one attempted enqueue, immutable observations and host-status monitoring.
- `sha256.js`: dependency-free selected-file fingerprints; no assumption that UXP implements Node crypto or WebCrypto digest.
- `panel.js` / `index.html`: choose one folder, enqueue once, read status. No embedded service or remote content.
- `scripts/adobe_ame.py`: `package`, `prepare`, `arm`, `inspect`. None launches an application, installs a plugin or changes Developer Mode.

```sh
python3 scripts/adobe_ame.py package --out /tmp/ame-panel-candidate
python3 scripts/adobe_ame.py prepare --folder "$JOB_FOLDER" --id route-v01 \
  --source source.mov --preset local-h264.epr
# Only after independent review, required host-setting approval and application coordination:
python3 scripts/adobe_ame.py arm --folder "$JOB_FOLDER"
python3 scripts/adobe_ame.py inspect --folder "$JOB_FOLDER"
```

`package` copies the five plain source files to a fresh review folder and prints their hashes; there is no build or dependency installation. `prepare` expects existing input files already in a dedicated folder and does not copy media. Use the small synthetic route render for a future native test; do not select a personal-production folder. Choose a local export-only preset and inspect its publishing options before any manual queue start. This panel does not inspect or disable native AME publishing settings; its own lack of network permission does not constrain the host application's features.

## Exact official host setup, still a permission gate

Adobe's [AME development setup](https://developer.adobe.com/media-encoder/uxp/get-started/developer-tools/) currently requires AME ≥27.0 and UXP Developer Tool ≥2.2.1.18. AME's Developer Mode is separate from UDT's; both need enabling. Adobe specifies opening AME, selecting **Edit > Preferences > Plugins > Developer mode**, then restarting AME. On macOS, use the application's actual Preferences menu if its menu placement differs; this UI has not been verified locally. Wait until startup finishes and confirm UDT offers Load for the running host.

After the director authorizes these setting changes and application access, use **Add Plugin** in UDT, choose the generated candidate's `manifest.json`, and use **Load**. Adobe's [panel loading instructions](https://developer.adobe.com/media-encoder/uxp/get-started/samples/render-queue-panel/) place the panel under **Window > UXP Plugins**. This candidate uses plain JavaScript and needs no sample-repository clone or npm build. Avoid Load & Watch for the initial test: a reload during submission is deliberately treated as a possible interruption. No setup step above has been performed by this workstream.

## File request and output boundaries

`ame-request.json` has an exact schema (`splice87/ame-file-job`, schema 1): lowercase slug ID, direct filenames `source`, `preset`, `output`, plus size, modification time and SHA-256 for each input. Output is always `<id>.mp4`. Directory traversal, absolute filenames, symlink inputs, unknown fields, existing output and unbounded fixtures are refused. The candidate limits source size to 256 MiB and preset size to 1 MiB. Prefer a few-MiB fixture for native validation; the panel buffers each selected file for hashing, so this is not a production-scale ingest system.

The root checks bytes when preparing and arming. The panel checks selected-folder native path, file type, metadata, `lstat` symlink information and SHA-256 again before enqueue. Request and authorization must match exactly. It uses only selected folder handles; it does not search the machine for presets or media. Existing files are never intentionally overwritten; generated event files use unique increasing names with overwrite disabled. A matching request does not authenticate who created its content: this is a cooperative local protocol for the root operator, consistent with the existing session model.

## Application lease and interruption contract

`arm` requires the registered root environment, checks the 60 GiB free-storage floor on the work volume and internal volume, and takes the same `media-encoder.operation.lock` used by the shared transport. It refuses **any** existing `leases/media-encoder.json`, including stale/uncertain records. It writes a persistent AME lease and a matching generation into the working folder's authorization. Nothing has been submitted at this stage.

The panel cannot read the global runtime directory under its selected-folder permission. It consumes the root's authorization as a capability; the root must retain its AME lease while that authorization is usable. The plugin never releases the lease, including on completion, failure, unload or crash. Do not remove the global lease or reuse the folder while the panel could still act. Multiple panel instances, unsupported manual lease deletion and other noncooperating application control are outside this cooperative contract.

Immediately before its only host mutation, the panel durably writes `ame-submission-attempt.json`. Any existing attempt blocks another enqueue, even if a receipt is missing. A lost Promise response or partial observation means **uncertain**, never permission to replay. Once a response is saved, a panel reload can recover the recorded host job/group IDs and observe them; it cannot resubmit. Truncated JSON or an unresolvable ID requires operator investigation. The UXP create/write sequence has not been proved to be an atomic cross-process claim; one root and one panel instance are required. No claim of exactly-once host execution is made.

There is no automatic lease-recovery/release command in this candidate. After the root verifies the application is idle, checks the actual job outcome, completes independent QA and reconciles the recorded generation with shared coordination, it may close out its lease under the existing manual recovery procedure. Never reclaim by age or dead PID. A reviewed asynchronous recovery/release implementation is still needed before autonomous production delivery.

## Host API scope and observations

The only mutating host API is `await RenderQueue.enqueueFile(sourcePath, presetPath, outputPath)`. Adobe documents it as adding a job **without starting** the queue. The returned job ID, group ID and output path are checked and persisted. [Render Queue](https://developer.adobe.com/media-encoder/uxp/media-encoder-api/render-queue/) is public beta since 27.0. Its start/stop/pause operations affect the queue; this candidate omits them because isolation from unrelated queued work has not been established.

The panel requires a stopped queue before enqueueing. That is not proof the queue is empty. The root must inspect **all queued work and the selected local-only preset** before manually starting it. No unrelated jobs are removed, reordered, stopped or skipped by this code.

[RenderJob](https://developer.adobe.com/media-encoder/uxp/media-encoder-api/render-queue/render-job/) documents status, percent progress, progress message, error text and logs. These are stored in immutable `ame-event-NNNNNN.json` snapshots. Done, warning, failed, stopped and skipped are labelled `host_*`, never independently verified. Unknown/invalid handles are uncertain. Observations are collected on the panel's status button and selected host events; this is not a continuous progress stream.

The [queue-instance event contract](https://developer.adobe.com/media-encoder/uxp/media-encoder-api/render-queue/render-queue-instance/) requires subscription before listeners. The panel subscribes to next-job, source-created, encode-complete and audio-preprogress events and filters callbacks to its recorded job ID. It persists a current job snapshot rather than treating an encode-complete notification alone as success. A stale snapshot is not a live host query: Python `inspect` reads recorded files only.

## Existing delivery QA

Do not change `adobe_delivery.py` records from plugin callbacks. The root transfers an observed, matching host job ID into the existing journal with explicit observation evidence, then uses its independent ffprobe/full-decode/export-QA workflow after the host has finished. If its required `sequence` field is used for this file-only workflow, label it `External file: source.mov` as provenance, not as a claimed Premiere sequence.

Host `done`, an output filename, progress 100 or a receipt cannot establish a delivery. Current journal freshness checks and final editorial/audio review remain required. Private working folders contain machine paths, host logs and IDs; none belongs in public contributions.

## Evidence and remaining blockers

`python3 tests/test_adobe_ame.py` passes eight Python scenarios and one Node-driven multi-scenario host-double test. It covers preparation without app calls or media duplication, output/version/path protections, preset drift, persistent lease conflicts, unauthorized arming refusal, manifest permission scope, matching observation generations, enqueue-only calls, progress and host failure, interrupted responses, reload replay refusal, stopped-queue gating, missing symlink API, same-size input hash drift and SHA-256 agreement with Node across padding boundaries. These prove offline behavior only.

The official [shared filesystem reference](https://developer.adobe.com/photoshop/uxp/2022/uxp-api/reference-js/modules/uxp/persistent-file-storage/storage) documents folder selection, entry handles, binary reads and `lstat`, but warns some Stats methods may be unsupported. This adapter fails closed if symlink/type methods are absent. AME-specific selected-folder permissions, `lstat` behavior, event timing, native input/preset acceptance, output naming, actual progress/failure and UDT loading are all **unverified**. The [manifest reference](https://developer.adobe.com/uxp/guides/explanation/concepts/manifest/) establishes `ame`, manifest v5 and `localFileSystem: request`; it does not prove this installation can load the package.

Before raising capability status, obtain the required manual setting permission, load the reviewed package in the coordinated host, use one tiny synthetic MOV and an existing export-only preset, observe enqueue, inspect/start the complete queue manually, verify the MP4 independently, and test a real host failure plus reload reconciliation. Fully autonomous batch delivery remains incomplete.

## Independent review (2026-12-02)

An independent read-only review found no replay, double-submit, traversal or symlink-escape path. Fixed: a failed event write no longer blocks later records; host job and group IDs are saved before the receipt is judged; the output-exists check ignores case; `arm` hashes the exact bytes it parses and makes the source and preset read-only; `application_operation` refuses `media-encoder`; the callback-filter test now waits for the write and also covers a matching job.
Still open: the root must re-hash the source and preset against the request during output QA (the binding otherwise holds only until the host reads the files); the delivery journal does not yet verify the AME folder's generation and job ID (`--ame-folder`); `inspect` is noisy while the panel is mid-write. Not judgeable without the real host: the `mediaencoder` module shape, sync or async status calls, event payloads, `lstat` and `nativePath` behaviour under the selected-folder permission, and AME's own output naming.

## Native load attempt (2026-12-02): blocked, diagnosed from the installation

Installed: Adobe Media Encoder 2027, 27.0.0 build 72 (meets the documented minimum 27.0); UXP Developer Tools running with its service on 127.0.0.1:14001. Loading the manifest failed with `ERR3_LOADFAIL` ("Host Application specified is not available"). UDT's own log shows that **only Photoshop 28.0.0 ever connected to its service; Media Encoder never did**, although it was running with its queue empty. AME's Preferences has no Plugins category, and the Developer mode switch the official page describes does not exist in this build's UI. The AME binary does contain the UXP host (extension scanner, plugin loader), so the runtime is compiled in but not exposed or enabled in this build. No preference keys for UXP or developer mode exist in `com.Adobe.Adobe Media Encoder.27.0.plist`. The manifest is not the cause: the host never reached the compatibility check. Nothing was reinstalled, upgraded or reset.
Options: (a) update Media Encoder (or install its beta) through Creative Cloud, which needs approval and a Premiere 26 / AME interoperability check; (b) skip UXP and validate delivery through a supported route that needs no plugin (a Media Encoder watch folder with an Adobe preset, or Premiere's own queue to AME). The panel stays unverified until (a).

# Wave 02 - FableCut as a SPLICE 87 editing backend (connectivity test)

Date: 2026-12-05. FableCut 1.23.1 (MIT), Node v26.5.0, macOS arm64, ffmpeg (Homebrew), Google Chrome 158.
Tags: [RAN] executed here and observed; [NOT RUN] not attempted. Fixtures: synthetic `fixtures-w02` only.
Outputs: `/Volumes/WORKPRINT87/04 - Production Scratch/SPLICE87 Independence/benchmark-001/w02-fablecut/`.

## Verdict: PASS (for the minimal connectivity test)

One generated `project.json` loaded without per-clip calls, round-tripped through the editor, and rendered headless to a valid 1080p MP4 in which title, photo move, crossfade, music fades and duck are verifiable. Caveats are in "Failed / workarounds".

## Setup and security findings
- Copy: `rsync -a --exclude .git --exclude '._*'` to `~/Workspace/personal/splice87-lab/fablecut` (39 MB). Data dir separate: `FABLECUT_DATA_DIR=~/Workspace/personal/splice87-lab/data`.
- `package.json`: zero dependencies, no `preinstall/postinstall/install` scripts, only `start` and `test`. No lockfile exists. So **no `npm ci`/`npm install` was run; `node_modules` = 0 bytes**. No build step. No browser downloaded (system Chrome used).
- Network/telemetry grep of the `*.js`: no telemetry/analytics. Outbound calls exist only on user-triggered features: Openverse (`music.js`), jsdelivr CDN for MediaPipe bg-removal (`app.js`) and transformers.js transcription (`transcribe.js`), Google Fonts for font names not in `library/fonts` (`app.js`), `import-url`. None triggered; the title uses bundled "Bebas Neue". Not verified at packet level (no network capture), only by source reading and by using none of those features.
- Server bound with `HOST=127.0.0.1 PORT=7788` (default host is already 127.0.0.1). Verified listening via `lsof`. Chrome CDP port 9333 bound to 127.0.0.1, temp profile, closed afterwards. Server stopped at the end; `lsof`/`pgrep` empty.
- Disk: clone 39 MB, node_modules 0, Chrome profile dirs 17 MB, data dir 42 MB (media + exports), deliverables dir 38 MB.

## Tools
- `tools/independence/fablecut_project.py` (stdlib; optional ffprobe for media duration/size and `in+duration` window check). One atomic write (tmp + replace). Run: 0.41 s wall, 31 MB peak RSS (`/usr/bin/time -l`).
- `tools/independence/fixtures/w02_edit.json` neutral edit list: 3 tracks (V1, V2, A1); clip_a 0-4, clip_b 3-7 (1 s overlap = crossfade), photo_a 7-11 with keyframed scale 1.0 to 1.3 and pan_x -0.08 / pan_y +0.05 (fractions of the frame), clip_c 11-14 (in 1); title "SPLICE 87" 0.5-3.5 (entrance slide_up 0.6, exit fade 0.5); music 14 s, -6 dB, fade-in 1, fade-out 2, duck -12 dB under clip_a (attack 0.3, release 0.6). No FableCut vocabulary in the file; the generator maps names and units (fractions to px, `crossfade` to fade in+out with `curve:power` on an overlap).
- Mapping details worth reusing for Kdenlive: transitions are expressed as overlap + duration, keyframe times are clip-relative seconds, ducking is explicit keyframes in dB (no analysis needed).

## Results per step
1. Generate: [RAN] 6 clips, 5 media, revision 1 (`project.generated.json`).
2. Load and read back: [RAN] Server started on the data dir; `GET /api/project` and MCP stdio (`fablecut_get_project`) return the document. Semantic compare (`cmp_semantic.py`): 6/6 clip ids, all start/in/duration, all keyframes (scale, x, y, volume, duck), transitions, text props equal; 0 missing/changed fields. Editor tab (headless Chrome driven over CDP) reported `project.clips.length == 6`, tracks V2/V1/A1, `connected:true`; screenshot `ui_loaded.png`/`ui_edited.png` shows the title, V1 clips with the transition box on c_b, the music keyframe envelope on A1.
3. Save and reload: [RAN] In the loaded editor tab I added a marker (`project.markers.push` + the editor's own `scheduleSave()`), which PUT the file (revision 1 to 2 on load, 3 after the edit). Compare generated vs saved: 0 missing/changed; the editor only added defaults (about 80 default props per clip, `folderId`, probed `size`/`bitrate`) and reordered tracks to V2,V1,A1. Server restarted, `GET` again: byte-for-byte equal to the saved file (`reload identical: True`). Extras: later the doc was PUT back after an aux render (see 4) and compared again: 0 missing/changed.
4. Headless render: [RAN] `POST /api/export/request {where:"headless"}`, polled `/api/export/job`. Output `w02_render.mp4`: H.264 1920x1080 30 fps, 420 frames, duration 14.000 s; AAC 48 kHz stereo 13.994 s; 13.9 MB (default `delivery` profile, crf 18). Frame samples (`f_*.png`, `contact.png`, `photo_move.png`):
   - t=0.2: no title (correct, title starts 0.5). t=0.8: title entering from below (partly visible). t=2.0: "SPLICE 87" in Bebas Neue, clearly visible.
   - t=3.7: clip_a (colour bars) mixed with clip_b (mandelbrot): crossfade visible. t=5.5 clip_b only.
   - Photo move: the PNG is a low-contrast RGBA gradient, so the move is subtle to the eye. I measured a feature edge on row y=300: x=1178 (t=7.05), 1140 (t=9.0), 1102 (t=10.9). Predicted from my keyframes (scale about centre + x offset): 1135 and 1093. Matches within 5 to 9 px; direction and magnitude correct. Not a fully independent check (model fitted from the first frame).
   - Audio (aux render, video audio muted, `w02_musiconly_aux.mp4`, RMS per second in dBFS): `-57.4, -52.6, -52.6, -52.6, -42.8, -40.6 ... -40.6, -42.9, -51.3`. That shows fade-in in second 0, a flat -12 dB duck over seconds 1-3 (-52.6 vs -40.6), release ramp at 4.0-4.6 s, and fade-out in the last 2 s. This confirms the duck is applied, but as written from my keyframes, not detected from clip_a's audio.
   - Title exit fade and the photo scale at the cut frame were not separately inspected [NOT RUN].
5. Measurements (`/usr/bin/time -l`):
   | run | wall | peak RSS |
   |---|---|---|
   | generator | 0.41 s | 31 MB |
   | CDP load+edit+save session (node driver, Chrome child) | 10.1 s | 329 MB |
   | server + first headless export (cold) | export job 13.2 s | not captured (my `pkill` killed the `time` wrapper) |
   | server + second headless export, timed server lifetime 12.2 s | export job 10.1 s | 990 MB (server plus headless Chrome child) |
   Export speed is about 1.4x real time for 14 s of 1080p30 on this machine.
   - Calls: about 25 HTTP/REST calls (GETs, 3 PUTs, 4 export requests plus polling), 3 MCP stdio calls (initialize, status, get_project), 1 CDP session. **Render passes: 3** (deliverable, aux music-only, timed repeat; 3 completed, 0 failed).
   - Manual interventions: none inside FableCut. Own fixes: generator wrote `fps`/`codec` onto the PNG (fixed); my restore PUT hit a 409 because the export tab had bumped the revision (re-sent with the live revision +1).
6. Failed / workarounds:
   - There is no CLI "open, save, close" for the editor. Step 3 needed a browser tab; I drove Chrome headless over CDP using FableCut's own globals (`project`, `scheduleSave`). That relies on internals of `app.js`. A plain `PUT /api/project` does not exercise the editor's save path.
   - `fablecut_status` via MCP reported "Editor server FAILED TO START (port 7777)" because MCP assumed the default port in my env; reading the project still worked through the file. Not investigated further.
   - Re-rendered output is not frame-identical between two runs (framemd5 differs), even with an unchanged project. Cause not investigated (could be encoder or video decode timing). Note for determinism claims.
   - The first export after server start is slower (13.2 s vs 10.1 s).
   - Title transition `slide-up` is a canvas-size slide, not a short offset; fine for a test, not tuned.
   - Not covered (outside the minimal plan): masks, mattes, blend, SVG, buses, audio fx, auto-duck from analysis, 300-clip stress, A/V sync measurement, `fablecut_frame` comparison.

## Reproduce
`python3 -I tools/independence/fablecut_project.py tools/independence/fixtures/w02_edit.json --media-dir <data>/media -o <data>/project.json`, then
`FABLECUT_DATA_DIR=<data> HOST=127.0.0.1 PORT=7788 FABLECUT_CHROME=<chrome> node fablecut/server.js`, `POST /api/export/request {"where":"headless"}`.
Scratch helpers in the deliverables dir: `cmp_semantic.py`, `cdp_driver.mjs`.

# Wave 02 - Kdenlive + MLT as an editing backend (minimal connectivity test)

Date 2026-12-05. Verdict: **PARTIAL**. The render path passes. The editable-project path opens in the GUI but is unstable.
Outputs: `/Volumes/WORKPRINT87/04 - Production Scratch/SPLICE87 Independence/benchmark-001/w02-kdenlive/`
(w02.generated.kdenlive, w02.mp4, frames/, gui*.png, logs, w02.saved.kdenlive, w02_saved.mp4).
Generator: `tools/independence/kdenlive_project.py` (stdlib, one write). Input: the shared `tools/independence/fixtures/w02_edit.json` (other agent's file, used unchanged).

## 1. Setup and verification
- Source: `https://download.kde.org/stable/kdenlive/26.08/macOS/kdenlive-26.08.3-arm64.dmg` (141 MB). kdenlive.org/download links to it.
- Published checksum `<dmg>.sha256` fetched from download.kde.org: `22b385f1...6d71e`. Local `shasum -a 256` matches exactly.
- `codesign -dv --verbose=2`: Developer ID Application: K Desktop Environment e.V. (5433B4KXM8), hardened runtime, Mach-O thin arm64, timestamp 2026-11-06.
- `spctl -a -vv`: accepted, source=Notarized Developer ID. `codesign --verify --deep --strict`: clean.
- Installed by `cp -R` to `~/Applications/Kdenlive.app` (no sudo). Nothing else installed; no brew.
- melt: bundled `Contents/MacOS/melt` = MLT 7.43.0 runs as-is (own plugins, Qt6 titles, qtblend, kdenlivetitle all present), so brew was not needed.
- Disk: Kdenlive.app 601 MB, dmg 141 MB (left in `/private/tmp/kdl_dl`, deletable), Kdenlive caches/config ~0.3 MB.

## 2. Generator and headless render (PASS)
Layout: MLT tracks 0 black, A1 music, A2 (empty; clip audio stays on the video tracks), V1, V2. Each track is a tractor of two playlists.
- Same-track crossfade c_a/c_b: Kdenlive "mix" structure (overlapped head of c_b as a `kdenlive:mixcut` cut on playlist 1, tail on playlist 0, luma `dissolve` + audio `mix` in the track tractor).
- Photo move: clip-level `qtblend` filter, `rect` keyframes (scale 1.0 to 1.3, pan), cover fit from the real PNG size.
- Title: `kdenlivetitle` producer (xmldata) plus a `qtblend` filter whose rect/opacity keyframes give a slide-up entrance (0.6 s) and a fade exit (0.5 s).
- Music: `volume` filter with `level` dB keyframes combining -6 dB gain, 1 s fade in, 2 s fade out and a duck of -12 dB under c_a (attack 0.3, release 0.6).
Render: `melt w02.kdenlive -consumer avformat:w02.mp4 vcodec=libx264 acodec=aac pix_fmt=yuv420p`.
- ffprobe: h264 1920x1080 30 fps yuv420p + aac, 14.016 s (edit list is 14.0 s), 11.2 MB.
- Frames (looked at): 1.5 s title "SPLICE 87" visible, centred, white; 3.5 s clip_a/clip_b dissolve mid-blend; 7.1/9.0/10.9 s photo frames differ (md5 differ, PSNR 29 dB between first and last). The motion is subtle because photo_a.png is an alpha gradient over black.
- Audio: music-only sections measure -39.6 dB at 9 s and -73.6 dB at 13 s (fade out); source music is -31.5 dB. The duck keyframes are in the XML (`0=-60;30=-18;120=-18;138=-6;...`), but I could not isolate the music under the clip audio in the mix, so the duck audibly working is NOT verified.
- Not verified: "within 1 frame" parity with Kdenlive's own render (Kdenlive render never run).

## 3. Kdenlive GUI (PARTIAL)
Launched `Kdenlive.app/Contents/MacOS/kdenlive FILE`, stderr captured. Accessibility works here, so AppleScript clicks, Return and cmd-S worked without a human.
Iterations (each found by reading the "Clip Problems" dialog, Project Notes and stderr):
1. Timeline clips deleted: "Timeline clip (chain_x) without bin reference found and removed". Timeline entries must reference the bin producer (same id as the main_bin entry), not private copies. A title producer used directly in the timeline survived, which showed the rule.
2. Filters and transitions dropped as "Effect/Transition Remove": `kdenlive_id` must be a `<property>`, not an XML attribute; luma transition id is `dissolve`; panner effect id is `audiopan`.
3. Remaining dialog: "Title Font: Bebas Neue not found, placeholder Helvetica" (genuine; font not installed). No "project damaged" or version-upgrade dialog at any point.
4. Final generated file: opens, bin lists clip_a/b/c, music.wav, title; timeline V1/V2 show clips, mix recognised in the log ("CLIP HAS END MIX WITH"), project monitor renders a frame, length 13:29. Screenshot `gui11.png`. Audio tracks A1/A2 are below the fold of the default small window; A1 clip presence not visually confirmed.
5. cmd-S works (Kdenlive writes `w02_gui_backupN.kdenlive` and shows an "Information" dialog about the backup). Saved file 81 KB vs 16 KB generated.
Saved-vs-generated diff (`w02.saved.kdenlive`): nothing dropped (all property names kept, rect/level keyframes intact; volume keyframes rewritten as timecodes `00:00:01.000=-18`). Kdenlive added ~95 property names (meta.media.*, kdenlive:docproperties.*, ids), turned `mlt_service`/`kdenlive_id` attributes into ids + properties, added 2 filters (5 volume vs 3) and rewrote mix transitions (5 became 3). Rendering the saved file: 14.037 s, PSNR 31 dB against the generated render (not frame-identical; cause not investigated).
**Instability:** Kdenlive segfaulted (EXC_BAD_ACCESS in `mlt_frame_get_audio` -> libmltcore, null pointer) in 3 of 5 opens, including the reopen of its own saved file (crash ~10 s after load, `w02_reopen`). The one stable session ran ~77 s and quit cleanly. Cause not isolated (suspects: my sequence-level audio `mix` transitions for video tracks, or filters). So "quit, reopen, edit persists" is NOT achieved.
Not done: nudging a clip by hand and re-saving; checking A2/A1 visually.

## 4. Measurements
| run | wall | peak RSS |
|---|---|---|
| melt render, first correct (14 s) | 9.48 s | 1.66 GB |
| melt render, final generator | 8.38 s | 1.47 GB |
| melt render of Kdenlive-saved file | 7.48 s | 1.55 GB |
| Kdenlive GUI session (includes waits) | ~77 s | 1.02 GB |
- Commands: about 75 tool calls overall. Render passes with melt: 8 (two had a 52 s duration bug, see below; one on the saved file). GUI launches: 8.
- Manual interventions by a human: 0. Scripted UI actions: one "Start Normally" click after each force-kill (Kdenlive shows a crash-recovery splash), Return to dismiss Clip Problems, cmd-S.
- Disk: ~745 MB (see section 1).

## 5. Findings and gotchas for SPLICE 87
- `melt file.kdenlive` plays the LAST producer/tractor in the file, not the `producer=` attribute: put `main_bin` before the project tractor, otherwise it plays the bin (52 s here).
- Offscreen Qt titles work under `melt` on macOS with no env vars; missing fonts only log a warning.
- Kdenlive's loader is strict about ids: timeline producer = bin producer id, entry carries `kdenlive:id`; `kdenlive_id` as property; effect ids come from `Resources/effects/*.xml` and `transitions/*.xml` (`dissolve`, `mix`, `qtblend`, `volume`, `audiopan`).
- Single-instance handoff can send a new file to an already-running Kdenlive. Confirm the disposable test owns its process and session before continuing. Leave any unowned instance alone and defer the GUI check until it can run in isolation.

## 6. Verdict: PARTIAL
- PASS: install and verify, one-write generator, headless melt render with all required features (except the audible duck check).
- PARTIAL: file opens as an editable timeline and saves, but the GUI crashes intermittently in the audio path, and the reopen of the saved file crashed.
- Next: bisect the crash (remove video-track `mix` transitions, remove `volume` keyframes, separate A2 audio), then re-test reopen and a manual nudge.

## 7. Crash bisect (BLOCKED, no fix made)
Date 2026-12-05. Bisect scratch: `.../w02-kdenlive/bisect/` (v0.kdenlive = unchanged generator output, per-launch .err/.out).
The macOS session was screen-locked (`IOConsoleLocked=Yes`; screencapture returns a black frame, System Events cannot reach Kdenlive windows). Locking or unlocking is a system setting I may not change, so no GUI could be driven and no real bisect was possible.

| launch | file | wait | outcome |
|---|---|---|---|
| v0_1 | unchanged generator output | 40 s | alive, no crash report |
| v0_2 | same | 25 s | alive |
| v0_3 | same | 25 s | alive |
| v0_4 | same | 25 s | alive |
Before (section 3, unlocked session with scripted clicks): 3 of 5 opens crashed. After: no change was made; 4 of 4 idle opens survived, but this does NOT show the crash is gone: with a locked screen the monitor most likely never renders or plays audio, so the audio path that crashes is probably not exercised. The earlier crashes also followed UI actions (Return to dismiss the Clip Problems dialog, cmd-S).

Evidence from Kdenlive's crash reports (`~/Library/Logs/DiagnosticReports/kdenlive-2026-12-05-170953.ips`, `-171257.ips`): both are SIGSEGV, KERN_INVALID_ADDRESS 0x40 (null struct member), in `pthread_mutex_lock <- mlt_properties_get <- libmltcore.so <- mlt_frame_get_audio`, the audio chain alternating `libmltnormalize.so` (which hosts the `volume` filter) and `libmltcore.so` (hosts the `mix` transition and `channel`/`panner`-type filters). So the crash is a null frame/property reached through nested volume filters and audio mix transitions, which fits the suspects (the track-tractor `volume` and `panner` filters, plus the sequence-level `mix` on every track including the empty A2 and the two video tracks) but does not separate them. Root cause is NOT confirmed.

Suggested bisect for a session with the screen unlocked (each step 5 opens, with a play/seek action since idle may not trigger it): (1) drop the sequence-level `mix` transitions for tracks 3 and 4 and the in-track audio `mix`; (2) drop the per-track `volume`/`panner` filters; (3) drop the clip `volume` keyframe filter; (4) compare the structure with a natively saved one-clip project. Keep the duck/fade semantics by moving to a dedicated audio track if (1) is the cause.

Verdict stays PARTIAL: render passes, editable project opens, GUI audio-path stability unresolved.

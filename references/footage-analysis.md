# Footage and music analysis

Load this for stage 2 (ingestion and technical analysis), stage 3 (visual review and shot catalogue) and stage 5 (music analysis).

## Ground rules

- **Measurements inform; they never decide.** No clip is rejected, hidden or deleted because of a number. A soft, shaky or dark shot may be the most honest moment in the film. Flag it, explain the measurement, and let story value and the director decide.
- **Local only.** The scripts read the footage through ffprobe/ffmpeg and write only to `<project root>/.film-editor/`. `analyze_footage.py` refuses a cache inside the footage folder; keep every script's output dir under `.film-editor/`. It stops if free space is below `--min-free-gb` (default 2 GB).
- **Viewing is a separate permission.** Opening a frame, contact sheet or audio file in any agent session (Claude Code or Codex) sends it to a cloud model. Do it only if `editing/state.md` records "Cloud visual review: allowed" for this project and this environment. Otherwise work from numbers plus the director's notes (see "Visual review" below).
- **Originals stay untouched.** No proxies, transcodes, renames or copies unless the director asks.

## Workspace

```
<project root>/
  editing/                 documents (brief, catalogue, paper edit, logs, state.md)
  .film-editor/analysis/   analyze_footage.py output (cache, frames, sheets, catalogue)
  .film-editor/music/      music_analysis.py output
  .film-editor/qa/         verify_export.py output
  .film-editor/frames/     Premiere export_frame PNGs (always pass outputPath here)
  exports/                 renders, never overwritten
```

`SKILL_DIR` below means the directory this skill is installed in.

## 1. Technical analysis (stage 2)

Check disk first (`df -h <project root>`). Budget about 6 JPEGs × 30–60 KB per clip, plus small JSON files.

```bash
python3 -I "$SKILL_DIR/scripts/analyze_footage.py" "<footage dir>" "<project root>/.film-editor/analysis"
```

Options: `--only NAME` restricts to files whose name contains NAME; `--force` re-analyses even if cached; `--no-frames` skips JPEGs (fastest, nothing to view); `--min-free-gb N`.

Caching: each clip's result is stored in `analysis/clips/<key>.json`, keyed by relative path, size and modification time. Re-runs reuse it, so analysis happens once per clip. A changed file is re-analysed. The catalogue, ranks, duplicate groups and contact sheets are rebuilt from the cache on every run, in seconds. Speed in testing was about 2 s for 5 short 1080p clips. Expect minutes, not hours, for a typical trip.

Outputs:

| File | Use |
|---|---|
| `catalogue.md` | Objective table; start the footage catalogue from it |
| `catalogue.json` | Everything, machine-readable; `summary` holds orientation and fps counts, non-standard fps, HDR suspects and duplicate groups |
| `clips/*.json` | Per-clip detail: per-shot boundaries, candidate segments, audio |
| `frames/*.jpg` | Up to 6 representative frames per clip, 480 px long side |
| `sheets/sheet_NN.jpg` + `sheets/index.md` | Unlabelled 6×5 contact sheets (this ffmpeg has no drawtext); `index.md` maps cell number to file |

## 2. What the measurements mean

| Measurement | Source | How to read it |
|---|---|---|
| Display size, orientation, rotation | ffprobe, display matrix | Orientation is after rotation metadata. iPhone portrait clips are often 1920×1080 coded with 90° rotation; Premiere honours it (verified) |
| fps, `fps_nonstandard`, VFR suspicion | r/avg frame rate | Non-standard rates (for example 600/19) and VFR need conforming care in Premiere; check motion cadence on those clips |
| Colour tags, `hdr_suspected` | ffprobe | HDR (PQ/HLG/BT.2020) in an SDR Rec.709 timeline needs tone mapping; flag it before the rough cut |
| `blur_median`, Sharp% | blurdetect at 4 fps | Sharp% ranks clips within this project (100 = sharpest). Relative, not absolute |
| Luma avg/p10/p90, exposure flags | signalstats | `dark` < 45, `bright` > 190 (8-bit); "near clip" means p90 ≥ 233 or p10 ≤ 17 |
| `shake_rms_pct`, Steady% | global motion on 160 px frames at 6 fps | High-frequency jitter in % of frame per 1/6 s. Steady% is project-relative |
| `pan_speed_pct_s`, movement | smoothed global motion | `static` < 1.5 %/s, `slow move` < 6, `fast move` above. Intentional pans and walks read as movement, not shake |
| Shots | scdet cuts | Splits a clip where the picture changes abruptly (whip pans, lighting jumps, in-camera cuts) |
| Candidate segments | sharpness + exposure + jitter penalty | Up to three 2–4 s windows per clip that are technically cleanest. A starting point for in/out points, not a selection |
| Crop band | gradient energy | Detail share inside the centred band kept when cropping to the other orientation, against that band's area share (0.32 for 16:9 ↔ 9:16). Detail share well above area share = central subject, safer crop |
| Dup group | dHash at 1 fps | Clips sharing at least half their hashes within Hamming 10: retakes, same spot, same framing |
| Audio LUFS, true peak, silence | ebur128, silencedetect | Usefulness of the native sound (ambience, voices); silence total marks unusable or intentionally quiet audio |

### Caveats established in testing

- **Very dark clips can rank "sharp".** Low contrast fools blurdetect. Treat Sharp% on clips flagged `dark` as unknown.
- **Moving subjects read as camera movement.** A locked-off shot of traffic, crowds or water can show `fast move` or jitter. Shake numbers are evidence for a look, not a verdict.
- **Exposure flags fire on intentional contrast.** Night streets, backlight, silhouettes and test patterns all set "near clip" flags. Decide by eye, or by the director's word.
- **Duplicate groups mean similar, not redundant.** Groups gather same-location takes; choosing between them is editorial. Synthetic tests grouped every clip cut from one texture, which is the intended behaviour.
- **Candidate segments favour stillness.** They will miss the one great moment inside a messy take. Always read them alongside the director's notes.
- Measurements on very short clips (< 1 s) are thin; say so rather than ranking them.

## 3. Visual review and shot catalogue (stage 3)

The catalogue separates two kinds of column:

- **Objective** (from the scripts): file, duration, size, fps, rotation, Sharp%, Steady%, movement, exposure, audio, duplicates, candidate segments, crop band.
- **Subjective** (from looking): content, shot size (ELS/LS/MS/CU/ECU/detail), camera movement intent, light and mood, emotional or narrative value, suitable formats, rating, notes.

Never fill a subjective column from numbers alone. Mark it `?` until someone has looked.

**With cloud visual review allowed** (recorded in `state.md`, scoped to this project): view `sheets/sheet_NN.jpg` first (cheap: 30 clips per image), then individual `frames/*.jpg` only where a sheet is ambiguous. Describe what is visible, not what is assumed.

**Without permission** (the default): give the director the paths to `sheets/` and `index.md` and ask for brief notes per clip or per group (what it is, do they like it, any must-use moments). Alternatively, ask them to tag clips with Premiere label colours or bin names, then read those back with `get_project_items`. Build the subjective columns from their words only, and state the source in the catalogue.

Either way, fill `assets/templates/footage-catalogue.md` in `editing/`, keeping script output and human judgement visibly separate.

### Deeper, optional analysis for films about people and events

For subject identity per used window, whole-shot framing, sound-event discovery of late moments (cheers, laughter) and focused per-frame questions, see `references/subject-and-action.md`. The tools are local: `scripts/frame_sample.py` (one decode pass per clip on a time grid), `scripts/vision_dense.swift` and `scripts/sound_events.swift` (Apple Vision and SoundAnalysis, macOS), `scripts/action_events.py`, `scripts/frame_track.py`, `scripts/subject_qa.py`, and `scripts/vlm_client.py` for an optional local VLM. A catalogue kept in SQLite with WAL must be copied with `sqlite3 SRC ".backup DST"` or opened read-only, never by copying the `.sqlite` file alone.

## 4. Music analysis (stage 5)

```bash
python3 -I "$SKILL_DIR/scripts/music_analysis.py" "<track>" "<project root>/.film-editor/music"
```

Options: `--beats-per-bar 3` for waltz time; `--bars-per-phrase 4` for short phrases; `--bpm-range 50 200`.

Outputs `<track>.music.json` (bpm, beat period, first beat, beats, bars, phrases, loudness sections with LUFS, integrated LUFS) and `<track>.markers.json`, ready for `add_markers` (phrase markers in yellow, section markers in orange; beats are omitted to keep the timeline readable). Only place markers on a duplicate working sequence.

Accuracy in testing (synthetic tracks at 92 and 120 BPM, up to 3 min): tempo within 0.05 BPM; grid within 12 ms (under half a frame at 30 fps), with no drift over 3 minutes. Run time is under a second.

Caveats:

- **Meter and downbeat are assumed, not detected.** The grid assumes 4/4 and 8-bar phrases from the first strong beat. Confirm the downbeat by ear (or ask the director); if it is off, shift by whole beats.
- **Off-beat lock.** Bright off-beat hats can pull a grid half a beat out. The script settles beat against off-beat using kick and bass energy, which worked in testing. On music without a low-end pulse, check whether markers land on the off-beat and shift by half a beat if so.
- **`tempo_confidence` below about 1.5 means no usable grid.** That covers rubato, ambient and beatless music, and long intros. Cut to phrasing and feel instead.
- Section boundaries are loudness changes of at least 4 LU, snapped to bars. They are useful landmarks, not musical form; verse and chorus labels need a listener.
- Never send the track to an external service. The session cannot really listen; at most it could receive audio, which is the cloud permission in `editing/state.md`. Musical judgement comes from the director plus these numbers.

Use the grid to support pacing, not to impose it. Cutting on every beat reads as a montage cliché; see `references/craft.md` for phrasing.

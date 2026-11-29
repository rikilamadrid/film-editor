# YouTube Archive & Creative Remastering

Revisit the films you already published. Film Editor can catalogue your YouTube channel, find the strongest
candidates, look for the original footage on your disks, acquire an authorised copy when no better source exists,
measure what is wrong and what is good in the film, and then restore it, remaster it or reimagine it, in Premiere or
as an FFmpeg preview. It also turns archived films into reels, Shorts, square cuts, trailers and compilations.

You talk to it in plain language; the commands below are what the agent runs for you, shown so you can check them or
run them yourself.

## How it fits together

```mermaid
flowchart LR
  yt[(Your YouTube channel)] -- metadata only --> arch[yt_archive.py<br/>archive manifest<br/>search · recommend]
  disk[(Your disks:<br/>camera footage, projects,<br/>masters, Takeout)] -- read-only search --> acq
  arch --> acq[yt_acquire.py<br/>find originals · fetch · import<br/>provenance]
  acq --> src[(00 - Source/<br/>read-only)]
  src --> rem[remaster.py<br/>assess · plan · preview · build]
  rem -- FFmpeg --> prev[Labelled previews]
  rem -- FCP XML + apply list --> pr[Premiere via the connector<br/>lease holder only]
  pr --> exp[exports/ + verify_export.py]
```

| Layer | Where it lives |
|---|---|
| Archive manifest, details, recommendations, analysis proxies | `~/.film-editor/archives/youtube/<name>/` (or `--archive DIR`) |
| Acquired YouTube copy, recovered masters and Takeout files | `<project>/00 - Source/youtube/<id>/`, `<project>/00 - Source/recovered/<id>/` (read-only) |
| Source ledger, assessment, frames, plans, previews, Premiere package | `<project>/.film-editor/remaster/<id>/` |
| Final exports | `<project>/exports/` (versioned, never overwritten) |

## Supported inputs

A channel URL (`https://www.youtube.com/@name`, `/channel/UC…`, `/c/…`, `/user/…`, optionally with `/videos`,
`/shorts` or `/streams`), a bare `@handle`, a playlist URL, a video URL (`watch?v=`, `youtu.be/`, `/shorts/`, `/live/`,
`/embed/`), an 11-character video ID, or a collection of any of these (several arguments, or `--from-file list.txt`).
Every input is validated and rebuilt into a canonical URL; other hosts, credentials in URLs and anything that looks
like a command-line option are refused.

## Archive discovery

```sh
python3 scripts/yt_archive.py discover @yourhandle --tabs videos,shorts --details 200
python3 scripts/yt_archive.py list --sort oldest
python3 scripts/yt_archive.py list --any "travel trip vacation" --year 2018
python3 scripts/yt_archive.py recommend --for remaster --top 10
```

- **Metadata only.** Nothing is downloaded to build the catalogue. Per video: ID, URL, title, description, date,
  duration, thumbnail URL, resolutions, codecs, frame rates and audio formats, captions and automatic-caption
  languages, chapters, the public most-replayed heatmap, licence, availability.
- **Pagination and caching.** Channels and playlists are read page by page (`--page-size`, `--limit`); details are
  cached per video and only missing ones are fetched; `--incremental` stops at the first page you already have;
  `--refresh` re-reads details.
- **Duplicates.** The same video found through several inputs is one record; likely re-uploads (near-identical title
  and duration) are flagged.
- **Graceful failure.** A private or removed video, a rate limit or a network error is recorded against that video or
  page and the rest continues (exit code 2 for a partial result).
- **Recommendations** weigh technical improvement (resolution, age, measured problems), storytelling potential
  (length, chapters, replayed moments, audience resonance within your archive), short-form potential, source
  availability and a theme, with reasons and an effort estimate. They are measured proxies to start a conversation,
  not verdicts. Progressive levels: metadata → lightweight preview analysis (a small proxy) → deep analysis of the
  chosen film → acquisition and editing.

## Source acquisition and recovery

Priority: **original camera footage → original project or master export → YouTube Studio / Google Takeout download →
authorised YouTube download**. A YouTube copy is a re-encoded delivery file and is never treated as the master.

```sh
# Look for originals on the disks you name (read-only)
python3 scripts/yt_acquire.py find-sources VIDEO_ID --project "/path/My Remaster" --search "/Volumes/Archive" ~/Movies
# Register what you already have (in place, hashed; --copy makes an APFS clone)
python3 scripts/yt_acquire.py import "/Volumes/Archive/2018/trip_master.mov" --video-id VIDEO_ID --project "/path/My Remaster" --kind master
# Authorise once (scoped to your channel), then fetch the best available streams without re-encoding
python3 scripts/yt_archive.py rights --basis owner --note "my own channel"   # several channels: add --channel UC… per channel
python3 scripts/yt_acquire.py fetch VIDEO_ID --project "/path/My Remaster" --captions "en.*,es.*" --thumbnail
```

`find-sources` ranks candidates by name, date and duration, then compares frames (dHash) and the loudness envelope
with the acquired copy or a proxy: a master matches the whole film; a camera clip is found where it appears in the
film. `fetch` picks the highest resolution, frame rate and bitrate (SDR unless `--hdr`), the best non-compressed-range
audio, remuxes without re-encoding (MP4, or Matroska when the codecs need it), verifies the duration and decoding,
hashes the file, writes `provenance.json` (tool versions, formats, checks, authorisation, YouTube's licence label) and
makes the file read-only. It resumes partial downloads, retries transient failures, never fetches a verified copy
twice and never overwrites. If Premiere cannot open the file (VP9 or AV1 in Matroska), `remaster.py mezzanine` makes a
separate editing copy.

## Analysis and editorial assessment

```sh
python3 scripts/remaster.py assess "00 - Source/youtube/VIDEO_ID/VIDEO_ID.mp4" .film-editor/remaster/VIDEO_ID --archive ~/.film-editor/archives/youtube/yourhandle --video-id VIDEO_ID
```

It measures shots and pacing, exposure, contrast, white balance and shot-to-shot consistency, saturation, sharpness,
noise, compression blocking, interlacing, camera shake, fades, loudness, true peak, clipping, noise floor, voice-band
level, an energy curve, strong moments, look-alike shots, long holds, 9:16 and 1:1 windows per shot, and (macOS, with
`--ocr`) on-screen text. `assessment.md` reports source quality, technical problems, creative opportunities,
restoration feasibility, the recommended approach, risks and limitations, and what was not measured (story and
feeling need you, and frames are viewed by a cloud agent only with your per-project consent).

## The three remastering modes

| Mode | Keeps | Changes | Never |
|---|---|---|---|
| **Faithful restoration** | every shot, its order, timing and frame | exposure, colour balance, noise, blocking, sharpness when soft, selective stabilisation, audio cleanup, loudness, evaluated upscaling on request | new looks, invented detail, extra saturation, any structural change |
| **Creative remaster** | the story and its order | pacing (look-alike shots, long holds), opening and ending, grade, transitions, typography, sound design, authorised music, vertical and square editions | reordering the story |
| **Director's cut** | the material | structure: cold opens, movements, short-form reinterpretations, new music, match cuts, motifs | replacing the original or the restoration |

```sh
python3 scripts/remaster.py plan .film-editor/remaster/VIDEO_ID/assessment.json .film-editor/remaster/VIDEO_ID/plans --mode faithful
python3 scripts/remaster.py preview .film-editor/remaster/VIDEO_ID/plans/VIDEO_ID_faithful_yt_v01.plan.json .film-editor/remaster/VIDEO_ID/previews --compare split
python3 scripts/remaster.py plan …/assessment.json …/plans --mode directors-cut --treatment 0
python3 scripts/remaster.py preview …/VIDEO_ID_directors-cut_yt_v01.plan.json …/previews --start 0 --duration 30
```

Each plan has one mode for life and is versioned; `--from` starts a new lineage instead of changing a plan, and
`remaster.py validate` refuses, for example, a "faithful" plan that drops a shot.

## Premiere integration

`remaster.py build PLAN OUT --proj CODE` writes, through `edit_build.py`, FCP XML for **`CODE YT original-reference
v01 <id>`** (the untouched film, built once per film and kept for comparison) and the versioned restoration / remaster / director's-cut sequence,
plus a `premiere-apply` list: organised bins (`Remaster/<id>/Sources, Sequences, Experiments, Graphics, Audio,
Exports`), imports, editable Lumetri values by property index (indices seen on Premiere 26.3 in another workflow; re-read on your version), audio effects, track names, markers for strong moments
and proposals, frame-level checks and the export. The agent applies it only while holding this project's lease and
the machine's Premiere lease, one verified step at a time, with checkpoints and backups. Effects stay editable;
nothing is baked into your media.

**Status:** the XML and apply lists are generated and tested offline. Applying them in Premiere uses connector tools
that are verified elsewhere in this skill (imports of agent-written XML, Lumetri by index, markers, frame export,
export), but this end-to-end remaster path has **not yet been exercised live in Premiere**.

## FFmpeg fallback

Without Premiere, `remaster.py preview` renders review files: the faithful chain (deinterlace, deblock, denoise,
exposure, colour balance, saturation, sharpening, deshake, upscaling, high-pass, noise reduction, loudness gain with a
sample-peak safety limiter; check true peak with `audio_qa.py`), a split before/after, short experiments, and recomposed vertical and square cuts. Every preview is
labelled `premiere_sequence: false` and called a preview, never an edit. Titles and music are not rendered there.

## Social media repurposing

Full 16:9 remaster, Instagram Reels and YouTube Shorts (`--deliverable reel|short`, 1080×1920), square
(`--deliverable square`), trailers (`--deliverable trailer`), highlight montages and thematic compilations across
films. Vertical editions are recomposed per shot: each shot gets the 9:16 window that keeps most of its detail, and
shots whose detail is too spread become a fitted frame on a blurred ground or are replaced. For people, use
`frame_track.py` (macOS) to follow the subject; keep captions inside the platform safe areas; give each platform its
own opening, length and loop.

## Dependencies and installation

| Dependency | Needed for | Required? | Install | Licence |
|---|---|---|---|---|
| ffmpeg / ffprobe | everything that touches media | yes | `brew install ffmpeg` | LGPL/GPL (your build) |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | discovery and acquisition from YouTube | optional | `brew install yt-dlp` or `python3 -m pip install --user yt-dlp`, plus a JavaScript runtime it supports (e.g. `brew install deno`) | Unlicense (public domain) |
| YouTube Data API key | discovery without yt-dlp (no stream formats) | optional | a key from Google Cloud Console | Google API terms |
| Swift (Xcode CLT) | `--ocr`, `frame_track.py` detectors | optional | `xcode-select --install` | Apple |

Nothing is bundled or installed by the skill. Tested with yt-dlp 2026.08.19 and ffmpeg 8.1 on macOS.

## Configuration

| Setting | Effect |
|---|---|
| `FILM_EDITOR_HOME` | where archives live (default `~/.film-editor`) |
| `--archive DIR` | use a specific archive folder |
| `FILM_EDITOR_YOUTUBE_API_KEY` or `YOUTUBE_API_KEY`, or `{"api_key": "…"}` in `FILM_EDITOR_HOME/youtube.json` (mode 600) | enables `--backend api`; the key is redacted from every message and log |
| `FILM_EDITOR_YTDLP` | path to a specific yt-dlp executable |
| `--source-dir` | the project's source folder name (default `00 - Source`, protected by `storage.py`) |

## Natural-language examples

- "Browse my YouTube channel @yourhandle." · "Show me all my travel videos." · "Find my oldest published films."
- "Review my YouTube archive and recommend films worth revisiting." · "Which videos would benefit most from remastering?"
- "Find the original footage for this published video. Look in /Volumes/Archive."
- "Download one of my old films" · "Remaster my 2018 vacation video." · "Restore my old home movies."
- "Make a modern director's cut of this travel film." · "Turn my old vacation videos into Instagram reels."

## A complete workflow

1. "Review my channel @yourhandle and recommend films worth revisiting." → discovery (metadata), 200 details,
   `recommend --for remaster`; the agent presents five candidates with reasons.
2. "The 2018 Lisbon film. Look for the originals in /Volumes/Archive." → `select`, `find-sources`; a master export and
   38 camera clips are found with fingerprint evidence; you confirm; `import --kind master` and `--kind original`.
3. (No master? "They're my videos" → `rights --basis owner`, `fetch`.)
4. `assess` → the agent summarises: dark interiors, a blue cast in two scenes, noisy night shots, a quiet mix;
   pacing slows in the middle third; four strong moments. It proposes a faithful restoration first.
5. `plan --mode faithful`, `preview --compare split` → you compare; "warmer, but less denoise".
6. In Premiere (with the leases): `build` → original reference and `LIS YT restoration v01`, Lumetri editable;
   export, `verify_export.py`, `audio_qa.py`.
7. "Now a 60-second reel from it." → `plan --mode creative --deliverable reel`, experiments, then a Premiere
   sequence `LIS REEL remaster v01` built for the vertical frame.

## Privacy and ownership

Use it on your own videos or material you are licensed to rework. `fetch` refuses until you record the basis
(`rights`), never uses browser cookies, never bypasses DRM, sign-in, age or membership gates, and refuses private
videos: use your YouTube Studio download or Google Takeout instead. Archives, thumbnails, captions, analysis and
media stay on your machine, in `FILM_EDITOR_HOME` and the project; none of it belongs in the skill's repository. Logs
record IDs, counts and states only (no descriptions, keys or cookies). Titles you browse are read by your agent's
model, like any metadata; frames and thumbnails follow the per-project viewing consent in [Privacy](privacy.md).

## Limitations

- yt-dlp follows YouTube's changes; when YouTube asks for sign-in or rate-limits, the tool stops and says so.
- The Data API backend gives dates, durations, captions flag and licence, but no stream formats (no `fetch` from it).
- Quality thresholds were calibrated on synthetic degradations; content such as grain, dithered gradients or flat
  graphics moves them (a clean animated film measured a bit-plane "noise" of 0.58, so the noise threshold is 0.75).
- Cut detection misses dissolves; reframing by edge energy does not know who matters.
- Upscaling interpolates; it cannot recover detail lost to a low-resolution upload.
- The Premiere path is generated and tested offline; live application is pending.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `yt-dlp is optional and not installed` | no yt-dlp | install it, or use `--backend api` / `--from-json` / `import` |
| `needs a JavaScript runtime` | recent YouTube extraction | install a runtime yt-dlp supports (e.g. deno) |
| `sign-in to confirm you are not a bot` / HTTP 429 | rate limiting | wait, then re-run with `--incremental` and a smaller `--page-size` |
| `refused: no authorisation recorded` | first download from this archive | `yt_archive.py rights --basis … --note …` |
| `private video` / `members-only` / `DRM` | not publicly accessible | Studio or Takeout download, then `yt_acquire.py import` |
| `verification FAILED` | truncated or corrupt download | re-run `fetch` (the bad file is set aside, never used) |
| `holds media without provenance` | a file already sits in the destination | it is never overwritten; check it and register it with `import` |
| dates or resolution missing in `list` | details not fetched yet | `discover … --details N` |
| Premiere will not import the file | VP9/AV1 in Matroska | `remaster.py mezzanine` |

## How it was tested

- **Automated (CI):** `tests/test_youtube.py`, 24 cases. YouTube is **mocked** (a fake `yt-dlp` executable and a mock
  Data API on 127.0.0.1); Premiere is **simulated** (generated XML and apply lists checked against the connector's
  allow and deny lists); every media step is **real** ffmpeg on synthetic clips.
- **End-to-end smoke test, executed for real** on an openly licensed film (Big Buck Bunny, © Blender Foundation,
  CC BY 3.0, the official upload on the Blender channel), in a scratch folder outside the repository: discovery,
  selection, acquisition, assessment, faithful and creative plans, previews, export QA and source preservation. See
  the release notes for the measured results. No Premiere step was executed.

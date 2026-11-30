# YouTube archive and creative remastering

Use this when the director wants to revisit films they already published: browse or search their channel, find the
originals behind a published video, acquire a copy, restore it, remaster it, make a director's cut, or turn archived
films into reels, Shorts or compilations. It plugs into the normal 13 stages; it does not replace them.

Scripts (standard-library Python and ffmpeg; yt-dlp optional): `scripts/takeout_import.py` (ZIP preflight, preserved-media import and local manifest), `scripts/archive_catalogue.py` (standalone visual film library), `scripts/yt_archive.py` (discovery, archive manifest,
search, recommendations), `scripts/yt_acquire.py` (source search, authorised acquisition, imports, provenance),
`scripts/remaster.py` (assessment, mode plans, FFmpeg previews, Premiere packages, mezzanines). Shared rules live in
`scripts/yt_common.py`.

## 1. Routing: what the director says → what to do

| The director says | Do |
|---|---|
| "Import my Google Takeout archive." | Establish the dedicated local project, inspect every ZIP with `takeout_import.py inspect`, import with `--thumbnails`, then generate `archive_catalogue.py --project ROOT`. No account integration or Premiere needed. |
| "Build a visual catalogue; I will choose the first film." | Generate the local catalogue, inspect metadata and a few permitted real frames, offer five actual candidates if available, then stop at selection. Do not analyse/remaster every film. |
| "Browse my YouTube channel." | Ask for the channel URL or @handle if unknown. `yt_archive.py discover <@handle>` (metadata only), then `list`. |
| "Show me all my travel videos." | `list --any "travel trip vacation holiday journey viaje"`: expand the theme into synonyms in every language the titles use. |
| "Find my oldest published films." | `list --sort oldest --kind video` (fetch details first if dates are missing: `discover … --details N`). |
| "Review my YouTube archive and recommend films worth revisiting." / "Which videos would benefit most from remastering?" | `recommend --for remaster` (or `restoration`). Present the top candidates with the printed reasons; say the scores are proxies. |
| "Find videos that could become Instagram reels." / "Turn my old vacation videos into Instagram reels." | `recommend --for reels --theme "vacation holiday"`, then per chosen film: §4 to §8 with `--deliverable reel`. |
| "Remaster my 2018 vacation video." / "Remaster this YouTube video." | Resolve the video (`list --year 2018 --any vacation`, or `discover <URL>`), confirm it in one line, then the full flow (§2 to §8). Default mode: what `assess` recommends, stated as a proposal. |
| "Download one of my old films." | Authorisation (§3), then `yt_acquire.py fetch`. Say that a YouTube copy is not the master. |
| "Find the original footage for this published video." | `yt_acquire.py find-sources ID --project R --search <folders the director names>` (§3). |
| "Restore my old home movies." | Faithful restoration (§5A). If they are not on YouTube, skip discovery: `remaster.py assess` works on any local file. |
| "Make a modern director's cut of this travel film." | Director's cut (§5C): three treatments, short experiments, comparison against the original. |

Ask only for what is missing and essential: the channel or video, the authorisation basis before the first download,
the folders to search for originals, and creative choices at the gates. Continue autonomously on reversible steps
(discovery, assessment, plans, previews).

## Takeout import and catalogue

Google Takeout is the primary acquisition path for an exported account. Work outside the public skill repository:

```sh
python3 scripts/takeout_import.py inspect "/path/Archive/Takeout" --project "/path/Archive"
python3 scripts/takeout_import.py import "/path/Archive/Takeout" --project "/path/Archive" --thumbnails
python3 scripts/archive_catalogue.py --project "/path/Archive"
```

Every ZIP is inspected and CRC-tested before extraction, with member-path checks and a storage budget. Media is
preserved without transcoding in `00 - Source/takeout/`; the resumable manifest is
`.film-editor/archive/manifest.json`, with archive/member provenance, SHA-256, local technical characteristics,
metadata evidence, duplicates, unresolved assets, `production_status` and `editions`. Thumbnails are derived in
`.film-editor/archive/thumbs/`; `catalogue/index.html` provides a standalone local view and previews. Import exit
codes: 0 complete, 1 blocked, 2 completed with unresolved assets. Empty input is blocked. Preserve ZIPs and originals.

Supported metadata is UTF-8 (with optional BOM) JSON objects/lists of objects or header-based CSV, up to 32 MiB per
metadata member. Associations use exact sidecar basenames, explicit filenames, explicit video IDs (including an exact
11-character filename stem or bracketed suffix), or unique exact titles. Ambiguity is recorded for review. Dates are
not inferred from filenames or ZIP timestamps. Filename title fallbacks are marked `title_source: filename`.
Different bytes are not declared duplicate solely because the titles resemble one another. ZIP structure and
checksum success cannot prove that all expected export parts arrived.

Keep the generated catalogue local; no remote service is needed. Browser codec support may limit playback while
ffprobe still measures the file correctly. Regenerate after manifest edits. See `docs/youtube-archive.md` for a
loopback-only server command if required. No automatic connection between the local Takeout manifest and the optional
URL-discovery manifest is implied; reconcile any supplied video ID with evidence before linking them.

## Individual production and lineage

Wait for the director's film selection. Catalogue triage uses metadata, thumbnails and a few representative frames,
not exhaustive transcription. Then investigate better sources, analyse the complete original (not just `--quick`),
propose distinct treatments and short experiments, obtain the creative selection, build editable Premiere sequences,
and request independent creative and technical review. The scripts' measured plans are starting points; they are
not completed editorial judgement or proof of a live Premiere edit.

For each edition record the original manifest film ID and source SHA-256, mode, version, project path, source choice,
master, thumbnail and publishing-package paths. Keep the original film immutable, preserve successful earlier
versions and update its manifest `editions`/`production_status` only after verifying files. There is no automatic
approval, edition-registration or publishing command in this release.

The approved package contains a final master, editable project/assets, real-frame thumbnail and frame timecode,
title, description, credits, music-rights assessment, technical/audio QA and handover. Follow `publication.md` and
`delivery-qa.md`, including the default YouTube thumbnail/Instagram cover policy unless disabled. Instagram video
editions are requested separately. Uploading always remains a separately approved action; OAuth/upload automation
is not implemented. The optional API-key discovery backend is public metadata only, not account access.

## 2. Progressive analysis: never download a whole channel to catalogue it

1. **Metadata** (`discover`): IDs, titles, dates, durations, resolutions and codecs, captions, chapters, the public
   most-replayed heatmap, licence. Cached in `FILM_EDITOR_HOME/archives/youtube/<name>/`; re-runs fetch only what is
   missing (`--incremental` stops at the first known page; `--refresh` re-fetches details).
2. **Preview analysis** (`fetch ID --quality proxy` into the archive's `proxies/`, then `remaster.py assess --quick`):
   a small proxy for a few candidates, when metadata cannot separate them.
3. **Deep analysis** of the selected film (best-quality acquisition, `assess` without `--quick`).
4. **Acquisition and editing** (plans, previews, Premiere).

`assess --archive DIR --video-id ID` attaches the result to the manifest, so `recommend` ranks on measured evidence
("evidence: deep") instead of metadata.

## 3. Sources: originals first, authorisation always

Priority: 1 original camera footage, 2 original editing project or master export, 3 creator archive download (YouTube
Studio download, Google Takeout), 4 authorised YouTube download. A YouTube copy is a re-encoded delivery file: say so,
and search for originals before committing to a remaster.

- **Authorisation** is recorded once per archive and scoped to its channel: `yt_archive.py rights --basis
  owner|licence|permission --note "…"` (add `--channel UC…` for each channel when the archive holds several).
  `fetch` refuses without it, and refuses videos from channels it does not cover. Never infer ownership from a channel name; ask once ("Are these your own videos, or
  licensed for reuse?").
- **Never** bypass DRM, sign-in, age or membership gates, and never use browser cookies (yt-dlp runs with
  `--ignore-config --no-cookies-from-browser`). Private, members-only or DRM videos: ask for the Studio or Takeout
  download and register it with `yt_acquire.py import FILE --kind studio|takeout`.
- **Search** only folders the director names (or lists in the project's CLAUDE.md): `find-sources … --search DIR…`.
  It ranks by name, date and duration, then by frame dHash and loudness-envelope fingerprints against the acquired
  copy (or a proxy). Candidates are evidence; confirm before `import --kind original|project|master`. Default import
  is a reference in place (hashed, never moved); `--copy` makes an APFS clone.
- `fetch` keeps the best streams without re-encoding (remux only), verifies duration and decoding, hashes, writes
  `provenance.json`, makes the media read-only, resumes partial downloads and never overwrites. HDR is kept only with
  `--hdr`. If Premiere cannot import the file (VP9/AV1 in Matroska), make a derived copy with `remaster.py mezzanine`.

Project layout: acquired and recovered media in `00 - Source/youtube/<id>/` and `00 - Source/recovered/<id>/` (a
permanent-source folder for `storage.py`); everything the tools write in `.film-editor/remaster/<id>/` (assessment,
frames, plans, previews, Premiere package, source ledger); final exports in `exports/` with the usual names.

## 4. Assessment: measure before judging

`remaster.py assess SOURCE <project>/.film-editor/remaster/<id>/ [--archive A --video-id ID] [--ocr]` measures the real
file: shots and pacing per tenth of the film, exposure, contrast, white balance and shot-to-shot colour consistency,
saturation, sharpness, noise, compression blocking, interlacing, camera shake, black segments, loudness, true peak,
clipping, noise floor, voice-band level, an energy curve, strong moments (with the YouTube heatmap when available),
look-alike adjacent shots, long holds, and a 9:16 and 1:1 window per shot from edge energy. `assessment.md` has the
required sections: source quality, technical problems, creative opportunities, restoration feasibility, recommended
approach, risks and limitations, and what was not measured.

Read the measurements, then judge story and feeling only from the director's notes or a **permitted** look at the
representative frames (consent rules in SKILL.md). Never present a threshold as a verdict: a soft, dark or shaky shot
can be the heart of a family film.

## 5. Three modes, never mixed silently

Each plan file has one mode for its whole life (`remaster.py plan … --mode M`; `--from PLAN` starts a new lineage and
leaves the old plan untouched). `remaster.py validate` enforces the rules; `preview` and `build` refuse a violating plan.

### A. Faithful restoration
Every original shot, in order, untrimmed, in its original frame. Corrections only, at reduced strength: deinterlace,
deblock, temporal denoise, exposure and contrast, white balance, saturation, selective stabilisation, light sharpening
only when soft, evaluated upscaling only on request (`--upscale --target-height`), audio high-pass, mild noise
reduction, loudness as a final gain. Avoid overprocessing: no invented detail, no extra saturation, no new look.

### B. Creative remaster
The original story order stays. Proposals (each needs the director): remove the second of look-alike shots, trim long
holds, design a stronger opening and an earned ending, chapter cards from the published chapters
(`motion_render.swift`), more intentional transitions (`editorial-vocabulary.md`), a refined grade, sound design and a
revised musical structure with **authorised** music only. Vertical and square editions are creative plans.

### C. Director's cut
A different interpretation. `plan --mode directors-cut` gives three structurally different starting points from the
measured material (cold open on the most replayed moment; three movements by energy; a short-form reinterpretation)
and `--treatment N` selects one. Treat them as raw material: write the treatments properly (`creative-languages.md`,
`treatments.md` template), build 15–30 s experiments (`preview --start --duration`), compare them with the original,
inspect rendered frames (with consent), and reject what does not serve the film. More effects is not better.

## 6. Previews (FFmpeg fallback) and Premiere

- `remaster.py preview PLAN DIR [--compare split] [--start S --duration D]` renders an H.264 review file. Its
  `.preview.json` says `premiere_sequence: false`. Call it "an FFmpeg preview", never an edit or a sequence. It
  approximates the planned grade and audio chain; titles and music are not rendered. Run `verify_export.py` on it.
- `remaster.py build PLAN DIR --proj CODE` writes edit_build intents and FCP XML for `{PROJ} YT original-reference v01 <id>`
  (built once per film, never edited afterwards) and `{PROJ} {DELIV} restoration|remaster|dcut vNN <id>`, plus `*_premiere-apply_vNN.json`: bins
  (`Remaster/<id>/Sources|Sequences|Experiments|Graphics|Audio|Exports`), imports, Lumetri values by property index
  (re-read with `get_clip_effects` first; unverified on this path), audio effects, source-time markers on the source
  clip (never on the reference sequence), frame-level checks
  (`export_frame` with `returnImage:false`, compared with the preview and the original) and the export.
- Only the session holding the project lease and the Premiere lease applies the list, step by step, with every rule in
  `premiere.md` (checkpoint, verify after each mutation, lock music, never overwrite). Effects stay editable; nothing
  is baked into media. Without Premiere, say plainly that only previews exist.

## 7. Social editions and compilations

Vertical and square cuts are recomposed, not centre-cropped: each segment carries a window position `x` from the
assessment; shots whose detail does not fit 9:16 become `fit` (on a blurred ground) or are replaced. Refine subjects
with `frame_track.py` on macOS (`subject-and-action.md`), keep captions and graphics inside safe areas
(`motion-design.md`), and give each platform its own structure (first seconds, loop, length). Trailers and highlight
montages start from the strong moments and heatmap peaks; thematic compilations across films start from `list` or
`recommend --theme`, one assessment per film, assembled with `edit_build.py`.

## 8. Delivery, provenance and privacy

Exports follow `delivery-qa.md` (`verify_export.py`, `audio_qa.py`) and are versioned. Keep the original reference for
A/B. Record in `editing/decisions.md` the mode, the source used (and its priority), music licences and every
structural change. Never put the director's videos, thumbnails, transcripts, channel names or account details in the
skill's repository, logs or bug reports; URL-discovery archives live in `FILM_EDITOR_HOME`; Takeout manifests and catalogues live in the dedicated project, outside public git.

## 9. Limits to state honestly

Metric thresholds were calibrated on synthetic degradations; cut detection misses dissolves; reframing by edge energy
does not know who matters; the Data API backend gives no stream formats; YouTube may rate-limit or ask for sign-in
(the tool then stops, it never works around it); the Premiere apply list is planned, not executed, until the lease
holder applies and verifies it.


### Browser-compatible archive previews

When an original uses ProRes, HEVC or another less portable codec, run `python3 scripts/archive_previews.py --project "/path/My Archive"` from the skill directory, then rebuild the catalogue. This creates cached H.264/AAC browsing copies at up to 960×540 in `.film-editor/archive/previews/`, keyed to the verified source checksum. The catalogue labels them as reduced-resolution browser previews; source media remains unchanged. These navigation copies are neither remasters nor publishing masters. Original H.264 with AAC/MP3 (or no audio) is used directly.

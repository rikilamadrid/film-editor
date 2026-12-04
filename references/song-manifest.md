# Song identification and song-title consistency

Concert films, live sets and music-led edits put song names on screen. A title on the wrong song is a factual error
in the film. Identify the songs first, record how sure you are and why, and check every title against the audio
under it before export. `scripts/song_manifest.py` holds the manifest schema, the lyric-matching helper and the
consistency check.

## The manifest

`<project>/.film-editor/song-manifest.json` (the default `native_finish.py` reads):

```json
{
  "schema": 1, "kind": "film-editor/song-manifest",
  "songs": [{"title": "Song Title", "aliases": ["Short Title"]}],
  "clips": [{"src": "clip_0042.mov", "segments": [
    {"src_in": 12.0, "src_out": 251.5, "song": "Song Title", "status": "verified", "confidence": 0.92,
     "evidence": [{"type": "lyrics", "detail": "chorus words at 1:10 match"},
                  {"type": "setlist", "detail": "third on the printed setlist; previous clip ends song two"}]},
    {"src_in": 251.5, "src_out": 300.0, "song": null, "status": "unresolved", "confidence": 0.2,
     "evidence": [{"type": "tempo", "detail": "about 96 BPM, no vocals"}], "candidates": ["Other Song"]}]}]
}
```

- One entry per source clip (`src` is the plan's `src`, matched by name or basename). Segments are in source seconds,
  sorted and non-overlapping.
- `status`: `verified` (at least two independent evidence types, confidence ≥ 0.8), `probable` (a named song with
  evidence), `unresolved` (no song named; list `candidates`).
- Evidence types: `lyrics`, `melody`, `recognition`, `setlist`, `visual` (a sign, the band's gesture, a screen),
  `tempo`, `chronology` (order in the show, timestamps). Each item says what was observed (`detail`).
- `songs[]` with `aliases` lets a short on-screen title count as the same song.

`song_manifest.py validate MANIFEST` checks all of this (exit 2 when invalid).

## Lyrics from the audio (local, no network)

```sh
python3 scripts/song_manifest.py transcribe clip_0042.mov --in 60 --out 90 --in 140 --out 170 \
    --candidates lyrics.json [--model ~/.splice87/models/ggml-large-v3-turbo.bin] [--language es]
```

Each window is cut with ffmpeg (16 kHz mono), transcribed with whisper.cpp's `whisper-cli` (model:
`--model`, else `FILM_EDITOR_WHISPER_MODEL`, else `~/.splice87/models/ggml-large-v3-turbo.bin`; binary:
`FILM_EDITOR_WHISPER_CLI`, else `whisper-cli`), and fuzzy-matched to the candidate lyrics you supply
(`{"Song title": "lyrics text"}`). The library makes no network call; lyrics come from the caller (the director, a
booklet, a licensed source). Sung words are misheard, so a match is one `lyrics` evidence item, never a verdict:
a song is verified only with a second, independent kind of evidence.

## Titles against the audio

This check validates title and chapter times against the plan's `duration` when supplied, or against the material on the timeline. Reusing the same source range at another time requires a `repeat_reason` on the repeated video item. Simultaneous layouts can use the same range in multiple lanes.

```sh
python3 scripts/song_manifest.py check --manifest .film-editor/song-manifest.json --plan yt.json --plan reel.json
```

Titles are read from native-builder plans: `titles[]` and `graphics[]` entries with a `song` (and `t0`/`t1` or
`seq_in`/`seq_out`), and `video[]` items with a `song` (or `role: "title"` and `text`). The audio under the middle of
each title is the plan's audio item there (spine and music first), else the picture clip there (its linked audio),
mapped to the source time and looked up in the manifest. Reported:

| Kind | Meaning |
|---|---|
| `mismatch` | the title names another song than the audio's segment |
| `unresolved` | the title sits over an unresolved segment |
| `probable` | the song is only probable (allowed with `--allow-probable`) |
| `no-segment`, `unknown-clip`, `no-audio` | the audio under the title is not in the manifest, or there is none |
| `inconsistent` | the same clip segment carries different titles (in two sequences, or twice in one) |

## Before export

`native_finish.py` runs the check before its first export when the project has a song manifest (or one is given
with `--song-manifest`) and the sequence's plans are passed with `--plan`. Problems refuse the export (exit 2)
unless `--allow-title-mismatch "REASON"` is given on the director's word; the reason is written into the QA file.
A manifest without `--plan` refuses the export (titles cannot be checked); `--allow-title-mismatch REASON` records the reason in the QA file.

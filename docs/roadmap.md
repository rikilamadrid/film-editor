# Roadmap

No dates. Things move up when they have been used in a real production, generalised, tested and documented.

## Available today

Everything under "What it can do today" in the [README](../README.md#what-it-can-do-today): the 13-stage workflow, native Premiere editing through prmcp, footage and music analysis, motion graphics on macOS, sound mixing with the audio gate, platform versions and verified exports.

## In development (planned for 1.1.0)

These are being built in a long-form documentary production (a personal film that grows over a year, with long and short companion films):

- **Media-source adapters**, starting with Apple Photos: discover footage and photos by date, place and album; retrieve iCloud originals on demand.
- **Persistent media catalogue**: one record per asset with stable identifiers, so a library is analysed once and only new material is processed (**incremental ingestion**).
- **Adaptive frame sampling and contact sheets**: more frames where the picture changes, fewer where it doesn't; visual analysis cached and reused.
- **Local multilingual transcription** with whisper.cpp: Spanish, English and mixed speech, timestamped, with uncertain words marked rather than guessed. Transcripts cached per asset.
- **Dialogue discovery**: search transcripts for moments (laughter, a phrase, a name) and jump to the timecode.
- **Privacy policies for processing**: which assets may be analysed locally only, and which may be viewed by a cloud agent.

## Experimental

- Codex as the editing harness (adapters exist; not yet exercised end to end).
- `thumb_render.swift` for thumbnails from the publication spec (the spec exists; the renderer does not).

## Future exploration

- Other editing applications through their own connectors (e.g. DaVinci Resolve, Final Cut Pro via FCPXML).
- Windows support for the Premiere workflow.

## How a capability moves from a production into a release

1. It is built and used in a real production, under that production's permissions.
2. It is generalised: private paths, names, media and permissions are removed, and options replace assumptions.
3. It gets tests that run on synthetic fixtures, documented installation, dependency detection and a graceful fallback when absent.
4. It arrives as a pull request that updates the compatibility matrix, the integrations page, this roadmap and the changelog.
5. It ships in a release whose notes say what was verified and how.

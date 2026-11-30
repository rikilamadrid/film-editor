# Integrations

Film Editor installs none of these and grants no permissions. Each one is something you install, license and permit yourself.

## Adobe Premiere Pro and prmcp

| | |
|---|---|
| Purpose | Native timeline editing: sequences, clips, trims, speed, keyframes and easing, transitions, effects, captions, markers, frame export, exports |
| Required | For any Premiere work; not for analysis, planning or export QA |
| Platforms | macOS **tested**; Windows untested |
| Install | Premiere from Adobe. [prmcp](https://github.com/zahediamrei/prmcp) per its README (Node.js server plus a signed CEP panel). Then `session.py connector` and `session.py link` ([Getting started](getting-started.md#3-connect-premiere-pro)) |
| Permissions | Premiere loads the panel; your agent asks you to approve the MCP server; the project's deny list blocks ten tools |
| Privacy | The connector is local (WebSocket on `localhost:8095`). Whatever it returns to the agent goes to your agent's model provider. That includes rendered frames if `export_frame` is asked to return an image, which the skill avoids by default |
| Status | **Tested** on Premiere 26.3. Per-technique status: [`capability-matrix.md`](../references/capability-matrix.md) |
| Limits | Premiere's Legacy and Essential Graphics title text can't be scripted (use `.mogrt` templates, `add_text` or the Swift renderer). `undo` is unreliable for scripted edits, so the skill uses checkpoints. Only one server can hold the panel's port, so one session edits at a time |

prmcp is MIT-licensed, by zahediamrei, based on antipaster/Adobe-Premiere-Pro-MCP. It is not bundled or modified here. Some users harden their connector install further, for example by removing tools server-side. The skill's deny list does not depend on that.

## ffmpeg and ffprobe

| | |
|---|---|
| Purpose | Probing and measuring media: catalogue, frames and contact sheets, loudness and spectral measurement, music analysis, export QA |
| Required | Yes, for every analysis and QA script |
| Platforms | macOS and Linux **tested** |
| Install | `brew install ffmpeg` (macOS), your package manager on Linux |
| Permissions | Read access to the media folders you name |
| Privacy | Local only. Outputs, such as downscaled JPEGs and JSON, stay on disk unless the agent reads them (see [Privacy](privacy.md)) |
| Status | **Tested** |
| Limits | A script that needs ffmpeg and can't find it stops with `missing dependency` and does nothing else |

## Swift (macOS)

| | |
|---|---|
| Purpose | `motion_render.swift` renders titles and graphics from an editable JSON spec to PNG sequences and ProRes 4444 with straight alpha. `ocr_frames.swift` detects on-frame text with Apple's Vision framework. `vision_dense.swift` gives timed person and face boxes (Vision) for reframing and subject checks; `sound_events.swift` gives a sound-event timeline (SoundAnalysis: cheering, applause, laughter, ...) for finding moments. All on-device |
| Required | Optional; needed for rendered motion graphics |
| Platforms | macOS only |
| Install | Xcode command-line tools (`xcode-select --install`) |
| Permissions | None beyond file access |
| Privacy | Local only |
| Status | **Tested**: renders verified frame-accurate in Premiere 26.3; the detectors used in two personal productions. Not available on Linux: the scripts that call them accept precomputed JSON instead |
| Limits | Missing fonts fall back silently in CoreText; the renderer prints a warning |

## Local vision-language model (llama.cpp)

| | |
|---|---|
| Purpose | Attribute questions on face crops (child or adult, age band, glasses) for per-window subject verdicts, and focused per-frame questions (looking direction, an object held up) for eyelines, cutaways and event checks (`scripts/vlm_client.py`) |
| Required | Optional. Everything else works without it |
| Platforms | Any platform llama.cpp supports; validated on macOS (Apple silicon) |
| Install | You install llama.cpp (for example `brew install llama.cpp`) and download a vision GGUF with its mmproj file (validated: Qwen2.5-VL-7B Q4_K_M, about 5 GB) into `~/.film-editor/models`. Run `llama-server` bound to 127.0.0.1. Weights are never bundled |
| Permissions | None beyond file access; the server listens on loopback only |
| Privacy | Local only: frames and crops go to a process on this machine. Answers refer to people by role, never by name |
| Status | **Tested** in two personal productions, sharing one server. Identity recognition by the model is **unreliable** and not offered; attributes are |
| Limits | About 27 s per multi-frame item on a laptop. A shared server belongs to whoever started it: the client waits for idle slots, waits while it is down, and never stops it |

## yt-dlp (YouTube archive and acquisition)

| | |
|---|---|
| Purpose | Metadata discovery of a channel, playlist or video (`scripts/yt_archive.py`) and authorised acquisition of the best streams without re-encoding (`scripts/yt_acquire.py fetch`) |
| Required | Optional. Without it: the Data API backend for metadata, `--from-json` for saved metadata, and `yt_acquire.py import` for files you already have |
| Platforms | macOS **tested**; Linux by design (CI uses a fake executable) |
| Install | You install it: `brew install yt-dlp` or `python3 -m pip install --user yt-dlp`. YouTube extraction also needs a JavaScript runtime that yt-dlp supports (for example `brew install deno`). Point `FILM_EDITOR_YTDLP` at a specific binary if needed |
| Licence | yt-dlp is released under the Unlicense (public domain). It is not bundled or modified here |
| Permissions | Network access to YouTube; write access to the project's `00 - Source/` and `FILM_EDITOR_HOME/archives/` |
| Privacy | Always run with `--ignore-config` and `--no-cookies-from-browser`: no browser cookies, no user config. Downloads go only to your project; provenance records the tool version |
| Status | **Tested**: 2026.08.19 on macOS, discovery and a 1080p acquisition of an openly licensed film |
| Limits | Refuses DRM, private, members-only and sign-in-only videos (use a Studio or Takeout download). YouTube can rate-limit or ask for sign-in: the tool stops and says so |

## YouTube Data API v3

| | |
|---|---|
| Purpose | Discovery without yt-dlp: uploads playlist, dates, durations, captions flag, licence, definition |
| Required | Optional |
| Install | Create an API key in Google Cloud Console; set `FILM_EDITOR_YOUTUBE_API_KEY` (or `YOUTUBE_API_KEY`), or put `{"api_key": "…"}` in `FILM_EDITOR_HOME/youtube.json` with mode 600 |
| Privacy | The key is redacted from every message and log, never written to archives |
| Status | **Tested against a mock server** (pagination, errors, redaction); not exercised against Google in this release |
| Limits | No stream formats, so no `fetch` from it; `/c/` custom URLs cannot be resolved (use the @handle) |

## In development

These are being built during a long-form documentary production and are planned for the next minor release. They are **not available in this release**; see the [Roadmap](roadmap.md).

| Integration | Intended purpose | Planned shape |
|---|---|---|
| Apple Photos (PhotoKit / osxphotos) | Find footage and photos in a Photos library by date, place, album or person, without exporting the library | Optional adapter; asks for Photos permission; read-only |
| iCloud on-demand retrieval | Fetch only the originals a cut needs | Optional; reports what it would download first |
| whisper.cpp | Local multilingual transcription (Spanish, English, mixed) with timestamps, uncertain words marked as uncertain | Optional; model weights downloaded by the user, never bundled |
| Visual analysis cache | Adaptive frame sampling and contact sheets, analysed once and reused | Builds on `analyze_footage.py` |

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
| Purpose | `motion_render.swift` renders titles and graphics from an editable JSON spec to PNG sequences and ProRes 4444 with straight alpha. `ocr_frames.swift` detects on-frame text with Apple's Vision framework |
| Required | Optional; needed for rendered motion graphics |
| Platforms | macOS only |
| Install | Xcode command-line tools (`xcode-select --install`) |
| Permissions | None beyond file access |
| Privacy | Local only |
| Status | **Tested**: renders verified frame-accurate in Premiere 26.3 |
| Limits | Missing fonts fall back silently in CoreText; the renderer prints a warning |

## In development

These are being built during a long-form documentary production. They are **not available in this release**; see the [Roadmap](roadmap.md).

| Integration | Intended purpose | Planned shape |
|---|---|---|
| Apple Photos (PhotoKit / osxphotos) | Find footage and photos in a Photos library by date, place, album or person, without exporting the library | Optional adapter; asks for Photos permission; read-only |
| iCloud on-demand retrieval | Fetch only the originals a cut needs | Optional; reports what it would download first |
| whisper.cpp | Local multilingual transcription (Spanish, English, mixed) with timestamps, uncertain words marked as uncertain | Optional; model weights downloaded by the user, never bundled |
| Visual analysis cache | Adaptive frame sampling and contact sheets, analysed once and reused | Builds on `analyze_footage.py` |

# Export specifications: {PROJECT}

<!-- Stages 11 to 13. One block per deliverable. File names are never reused:
{PROJ}_{DELIV}_{stage}_v{NN}_{YYYYMMDD}.mp4 in <project root>/exports/. -->

## {DELIV}: <platform>

| Item | Spec |
|---|---|
| Sequence | `{PROJ} {DELIV} final vNN` |
| Container / codec | MP4 / H.264 |
| Frame | <W>×<H> (<aspect>) |
| Frame rate | <fps> CFR |
| Colour | Rec.709 SDR, tv range |
| Audio | AAC 48 kHz stereo |
| Loudness target | <LUFS integrated>, true peak ≤ <dBTP> |
| Length | <target> (actual <s>) |
| Preset | <name or .epr path> |
| Title safe zones | <platform UI margins> |
| File name | `exports/<name>.mp4` |

### QA result (`scripts/verify_export.py`, report in `.film-editor/qa/`)

| Check | Result | Notes |
|---|---|---|
| Resolution and aspect |  |  |
| Frame rate |  |  |
| Colour tags |  |  |
| Decode errors |  |  |
| Black frames / gaps |  |  |
| Framing and scale |  |  |
| Offline media |  |  |
| Audio clipping / abrupt cuts / loudness |  |  |
| Transition durations |  |  |
| Title legibility |  |  |
| Colour consistency |  |  |
| Soundtrack licence |  |  |

**QA passed:** no / YYYY-MM-DD (accepted exceptions: )

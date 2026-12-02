# Adobe validation evidence — 2026-12-02

This candidate is an initial implementation, not completion of the full Adobe roadmap. All media used here is synthetic typography and graphic structure.

| Scope | Observed result |
|---|---|
| Photoshop 28 / macOS text bridge | Fixed generated JSX executed through AppleScript `do javascript` with UTF-8 code text. File-object variants failed before creating a document and are not used. |
| Editable Photoshop asset | 1280×720 PSD saved, closed and reopened in Photoshop; seven total layers (six authored layers plus the transparent base) and dimensions read back. Two text layers retain editable type. PSD/PNG headers independently matched dimensions. |
| Photoshop exported appearance | Synthetic cover PNG inspected visually; complete two-line headline, caption and graphic panel visible. Small public preview under `assets/adobe/previews/`. This is a layout study, not a production thumbnail or photo treatment. |
| AE native creation and render (2026-12-02, AE 27.0.0.78) | `lower_third_reveal`, `type_stagger`, `parallax_depth` built natively from typed requests: layer, keyframe and mask readback matched the recipe; `parallax_depth` closed and reopened clean. aerender output (QuickTime Animation with alpha) fully decoded; `adobe_qa.py` measured the claimed behaviour in decoded frames (mask widens then closes, words arrive one after another, foreground moves far more than the distant sun). Earlier first-run timeout was resolved by the readiness probe and lease flow. |
| Photoshop editorial cover (Photoshop 28.0) | `adobe_ps_editorial.py`: public-domain photograph on a layer mask, clipped soft-light wash, bracket and four text layers, 1920x1080 and 4:5; PSD saved and reopened with mask, clip and text layers read back; photo bounds proven to cover its window. |
| Media Encoder UXP panel | Not run: AME 27.0.0.72 never connects to UXP Developer Tools and has no Plugins preference. Code independently reviewed; unit-tested with a host double. |
| Delivery journal | Synthetic MP4 independently probed, fully decoded and passed through existing `verify_export.py`; interruption, corruption, stale results and duplicate output reservations tested. No AME queue job submitted by the implementation. |
| Premiere integration | Not tested: no Premiere import, queue_export to AME, Dynamic Link or Venice end-to-end run yet (Premiere was occupied by production sessions). Existing delivery QA and FFmpeg tools unchanged. |
| Storage / privacy | Approximately 3 MiB synthetic fixture package at the initial checkpoint; no footage libraries or production files. Internal free space remained above 60 GiB. Generated code/metadata only in public changes, plus a small synthetic preview. |

Reproduce offline checks with `python3 -m unittest discover -s tests -p 'test_adobe*.py'`. They never launch Adobe. Native commands are in the app references and require the sole root operator, registered environment and application leases. A prepared package is not evidence that an Adobe application created an asset.

Known gaps: advanced type animators, tracking/roto, photographic masks/cutouts and treatments, geographic AE maps, input photo collage, MOGRT, native PSD import into AE/Premiere, verified alpha compositing, automated AME batch submission and progress callbacks. Illustrator is absent and deferred. Motion-kit integration currently translates palette/display font only.

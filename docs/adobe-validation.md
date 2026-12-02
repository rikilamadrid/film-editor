# Adobe validation evidence — 2026-12-02

This candidate is an initial implementation, not completion of the full Adobe roadmap. All media used here is synthetic typography and graphic structure.

| Scope | Observed result |
|---|---|
| Photoshop 28 / macOS text bridge | Fixed generated JSX executed through AppleScript `do javascript` with UTF-8 code text. File-object variants failed before creating a document and are not used. |
| Editable Photoshop asset | 1280×720 PSD saved, closed and reopened in Photoshop; seven total layers (six authored layers plus the transparent base) and dimensions read back. Two text layers retain editable type. PSD/PNG headers independently matched dimensions. |
| Photoshop exported appearance | Synthetic cover PNG inspected visually; complete two-line headline, caption and graphic panel visible. Small public preview under `assets/adobe/previews/`. This is a layout study, not a production thumbnail or photo treatment. |
| AE native creation | Initial generated typography request timed out after 120 seconds without an AEP, poster or native evidence. Cause not established; root requested manual inspection. Lease retained as uncertain. No retry, render or project-switch attempt. |
| AE other recipes / aerender | Offline generation, tamper rejection and verification logic tested. No local native creation, native reopen or render demonstrated yet. |
| Delivery journal | Synthetic MP4 independently probed, fully decoded and passed through existing `verify_export.py`; interruption, corruption, stale results and duplicate output reservations tested. No AME queue job submitted by the implementation. |
| Premiere integration | No Premiere mutation, import, Dynamic Link or Venice end-to-end test performed. Existing delivery QA and FFmpeg tools unchanged. |
| Storage / privacy | Approximately 3 MiB synthetic fixture package at the initial checkpoint; no footage libraries or production files. Internal free space remained above 60 GiB. Generated code/metadata only in public changes, plus a small synthetic preview. |

Reproduce offline checks with `python3 -m unittest discover -s tests -p 'test_adobe*.py'`. They never launch Adobe. Native commands are in the app references and require the sole root operator, registered environment and application leases. A prepared package is not evidence that an Adobe application created an asset.

Known gaps: advanced type animators, tracking/roto, photographic masks/cutouts and treatments, geographic AE maps, input photo collage, MOGRT, native PSD import into AE/Premiere, verified alpha compositing, automated AME batch submission and progress callbacks. Illustrator is absent and deferred. Motion-kit integration currently translates palette/display font only.

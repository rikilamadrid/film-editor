# Phase 3 Adobe continuation

Owner: Phase 3 engineering harness. Primary harness owns integration, releases, Studio, PhotoKit, archival policy and global installation. Baseline v1.12.1. Branch `feat/adobe-core`; isolated worktree. Shared private coordination is authoritative for application access.

## Implemented candidate

- Typed AE recipe packages: kinetic type, masked lower third, symbolic route path, text/camera depth. Native save and queue code plus measured readback callback; no overwrite, no active-project replacement, regenerate-before-run.
- Typed PS editorial cover: six authored editable layers (seven total with the transparent base), save/reopen, PNG, independently checked file headers, C2 dependency sidecar. One synthetic native cover successfully verified and visually inspected.
- Shared application operation lock and persistent uncertain lease; uses registered session identity. Root operator only. `session.application_lease_path` preserves Premiere path.
- Native AE queue renderer with source/project binding, forced output, conservative storage reservation, metadata/alpha-format/full-decode QA. Not natively demonstrated yet.
- Durable delivery journal for externally observed AME jobs, independent QA and interruption/freshness handling. No automatic AME submission or progress control.
- Studio registry entries and palette/display-font mapping from existing art direction.

## Resume order

1. Read private coordination and root application lease(s). Do not clear an uncertain lease by age/PID. AE's initial synthetic request timed out; inspect actual app/project/dialog before any follow-up. Never replay that package blindly; its generated source has since received review fixes.
2. Once the director confirms AE ready and previous request is resolved, build a **fresh** synthetic version. Record the diagnosed outcome when releasing the old operation lease. Test native creation/readback, native reopen (still missing), aerender, frame content, alpha content and motion across the full duration.
3. Exercise remaining AE recipes one at a time; don't replace the active AEP automatically. Coordinate manual project closure or implement a separately reviewed own-fixture lifecycle before switching.
4. Extend PS into actual masked photo assets/treatments and demonstrate output. Current geometric cover does not establish those capabilities.
5. AME automation needs a host adapter with durable async lease ownership, event IDs, callbacks, reconciliation and real failures. Official AME 27 UXP API is public beta and developer-mode activation needs director permission. Installed Premiere 26 vs AE/AME 27 blocks assuming Dynamic Link compatibility; application upgrades need coordination/approval.
6. Obtain/verify production startup lease before Venice; initial candidate has not used it. No personal production or Vault 87 access.
7. Upgrade registry/matrix rows only with scoped observed evidence. Primary harness integrates dependency handling, Studio display, release and global install.

## Independent review

Specialists independently reviewed other workstreams. Fixed findings: regenerate trusted AE script before execution, bound all route label timing, validate full PS package before app call, execute native verification inside lease, invalidate missing/changed delivery outputs, bind AEP bytes before render and force output path, estimate render storage conservatively on target and internal scratch. Final test/PR results are recorded in the PR and private handoff; do not infer them from this list.

## Status update (recovered evidence, 2026-12-02)

Native evidence recovered from the Codex session (private fixtures; no personal media):
- **After Effects 27.0x78**: kinetic type, lower third, symbolic route and parallax recipes each saved as `.aep`, rendered by `aerender` to 640x360@24, 72 frames, qtrle with alpha, decoded and hashed (`render-evidence.json`, `native-verification.json`). Original native-readback error on the lower third (premature file check) is preserved; the project and queue were then observed correct. **Reopen/close of the saved `.aep` is not evidenced in the fixtures.**
- **Photoshop 28.0**: editorial cover (7 layers) and masked collage (6 layers, layer mask) saved as `.psd` and exported to PNG with C2 sidecars. The collage input is a generated stand-in, not a photograph.
- **Creative quality**: pipelines work; output is competent template level. Lower third and parallax read as plain animated titles (no visible mask reveal or camera depth). Needs a creative pass before they are described as such.
- **Not done**: Media Encoder native validation, Premiere/Venice round trip, Dynamic Link (Premiere 26 vs AE/AME 27).
- **Tests**: 89 Adobe tests pass. The branch is pushed as `feat/adobe-core`.
- Local showcase (outside the repo): `~/.splice87/adobe-showcase/index.html`. Private checkpoints: `~/.splice87/recovery/`.

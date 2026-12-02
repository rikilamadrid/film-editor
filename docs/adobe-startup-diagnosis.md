# AE startup and scripting diagnosis — 2026-12-02

Scope: read-only inspection after the director reported **Crash Repair Options** and **“Unable to execute script file. Scripting Plugin is not installed.”** This diagnostic workstream did not launch AE, send Apple Events, execute JSX, change preferences, move plugins, repair signatures or install anything. The root operator owns any minimal application smoke test and its separate evidence. Local account paths and raw private logs are omitted.

## Observed installation evidence

| Probe | Result | What it establishes |
|---|---|---|
| AE application metadata | 27.0.0, build 27.0.0.78 | Installed bundle identity only; not startup readiness |
| `Plug-ins/Keyframe/Scripting.plugin` metadata | Same 27.0.0 / 27.0.0.78 build | The named component is present and not an obvious version mismatch |
| Scripting executable | Present, executable, arm64 Mach-O bundle, 63,609,792 bytes | The reported error cannot be reduced to the file being absent |
| Scripting frameworks | ExtendScript and related scripting framework directories present | Basic on-disk components are present; runtime loading is unproved |
| Direct dependencies | All 42 `@executable_path` dependencies declared by the scripting executable resolve to existing files | No missing file found in that subset; `@rpath` resolution, recursive dependencies and runtime compatibility are not validated |
| Strict code-signature verification | Both AE's application bundle and Scripting.plugin return **invalid signature (code or signature have been modified)**, arm64 | Observed integrity inconsistency; its origin and causal relationship to this startup failure are unknown |
| Script file/network setting | Targeted preference entry is already enabled (`1`) | No evidence that toggling this option would fix an unavailable scripting component |

Code-signature checks used the installed macOS `codesign --verify --strict` command, which is read-only. Signature failure does not establish how the installation reached that state, prove malicious software, or prove that macOS blocked loading this component. There is no clean reference installation for comparison. Apple's [code-signing technical note](https://developer.apple.com/library/archive/technotes/tn2206/_index.html) explains verification and signed bundle integrity; this report records the local command result without assigning a cause.

## Targeted startup log

The existing AE 27.0 **Plugin Loading.log**, last modified 10:09:28 UTC on the diagnostic date, records discovery and sorting of Scripting.plugin. Its loading section reports that no loader recognized the component and marks it ignored. The same broad log also marks several built-in palettes ignored; other entries are recognized. Therefore this entry is **not sufficient proof that AE's native scripting subsystem failed to load**: it may describe a generic scanner trying plugin types handled elsewhere. The log does not identify a missing dependency or signature rejection for this component.

The targeted UXP startup log search did not provide a matching native scripting-load or signature error. UXP is a different automation runtime, so that absence does not prove ExtendScript readiness. No personal project metadata, broad application histories or production media were examined for this diagnosis.

## Distinguishing the failure stages

| Hypothesis | Current evidence | Discriminating observation still needed |
|---|---|---|
| Dispatch occurred before AE completed startup | Plausible: a recovery dialog can interrupt application readiness; the earlier production recipe timed out | Once the director reaches a stable empty AE UI, the root operator runs one bounded side-effect-free scripting smoke test, without replaying the recipe |
| Scripting component is present but unavailable at runtime | Plausible and consistent with the reported error; presence of files does not establish successful loading | Compare a minimal bridge call with AE's own Run Script File route after startup finishes, under the root operator's coordinated procedure |
| Installation is incomplete, inconsistent or damaged | Basic files and matching versions are present; strict signature checks do fail | A known-good Adobe-managed installation or Adobe support diagnosis is needed; current evidence cannot distinguish corruption, partial installation or another origin |
| File/network script permission caused this error | Not supported by the observed enabled setting or by the wording of the error | A later filesystem-write error would be a different failure and should be diagnosed separately |
| Native recipe content caused the startup error | Not established; no AEP or native evidence was created during the timed-out request | A minimal scripting smoke test must work before exercising any creative recipe |

These are hypotheses, not simultaneous diagnoses. A passing smoke test after startup would support readiness timing; a persistent identical failure through AE's own script menu would make a bridge-only problem less likely. Neither outcome is recorded by this read-only report.

## Official recovery guidance and boundaries

Adobe describes Crash Repair Options as a diagnostic recovery interface following a crash; its appearance alone does not identify the failed component. [Effect Manager and Crash Repair Options](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/effects-and-animation-presets/effect-manager.html) documents plugin management and repair choices. [Startup & Repair preferences](https://helpx.adobe.com/after-effects/desktop/get-started/preferences-and-settings/preferences.html) distinguishes temporary Safe Mode troubleshooting from preference reset. [Scripts in After Effects](https://helpx.adobe.com/after-effects/desktop/automate-in-after-effects/automate-animation/scripts.html) documents script execution and file/network permissions; those are not substitutes for a loaded scripting subsystem.

If the root operator's minimal test still fails after normal startup, stop creative requests and retain the uncertain-operation evidence. The director can choose an Adobe-supported diagnostic or installation repair with coordination; [Adobe's application uninstall/reinstall instructions](https://helpx.adobe.com/download-install/apps/manage-installed-apps/uninstall-creative-cloud-apps.html) are available if an installation repair becomes necessary. This report does not authorize or perform that action. No ad hoc signing, security bypass, plugin copying from another version, cache clearing, preference reset or production project switch was attempted.

## Root runtime result after startup

After the director reported the dialogs, a bounded standard Apple Event identity query answered. A fixed minimal JSX file then wrote a new temporary marker containing `version=27.0x78|items=0`. The marker was read back independently; AE returned `0` over AppleScript, which alone is **not** an execution-success signal. No project, composition, preference or plugin was changed by the smoke test.

This establishes that native file scripting worked in the current running session after startup. A permanently absent/unloadable scripting engine does not explain that successful result. Dispatch during interrupted initialization remains a plausible explanation for the earlier error, but its exact cause is unproved. No reset, repair, reinstall or security bypass is justified by this test. Composition generation must use a readiness marker before dispatch; no blind mutation retry.

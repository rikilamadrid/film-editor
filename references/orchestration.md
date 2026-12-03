# Production orchestration

## Assign work by dependency

The root owns the director’s intent, gates, dependencies and integration. For production with several workstreams, use the authorised harness’s native agent mechanism when it is available. Use its actual mechanism name in the record. If Pathfinder or another requested mechanism is unavailable, state which mechanism ran. If the harness supports one agent only, run the ready work serially and report that independent agent review and concurrent execution were unavailable.

Give each worker an entire bounded outcome with named output files, dependencies, ownership, constraints and acceptance checks. Ask for production-ready assets, assemblies or decisions with enough evidence for the next owner to use them. Allocate reasoning by decision. Use high reasoning for creative direction, complex editorial decisions and independent creative criticism. Where the harness supports the choice, use medium or low reasoning for routine classification, asset preparation, technical QA, documentation and presentation. Prepare colour direction and shot notes outside the exclusive Premiere path so the lease holder can apply them in supported, safe batches. Follow the user's model and mechanism choices.

Every brief carries one resource rule: intermediates (simulation renders, test stems, frames, filter scripts) go in a `scratch.py` job folder with a budget (`scratch.job_dir(...)` or `scratch.py run --name JOB --budget-gib N -- ...`; `storage.md`, "Job scratch"), which is deleted before the worker reports; the report states its peak size. Measurements that need no file (loudness and true peak of a mix: `audio_qa.py mix`) write none.

Start work as dependencies clear. While the Premiere owner edits or exports, workers can prepare the next assets, review permitted material or verify an earlier export. Begin review of each completed export as soon as it is available and eligible for review under the media permissions. An independent reviewer checks the actual export against the brief and delivery spec. Feed actionable findings to the Premiere owner promptly. Use the worker’s evidence at integration; repeat a check only when the task requires independent QA, the evidence is missing, or the result has changed. Avoid extra handoffs and duplicate reasoning.

## Standard production workstreams

For a complete film, plan these as separate workstreams (one agent may hold more than one; record which). Give each named outputs and an acceptance check. Sound has the same weight as picture.

| Workstream | Owns | Typical outputs | Depends on |
|---|---|---|---|
| Visual editor | picture rhythm and the editorial vocabulary (`editorial-vocabulary.md`): transitions, eased Motion keyframes, speed, compositions | `picture-vNN.json/.xml`, rendered assets with their source scripts, `timemap-vNN.json` for any retime | music markers |
| Sound designer | DIA / LOC / AMB / SFX events, continuous beds, J/L offsets, foreground map | `foreground-vNN.json` (first), `sound-design-vNN.json`, source-problem list | picture cut points |
| Music editor | phrase splices, entrances, recessions, absences | `music-vNN.json` | foreground map |
| Mixing engineer | corrective processing per source, levels, automation, merged XML, reference mixdown | `processing-vNN.json`, `<film>_vNN.xml`, `tracks-vNN.json`, `mix-reference-vNN.wav`, `audio_qa.py` report | the three above |
| Premiere operator (the orchestrator, lease holder) | import, verification, conform, track names, easing, export, the gain-only loudness step | sequence, export, QA | merged XML |
| Independent reviewer(s) | picture and audio critique of the export; matched-loudness A/B; continuity check against the previous version | timestamped problem list | export |

Write a short contract (one spec file per version) that every workstream reads first: the director's briefs condensed, films in scope, inputs, outputs, ownership, verified technical facts and hard rules.

## Operate Premiere under one lease

One orchestrator is the sole Premiere operator: it runs `session.py startup` (connector live with the active project named, a denied tool refused, the exclusive Premiere lease taken and verified) and then operates the live timeline, through the harness's connector tools or `scripts/premiere_client.py` (`premiere.md` §1). Workers (sub-agents) never call connector tools or the client, never open or write a `.prproj`, and never take, release or edit a lease; a brief that would need Premiere comes back to the orchestrator as a request. The orchestrator edits while coordinating the workers. Workers prepare, inspect permitted exports and report findings outside the live connector. Continue to follow `environments.md`, `premiere.md` and the project’s approval and media rules.

Confirm the intended project ID and, for sequence-targeted work, the active sequence ID immediately before each mutation. Re-read the active sequence ID after activation and the timeline after each mutation. Use the documented checkpoint and dry-run requirements. Batch only supported operations that can preserve these checks and whose partial results can be identified before a retry. On a mismatch or partial failure, stop the batch, inspect current state and resume only the remaining operations on the verified target.

## Record actual work

Keep the dispatch record with the project in its existing state or task record. Record actual agent or thread ID, harness and mechanism, model and reasoning setting when exposed, owned outputs, dependencies, start and end times, and current status. Record further runs separately when a worker resumes. Mark fields the harness does not expose as unknown. Report concurrency from overlapping observed intervals and name any planned work that ran serially. Preserve the project and harness handoff procedure in `environments.md`.

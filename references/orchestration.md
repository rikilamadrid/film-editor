# Production orchestration

## Assign work by dependency

The root owns the director’s intent, gates, dependencies and integration. For production with several workstreams, use the authorised harness’s native agent mechanism when it is available. Use its actual mechanism name in the record. If Pathfinder or another requested mechanism is unavailable, state which mechanism ran. If the harness supports one agent only, run the ready work serially and report that independent agent review and concurrent execution were unavailable.

Give each worker an entire bounded outcome with named output files, dependencies, ownership, constraints and acceptance checks. Ask for production-ready assets, assemblies or decisions with enough evidence for the next owner to use them. Allocate reasoning by decision. Use high reasoning for creative direction, complex editorial decisions and independent creative criticism. Where the harness supports the choice, use medium or low reasoning for routine classification, asset preparation, technical QA, documentation and presentation. Prepare colour direction and shot notes outside the exclusive Premiere path so the lease holder can apply them in supported, safe batches. Follow the user's model and mechanism choices.

Every brief carries one resource rule: intermediates (simulation renders, test stems, frames, filter scripts) go in a `scratch.py` job folder with a budget (`scratch.job_dir(...)` or `scratch.py run --name JOB --budget-gib N -- ...`; `storage.md`, "Job scratch"), which is deleted before the worker reports; the report states its peak size. Measurements that need no file (loudness and true peak of a mix: `audio_qa.py mix`) write none.

Start work as dependencies clear. While the Premiere owner edits or exports, workers can prepare the next assets, review permitted material or verify an earlier export. Begin review of each completed export as soon as it is available and eligible for review under the media permissions. An independent reviewer checks the actual export against the brief and delivery spec. Feed actionable findings to the Premiere owner promptly. Use the worker’s evidence at integration; repeat a check only when the task requires independent QA, the evidence is missing, or the result has changed. Avoid extra handoffs and duplicate reasoning.

## Plan the delegation first (default)

Before delegating, run `python3 scripts/orchestrate_plan.py dispatch TASKS.json --project ROOT [--phase ID] [--routing ROUTING.json]` (`plan` shows the same decisions without recording anything; `limits` shows the workstation alone). It detects the host (`--host auto`: Claude Code, Codex, or none), starts a session phase in the project's task ledger (`session.py task start --max-workers N`, under the project lease), and writes a static plan file (default `ROOT/.film-editor/orchestration/PHASE.plan.json`) that names the native delegation call for that host, or, where delegation is unavailable, an efficient sequential fallback: every task inline, in dependency order, one at a time, with the reason recorded. It chooses for each task, from its signals and the host's memory pressure, swap and CPUs: inline or a worker, the dependency waves and the phase's worker cap (at most three, fewer under memory pressure, none beyond the orchestrator when it is critical). Routing is session's: the model and effort come from the harness-discovered options in `--routing` through `session.py`'s `phase_route` (profile mechanical, standard or complex), and are recorded as `unknown` when no options are given; this tool names no model. It drops duplicated work (same `key`, or an output already current for its inputs), gives each worker a bounded context, one owned output (`output`, default `orchestration/PHASE/ID.md`) and a conclusion-only return, and says not to poll: wait for completion notifications, with a heartbeat of at least 1200 s as a fallback. Premiere work is always the lease holder's, inline.

Run loop (the orchestrator, one step at a time):
1. `orchestrate_plan.py next --state S` lists what may start now (dependencies done, the phase's worker cap respected, an inline task only when nothing else runs).
2. Start each with the host's own mechanism (Claude Code: the Agent tool with the listed model and `run_in_background`; Codex: a sub-agent; no delegation: do it yourself), then `start --state S ID [--worker-id AGENT]`. That is `session.py task dispatch`, so the per-phase worker cap, output ownership and run-identity checks apply and a refusal is reported, not bypassed.
3. On completion, `done --state S ID --summary "..."` (or `fail`): `session.py task complete-worker`, with the owned output as evidence. The worker writes that output; `done` refuses a missing or empty one and never writes it. A failed task blocks its dependants, which `status` names; nothing is started on a guess.
4. `status --state S` is the one machine-readable view (`schema orchestration/1`: counts, next, blocked, complete, phase, max_concurrent) that guided onboarding, command routing and resume read: they never need to parse the plan.

The session task ledger is the only record of what ran; the plan file holds the static plan and never progress, so status is always derived from the ledger. Neither spawns anything by itself.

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

For a phase with explicit completion evidence, the coordinator uses the existing `session.py task` record under the project lease.

```sh
session.py task start --project ROOT --id picture-lock-v02 --criteria editing/review-v02.json
session.py task dispatch --project ROOT --id picture-lock-v02 --worker-id AGENT --run-id RUN \
  --mechanism native --files editing/review-v02.json
session.py task complete-worker --project ROOT --id picture-lock-v02 --worker-id AGENT --run-id RUN \
  --evidence editing/review-v02.json
session.py task done --project ROOT --id picture-lock-v02
```

- The coordinator can make a small correction directly. Phases permit one active worker run by default. `--max-workers` raises the limit for independent work. `--application premiere` binds an owner phase to the current Premiere lease generation. Reclaim the phase after a new lease is established. The other Adobe adapters continue to use their operation-level leases.
- When the harness exposes routing choices, pass a `--routing` JSON snapshot with `harness`, `default_model` and `models` mapping available model IDs to available effort strings. Set `--profile mechanical`, `standard` or `complex` for the preferred effort, or request a discovered `--model` and `--effort` explicitly. Record actual settings with `--actual-model` and `--actual-effort` at completion when exposed by the harness. Requested and observed settings are recorded independently.
- Capture an observable budget with `--budget-tokens` and usage with `--observed-tokens`. The run record preserves an overage and the phase records peak active workers. Unavailable settings or counts are recorded as unknown.
- Settle a run from its harness completion with both IDs and its owned outputs. The task record hashes the evidence at completion and checks it again before closing the phase. Use `--reuse-evidence` when an existing proof still applies. Use `--outcome failed` or `cancelled` with a note when the run stopped without its outputs. Resume through `task list` and `task reclaim` when the old owner is confirmed gone. Reclaim keeps the active run records available for reconciliation. The record launches no polling processes.

## Keep the orchestrator productive

Delegation must shorten the critical path. It must never add waiting. While a worker, render or export runs, the
orchestrator keeps doing the next independent work. Examples: native edits that do not depend on the pending asset,
placeholder placement at the asset's final timing, the next section's assembly, or QA of an earlier export. Before
waiting, list what is blocked and what is not. Wait only when nothing independent remains. Then wait on completion
notifications with a bounded timeout. Never loop on a marker file.

Ask workers for incremental delivery where the work divides: first usable asset, then the rest. Integrate each component
as it lands. If a worker or render seems stalled, check actual progress before deciding: process CPU, output size or
frame count growing, and the latest log line. A process with no CPU and no output growth for several minutes is stalled.
Record it in the task ledger and recover or reassign it. Do not keep waiting. Native operations on the same application
stay serialized under the lease holder. Workers never touch them.

## Checkpoints and usage limits (every host)

Context and account usage run out without warning, and a new session (Claude Code or Codex) must be able to continue
from files alone. Treat these as separate measures: context-window use, the account's usage allowance, measured tokens
(`task --observed-tokens`), and anything only estimated. Use a percentage only when the host shows it. Never estimate one,
and never claim a monitor the host does not have.

Write a checkpoint with `session.py task update --project ROOT --id ID --note TEXT`, plus `session.py handoff` when
ownership changes. Each checkpoint records:

- host and harness;
- branch or worktree and the verified commit;
- uncommitted changes;
- active workers with their owned outputs;
- leases held;
- running renders and their PIDs;
- finished artifacts and test or QA results, with exit codes;
- what is blocked and on what;
- the next concrete operation.

Keep checkpoints short and incremental. Append to them; do not rewrite them. Private paths and production names stay in
the project's `.film-editor/` and the private coordination state. Never commit them to the public repository.

Checkpoint before:

- delegating substantial work, or starting a major implementation;
- an expensive native operation or a long render;
- integration or release;
- any known context reset, transfer or usage limit.

When reliable remaining-usage figures exist:

- **below 20%:** finish what is in progress and drop discretionary investigation;
- **below 10%:** start no new workers or unrelated work, write a complete checkpoint, and keep to bounded fixes, tests and a
  safe handoff;
- **below 5%:** start nothing substantial. Preserve changes and evidence, record blockers and the next step, and stop at a
  recoverable boundary.

Do not spend the end of an allowance polishing reports.

**Resume:**

1. Read the last checkpoint.
2. Verify it against reality: git state, the files on disk, `session.py task list` and `session.py recover`.
3. Establish who owns each surviving process from its working directory and parent, not its name. Never stop another
   session's process.
4. Reuse finished worker outputs whose evidence still holds.
5. Continue with the recorded next operation.

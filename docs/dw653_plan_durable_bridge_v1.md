# DW6.5.3 Plan-Bound Durable Gen2 Process Bridge — bounded smoke v1

Purpose: prove two reviewed, consecutive **distinct** PowerShell steps through the **existing** Gen2 host's durable process-attempt adapter. This initial release is a **synthetic local-only test fixture**, not a general-purpose Codexia host API. It does **not** authorize Stage 4C experiments.

The only commands accepted by this release are `python -V` and `python -c "print(653)"`, both executed via the existing `ControllerShellExecutionWorkflow` and `DurableStandaloneProcessCapabilityPort`. No GitHub operations, model calls, file writes to source repo, or merge.

The fixture uses explicitly synthetic Worker/Controller message IDs to create an independently reviewable Work objective; these are not real external ChatGPT messages. The production path will use actual reviewed ControllerCommandDecision records, after a separate full authorization model.

The module adds no new Core state, pack, workflow, process executor, scheduling policy, or local privilege escalation. Existing modified files are untouched. `prepare-smoke` uses a new, exclusive isolated journal directory, which must not already exist. `review` records plan-only human AttentionResponse; `drive-one` requires *separate per-step human approval* and creates at most one new process handoff; `reconcile` observes the previous attempt but never prepares or dispatches a missing attempt. Replaying `drive-one` with existing handoff is forbidden. `--resume-unconsumed` may only relaunch an attempt using an existing, unconsumed, durable receipt and requires a typed confirmation.

The current `ControllerShellExecutionWorkflow` does not itself claim completed Work after both steps. The expected result is two succeeded CapabilityNeeds and two durable ProcessAttempts; Work may remain ACTIVE. A later milestone must define completion criteria separately before general-purpose long-duration work.

Use a **unique empty journal directory under the existing pilot's local_host directory**. Do not delete/reset old DW6.5, DW6.4, or smoke journals.

Example commands (one step at a time; do not automate retries):

```powershell
$repo = 'W:\dev\codexia-daily'
$journal = "$env:LOCALAPPDATA\Codexia\pilots\adaptive-reservoir\github_pr_gate\local_host\dw653_plan_durable_smoke_v1"
$env:PYTHONPATH = "$repo;$repo\src"
python -B -m tools.dw653_plan_durable_bridge_v1 prepare-smoke --journal-dir $journal --workspace $repo
# Copy work_id from output, do not fabricate.
python -B -m tools.dw653_plan_durable_bridge_v1 review --journal-dir $journal --workspace $repo --work-id <WORK_ID>
python -B -m tools.dw653_plan_durable_bridge_v1 drive-one --journal-dir $journal --workspace $repo --work-id <WORK_ID>
python -B -m tools.dw653_plan_durable_bridge_v1 reconcile --journal-dir $journal --workspace $repo --work-id <WORK_ID>
python -B -m tools.dw653_plan_durable_bridge_v1 drive-one --journal-dir $journal --workspace $repo --work-id <WORK_ID>
python -B -m tools.dw653_plan_durable_bridge_v1 status --journal-dir $journal --workspace $repo --work-id <WORK_ID>
```

**Warnings:** Process execution has the Windows account's permissions. No OS sandbox is claimed. Do not use this proof to authorize arbitrary shell commands. Preserve any partial journal and inspect it rather than deleting or repeating the action. Scope must remain the bounded 2-step fixture. `status`/`reconcile` with the wrong Work ID or changed workspace fail closed.

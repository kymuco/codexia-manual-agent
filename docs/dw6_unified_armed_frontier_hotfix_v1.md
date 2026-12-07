# DW6.4 — exact armed-frontier hotfix, November 21 2026

## What failed

DW6.4's first `drive` attempt stopped with
`DW6.4 STOPPED (AutochatStop): UNEXPECTED_DW6_FRONTIER_continue_worker`.
After writing its one-shot WorkerContinuationStore grant, the DW6.4 `_worker_send`
called DW6.3 `a._probe`, whose contract deliberately allows only `idle` or
`interpret`. The freshly armed DW6 frontier reports `continue_worker`, so
this throws before DW6 `advance(requested="continue_worker")` and **before
any new remote Worker-send admission**. The DW6.4 state has already been
written `worker_send_admitted`, so blindly restarting `drive` is not safe.

## Patch

Change precisely one `a._probe` call immediately after `WorkerContinuationStore.arm`
to the raw `tools.dw6_governed_work_loop_v1.probe`, requiring `continue_worker`
with `worker_continuation_phase="armed"` and unchanged Worker/Controller IDs.
No changes to DW6.3, DW6.3.1, GitHub Gate, Controller, or underlying continuation.

Add a **one-off**, exact-incident read-only inspector and recovery tool:
`tools.dw6_unified_armed_recover_v1`. The inspector requires all of:

- The original DW6.4 grant digest `408fbc9a65dd...` and unchanged allowed policy;
- DW6.4 sealed state `worker_send_admitted`, zero new Worker turns and new PRs,
  the same SHA `2640db6e...`, the same PR #62 and Stage 3B plan;
- The exact original GitHub CI success, confirmed anew for PR #62 and current head;
- The unchanged Worker+Controller message IDs **and content hashes**;
- The durable DW6.1 WorkerContinuationStore record has **phase `armed`**, with
  the exact task bytes/hash and no worker response ID; `send_admitted`,
  `worker_known`, `verified` and any changed record all refuse recovery;
- No prior one-time recovery claim file; original delegation has not expired.

`inspect` causes **zero new local state writes, model sends or GitHub writes**.

`recover` rechecks the complete proof, prints its bound SHA-256 and asks for
`RECOVER <first12>`. It then writes a unique, durable recovery claim **before**
calling DW6's existing `advance` exactly once with the already-armed grant.
It does **not** call `WorkerContinuationStore.arm` again. If the Worker response
is canonically verified, the DW6.4 state advances to `interpret`, with one
Worker turn used. If any result is ambiguous, the claim blocks replay and the
old no-replay fences remain active.

The recovery claim is never removed automatically, even after success; it is
a durable proof this incident was already handled.

## Usage

Unzip in `Downloads`; from PowerShell run installer preflight and apply:

```powershell
python -B "$env:TEMP\...\install_dw64_armed_hotfix.py" --codexia "W:\dev\codexia-daily"
python -B "$env:TEMP\...\install_dw64_armed_hotfix.py" --codexia "W:\dev\codexia-daily" --apply
```

No `drive` yet. From `W:\dev\codexia-daily`, with `PYTHONPATH` including both
Codexia and `W:\dev\chatgpt-web-adapter\src`, run:

```powershell
$root = "$env:LOCALAPPDATA\Codexia\pilots\adaptive-reservoir"
$common = @(
    "--state-dir", "$root\github_pr_gate",
    "--registry", "$root\registry.sqlite3",
    "--store", "$root\work.sqlite3",
    "--auth-file", "W:\dev\chatgpt-web-adapter\auth_data.json"
)
python -B -m tools.dw6_unified_armed_recover_v1 inspect @common
```

Only if `EXACT_ARMED_FRONTIER_RECOVERABLE_NO_SEND` appears, a human can invoke:

```powershell
python -B -m tools.dw6_unified_armed_recover_v1 recover @common `
    --supervisor-file "W:\dev\codexia-supervisor-lab-v164\chat_turn_supervisor.py" `
    --model gpt-6 --reasoning-effort high
```

This WILL make **one new Worker send** after explicit `RECOVER <digest12>`.
Do not re-run after any error. First inspect the durable state and one-time
claim; ambiguous effects require exact reconciliation, not replay.

After `WORKER_CONTINUED_READBACK_VERIFIED` and state `interpret`, the normal
DW6.4 `drive` can resume without another grant. That command may create draft
PRs and send further Worker/Controller messages under the existing delegation.

## Tests and limitations

Tests simulate normal and stale state, expired grant, mismatched CI, changed
conversation, exact task hash mismatch, denied confirmation, one successful
continuation, ambiguous failure after claim, repeated attempts and the original
bad `_probe` regression. This is an offline-tested targeted repair; no live
Worker recovery has been performed by the package installer.

The recovery path deliberately only accepts the known exact incident; it is not
a generic way to clear a `worker_send_admitted` phase after arbitrary crashes.
It does not enable unattended operation with the PC turned off.

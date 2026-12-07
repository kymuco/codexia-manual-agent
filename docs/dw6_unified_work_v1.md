# DW6.4 — Unified Autonomous Work Loop v1

## Purpose and boundaries

Codexia is **not** a new research-planning agent. The existing persistent ChatGPT Worker chat is responsible for deciding the next task, preparing the code, interpreting CI evidence, fixing defects, and deciding when the authorized goal is complete. Controller is the existing command interpreter. The host is an event transport, scope enforcer, durable journal and GitHub CI monitor.

This pilot combines the previously proven DW6.3 **new-file draft-PR lane** and DW6.3.1 **same-draft bounded repair lane** in one fresh human-approved delegation. It reads GitHub Actions as the source of code-validation results. **It does not run Adaptive Reservoir tests or check out the repo on the operator's machine.** The `gh` CLI is used only to access GitHub (GitHub APIs for PR status, and read-only failed-run logs for diagnostics); the host itself must stay running somewhere while `drive` runs. CI remains cloud-hosted.

## Transition model

```text
new human-signed delegated goal (one authorization)
  → check CI for the exact OPEN DRAFT PR / pinned HEAD
  ├── CI_PENDING / NOT_OBSERVED → poll, no Worker send
  ├── CI_PASSED → same Worker chat: continue existing research plan
  │                    → Controller: no_commands
  │                    → exact new files under approved prefixes
  │                    → existing GitHub Gate: new stacked draft PR
  │                    → check CI for new SHA
  └── CI_FAILED → read-only GitHub Actions failure diagnostics
                       → same Worker chat: propose unique-string edits
                       → Controller: no_commands
                       → existing CI Repair engine: update only files
                         added by that same draft PR; never new PR
                       → check CI for repaired SHA
  → repeat within shared budgets, or stop with exact reason
```

`ci_evidence` is cleared after each new GitHub commit. After a terminal CI is observed it is replaced with the **latest exact-HEAD** result, including a successful run after a repair. Earlier errors survive only in historical GitHub Actions runs, not as the current success signal.

## Delegation

The fresh DW6.4 grant is **not** derived from the older grants' unused capacity or their expiration. It requires an explicit `UNIFIED <digest>` confirmation. The pilot bootstrap is restricted to the exact existing **completed DW6.3.1 PR #62 repair frontier**. Preconditions:

- Existing DW6.3 grant is terminal `blocked` at `DRAFT_PR_BUDGET_EXHAUSTED`.
- DW6.3.1 grant is terminal `complete` at `REPAIRED_PR_CI_PASSED`, and exactly binds the DW6.3 original plan, project, repo, branch and PR number.
- The latest DW6.3.1 repaired HEAD is still the current HEAD of the same open, unmerged draft PR, and GitHub Actions reports `CI_PASSED` for that exact HEAD.
- The existing persistent Worker/Controller frontiers are `idle` and agree with the last verified IDs from DW6.3.1.
- `tools/dw6_autochat_v1.py` and the pytest hotfixed `tools/dw6_ci_repair_v1.py` are installed unchanged. 

On approval: project/repo, conversation ID, source grant and plan hashes, initial PR/HEAD, allowed prefixes, maximum new drafts, repairs **per PR**, total Worker turns and expiration are SHA-256 bound. State is stored additively in `github_pr_gate/unified_work/state.json` with a checksum of the entire state. Previously persisted `autochat/` and `ci_repair/` records are not edited or deleted.

Default budget: **3 new draft PRs, 2 repairs per PR, 12 Worker turns, 24 hours**. CLI enforces at most 5 drafts, 3 repairs per PR, 24 Worker turns, 48 hours. Each next PR is stacked on the current verified PR head; only new files in original approved directories are allowed. Repair proposals are bounded to the exact source/test paths from the **current PR's own publication plan**, and use the existing CI repair parser and exact text replacement/CAS checks. No merge, push to main, generic tool execution, or arbitrary local shell is admitted.

## Safe use

From `W:\dev\codexia-daily` with `PYTHONPATH` including the Codexia repo, its `src`, and the CWA `src`:

```powershell
$root = "$env:LOCALAPPDATA\Codexia\pilots\adaptive-reservoir"
$common = @(
  "--state-dir", "$root\github_pr_gate",
  "--registry", "$root\registry.sqlite3",
  "--store", "$root\work.sqlite3",
  "--auth-file", "W:\dev\chatgpt-web-adapter\auth_data.json"
)
python -B -m tools.dw6_unified_work_v1 authorize @common `
  --max-drafts 3 --max-repairs-per-pr 2 --max-worker-turns 12 --expires-hours 24
# Inspect exact printed scope. If correct, type the requested UNIFIED <digest>.
python -B -m tools.dw6_unified_work_v1 drive @common `
  --supervisor-file "W:\dev\codexia-supervisor-lab-v164\chat_turn_supervisor.py" `
  --steps 256 --poll-seconds 30 --model gpt-6 --reasoning-effort high
```

To inspect without any sends or writes:

```powershell
python -B -m tools.dw6_unified_work_v1 status --state-dir "$root\github_pr_gate"
```

`drive` holds the existing DW6.3 per-project lock, so two drivers cannot run concurrently. Never delete the lock without verifying that no other process is alive and inspecting the admitted state first. Do not edit the state JSON manually.

## Fail-closed semantics

An in-flight phase (`worker_send_admitted`, `controller_send_admitted`, `prepare_admitted`, `publish_admitted`, `repair_prepare_admitted`, or `repair_publish_admitted`) is durably written **before** the corresponding effect. Any crash/timeout/unverified receipt leaves that phase and **blocks automatic replay**. The existing DW6 Worker/Controller fences and GitHub Gate/Repair receipts provide the lower-level no-replay boundary. No `drive` restart is safe without exact read-only reconciliation.

Different CI evidence between the initial observation and pre-send/preparation/pre-publication is a stop; a moved PR HEAD is a stop. A failed CI at the repair limit is a stop, **not** a new staged PR. The draft budget is checked after a successful CI **before** another costly Worker send. All model turns, whether for a new draft or a repair, share the Worker-turn budget. An explicit Worker `kind=complete` is accepted only in the next-stage lane that was reached from CI_PASSED.

A `STEP_BUDGET`-style stop of the `drive` invocation with persisted phase `check_ci` or `worker_resume` may be resumable after read-only review; this does **not** authorize re-running an in-flight send or mutation. A `blocked` state is terminal for this grant; do not overwrite it or extend the grant in place.

## Scope, evidence, and limitations

- This is an **offline-tested integration slice**. It does **not** claim successful live unattended DW6.4 operation until its first real run is observed. It does not run by itself when the operator PC is off; for unattended execution host the driver on a reliable remote system with the necessary GitHub/CWA credentials (outside the scope of this bundle).
- `GitHub Gate.check` is used unchanged; multiple conflicting CI runs against exactly the same commit can result in a conservative `CI_FAILED` even if a later rerun succeeded. Do not infer success from a previous CI when the SHA or run identity differs.
- The CI log extractor currently recognizes Ruff error IDs and common pytest failure/collection formats. Unknown failure formats stop instead of fabricating diagnostics.
- A Worker plan containing executable commands is escalated by Controller; DW6.4 does not execute them.
- The initial bootstrap only accepts the completed DW6.3.1 repair state. A generalized project bootstrap, multiple simultaneous projects, arbitrary file modifications, remote hosting, and autonomous post-merge workflows remain out of scope.

## Verification

Offline tests cover authorization and its rejection, exact current GitHub head/CI evidence, success/failure/pending routing, global budgets, path allowlists, all admitted no-replay phases, stale-evidence prevention, the correct CI evidence refresh after repair, stacked draft reset, completion, concurrent driver lock and a simulated complete **success → new draft → failure → same-PR repair → success → Worker continuation** sequence.

No live ChatGPT send or GitHub mutation is performed by this release or its installer. `authorize` performs read-only project/chat/GitHub preflight and writes only local signed grant state after explicit human confirmation. `drive` is the only command that can perform authorized external effects.

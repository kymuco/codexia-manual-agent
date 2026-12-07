# Codexia DW6.4.1 — Goal Continuity Gate v1

## Problem witnessed in the real DW6.4 pilot

The previous DW6.4 unified cycle successfully published and repaired draft PR #63 (TDNR-01 Stage 3C) and verified GitHub CI PASS for HEAD `48aa695b4f4cb68f080727fc2c02db2314a932a3` on workflow run `44923519514`. The same Worker then returned `{"kind":"complete","reason":"..."}`, which DW6.4 incorrectly treated as proof that the **entire** research program was finished. Its journal is terminal `complete`, `reason=WORKER_GOAL_DECLARED_COMPLETE`, with 1 draft, 1 repair and 3 Worker turns. The unused capacity in that grant is NOT authority to restart it.

DW6.4.1 is a **new additive controller**. It leaves the completed `unified_work/state.json`, previous `autochat/`, `ci_repair/`, Worker/Controller histories, and GitHub unchanged. After a NEW human-confirmed grant it begins in `goal_continuity/state.json` from that exact terminal source frontier, and reuses the tested CI-first new draft / same-PR repair machinery, shared per-project lock and durable no-replay fences.

## Program vs stage semantics

- `{"kind":"complete","reason":"..."}` from older Worker prompts is interpreted as **STAGE_COMPLETE only**, never `PROGRAM_COMPLETE`.
- `{"kind":"stage_complete","reason":"...","next_stage":"..."}` also marks stage completion and optionally suggests the next step, but **cannot create new GitHub files or prove research completion**. Under a CI-PASSED HEAD, DW6.4.1 sends at most ONE additional Worker turn for a concrete next increment without a new PR. A second stage-complete reply on the same frontier blocks at `NO_NEW_STAGE_PROPOSAL_AFTER_CONTINUITY_NUDGE`.
- New next-stage file proposals must still be a single JSON object with `base_sha, files:[{path,content}], summary`, optional `title`, matching the *current* PR HEAD and the **same** source/test allowed prefixes. New draft PRs are stacked on the current draft; neither program declaration nor mere text can mutate a repository.
- `{"kind":"program_complete","reason":"...","evidence":["...",...]}` is a **claim**, not proof. It creates a digest-bound journal record and terminal **BLOCKED** state `PROGRAM_COMPLETION_REQUIRES_INDEPENDENT_REVIEW`. GitHub CI proves code checks, but cannot alone prove pre-registered methodology, holdout independence, statistical significance, or scientific conclusions. Actual `PROGRAM_COMPLETE` requires a separate human/independent evidence-review gate, not implemented in v1. Negative research results can still count as a scientifically completed study.
- `{"kind":"blocked","reason":"..."}` requests human review; it never silently turns into continuation or an authorized action.

The grant includes the explicit human-approved `program_goal` string (16–120 chars) for the TDNR-01 scientific program. The host does **not** invent missing experiments, widen paths or self-certify a scientific result. A stage is *code/CI-complete* when its exact HEAD passes GitHub CI; that does not mean the entire program has satisfied its acceptance criteria.

## Bootstrap and grant

**Mandatory original source:** terminal DW6.4 PR #63 on `kymuco/adaptive-reservoir`, source state digest `51876071e15f5516c77f2bfbf8fabc57fc2512f5dfde84e9224afc002477ab1b`, HEAD `48aa695b4f4cb68f080727fc2c02db2314a932a3`, Worker `853c3cbe-301e-45c1-9679-03952203949d`, Controller `c2d2db2c-f53d-4e9f-ad0e-e0eb567922e6`. The source state must still be internally sealed, the latest active PR must still be open draft on that HEAD, and CI must still be PASSED with the same evidence. The persistent ChatGPT Worker/Controller IDs must still match the finished handoff and be `idle`.

Authorize once, with human typing `CONTINUITY <12-hex-digest>` after reviewing the complete scope. This is a new approval, not a reset, renewal, inherited budget, or reuse of the prior `UNIFIED` confirmation. Defaults: up to 3 new draft PR, 2 same-PR repairs per PR, 12 total Worker turns, 24h. Hard caps: 5/3/24/48h. No merge, no push to main, no local Adaptive Reservoir checkout/tests or shell. CI is from GitHub Actions only.

The CLI:

```powershell
$root = "$env:LOCALAPPDATA\Codexia\pilots\adaptive-reservoir"
$repo = "W:\dev\codexia-daily"
$cwa = "W:\dev\chatgpt-web-adapter"
Set-Location $repo
$env:PYTHONPATH = "$repo;$repo\src;$cwa\src"
$common = @('--state-dir', "$root\github_pr_gate", '--registry', "$root\registry.sqlite3", '--store', "$root\work.sqlite3", '--auth-file', "$cwa\auth_data.json")
python -B -m tools.dw6_goal_continuity_v1 authorize @common --program-goal 'TDNR-01: reproducible drift/noise study against paired baselines, with holdout and honest negative results' --max-drafts 3 --max-repairs-per-pr 2 --max-worker-turns 12 --expires-hours 24
# Confirm only if scope matches: CONTINUITY <digest>
python -B -m tools.dw6_goal_continuity_v1 drive @common --supervisor-file 'W:\dev\codexia-supervisor-lab-v164\chat_turn_supervisor.py' --steps 256 --poll-seconds 30 --model gpt-6 --reasoning-effort high
python -B -m tools.dw6_goal_continuity_v1 status --state-dir "$root\github_pr_gate"
```

Never blindly retry `drive` after an exception, interrupted send or GitHub error. In-flight phases are durably recorded **before** external effects and block replay. Even an apparently safe `check_ci`/`worker_resume` is resumable only after examining current state and source PR/CI/Worker frontier; don't reset state files or the shared lock. A terminal `blocked` is terminal for this grant. Like DW6.4, this is a running host process, not a background agent when the computer is off.

## Validation and limits

- The first release is **offline-tested only** and has not been sent live to Worker / Controller. Installer performs SHA validation, source-state read-only checks, and an offline test suite; it never sends messages or performs GitHub writes.
- New module's `goal_continuity/` state and effect plans are separate from DW6.4's previous `unified_work/` state. Existing modules are not modified.
- Final `program_complete` is deliberately a human-review boundary. Automating independent scientific validation is future work; adding it requires a separate evidence policy and separate authorization.
- The Worker can still output invalid formats, refuse or get blocked, and this code stops rather than retrying an admitted operation. No claim is made of indefinite autonomous execution.
- The existing GitHub Gate permits only new bounded source/test files under the original prefixes; report-writing or changes to existing project files need a separate reviewed permission and are **not** silently granted.

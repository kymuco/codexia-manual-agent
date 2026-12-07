# DW6.3.1 — Same-draft CI Failure Recovery (pilot)

This is an **additive** follow-up to DW6.3. It does **not** change or reset the
old `DELEGATE` grant, its budgets, or DW6.2's new-file-only GitHub Gate.

The observed failure that motivates this pilot is TDNR-01 PR #62, SHA
`524a9daf89cec76d9ef8b3161d1146a0ee7253ba`: GitHub CI failed Ruff
(`SIM102` in `tdnr_statistics.py`, two `SIM300` in `test_tdnr_statistics.py`).
The old autonomous run stopped with `DRAFT_PR_BUDGET_EXHAUSTED` after two new
draft PRs and three Worker turns. Nothing should be replayed or manually
reset just to try again.

## Authority and state

A **fresh human `REPAIR <digest>` grant** is limited to the **existing** open
PR #62, exact PR head SHA and base branch, and the two files originally added
by the published DW6.2 Stage 3B plan. The grant permits at most two **same PR**
edit rounds within a time bound. No new PRs, merges, local project commands,
new files, edits to `.github/`, or writes to `main` are permitted. The old
DW6.3 grant remains blocked and unchanged.

The new state is separate, under `github_pr_gate/ci_repair/state.json`.
After authorizing, the state machine runs:

```
FAILED CI -> read exact GitHub failed-run logs -> Worker continuation
         -> Controller no_commands -> prepare bounded edit plan
         -> update existing PR files with Contents API old blob SHA
         -> check same PR/head CI -> PASS / limited retry / BLOCK
```

- Worker is the planner and code author. It must return JSON with `base_sha`,
  `edits:[{path,old,new}]`, `summary`. Each `old` substring must occur **exactly
  once** in the current original source; each replacement is size-bound.
- Controller must independently interpret the latest Worker output as
  `no_commands` before any remote writes.
- Before publication, existing PR must be **open draft**, target branch/head
  unchanged, initial added-file set unchanged, remote file blob SHA exact.
  Each resulting Git commit must descend directly from the pinned head.
- The module journals a durable lock **before first remote mutation**;
  confirmed successes move to new CI observation. Ambiguous GitHub replies,
  crashes, interrupted CWA sends or Controller turns **must not be blindly
  replayed**.
- `gh run view --log-failed` is invoked with a fixed read-only CLI template to
  summarize lint failures. It is not a local project build or generic shell
  execution. GitHub Actions remains the source of tests and lint results.
- No automatic override of failed CI, stale PR SHA, expired grant, or
  ambiguous send/write.

## Installation

With Codexia's existing Python venv active, unzip the bundle to an isolated
folder. Execute the installer from that extracted directory:

```powershell
python -B .\install_dw631.py --codexia "W:\dev\codexia-daily"
python -B .\install_dw631.py --codexia "W:\dev\codexia-daily" --apply
```

The installer is add-only, rejects conflicting existing files and runs offline
regression tests. It does not call GitHub, CWA or execute code from Adaptive
Reservoir. It cannot start or authorize a live repair.

## Human-scoped recovery of PR #62

Set `PYTHONPATH` to Codexia and CWA source directories, as for DW6.3:

```powershell
$repo = "W:\dev\codexia-daily"
$cwa = "W:\dev\chatgpt-web-adapter"
$root = "$env:LOCALAPPDATA\Codexia\pilots\adaptive-reservoir"
Set-Location $repo
$env:PYTHONPATH = "$repo;$repo\src;$cwa\src"

python -B -m tools.dw6_ci_repair_v1 authorize `
    --state-dir "$root\github_pr_gate" `
    --registry "$root\registry.sqlite3" `
    --store "$root\work.sqlite3" `
    --auth-file "$cwa\auth_data.json" `
    --max-repairs 2 --expires-hours 12
```

Review **the exact scope printed**. Only type `REPAIR <digest-prefix>` if
it is acceptable for Codexia to autonomously change the two Stage 3B files
in **the same draft PR #62**. The authorize operation itself does not send
model messages or write GitHub. If the old PR head, branch, file set, CI,
Controller, or Worker changed, it should stop before requesting authorization.

After an accepted grant, run the bounded foreground driver:

```powershell
python -B -m tools.dw6_ci_repair_v1 drive `
    --state-dir "$root\github_pr_gate" `
    --registry "$root\registry.sqlite3" `
    --store "$root\work.sqlite3" `
    --auth-file "$cwa\auth_data.json" `
    --supervisor-file "W:\dev\codexia-supervisor-lab-v164\chat_turn_supervisor.py" `
    --steps 64 --poll-seconds 30 --model gpt-6 --reasoning-effort high
```

`drive` is a *foreground* bounded process, not a daemon. It must run on an
available host, but no local Adaptive Reservoir checkout, pytest or Ruff is
needed. The target CI runs in GitHub Actions. The live repair **has not been
executed by the artifact author**.

`status` is read-only:

```powershell
python -B -m tools.dw6_ci_repair_v1 status `
    --state-dir "$root\github_pr_gate"
```

If any exception, ambiguous phase or `BLOCKED` result appears, **do not delete
state/locks or blindly repeat the command**. Inspect the exact phase first.
An interrupted `drive` while in `check_ci` can be resumed later only after
reviewing the persisted state and confirming no in-flight effect.

## Deliberate limitation

This pilot performs a maximum of two repair rounds **on PR #62 only**, then
stops. It does **not** resume the original long-running research plan after
CI passes; that needs a separately approved, bounded autonomous continuation.
This avoids silently transforming an exhausted original grant into perpetual
permission. Generalized CI repair and long-running hosting are separate work.

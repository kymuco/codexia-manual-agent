# DW6.5 / Slice 1 — Exact-file scoped continuation for TDNR-01 Stage 4C

## Purpose

A **new, independent authorization epoch** may resume from the immutable terminal
DW6.4.1 state `NEXT_STAGE_FILE_POLICY:PATH_OUTSIDE_ALLOWLIST`. It cannot enlarge
or rewrite that parent grant. The proposed Stage 4C artifact is *one* Markdown
file (`docs/reports/tdnr01_stage4c_execution_review.md`) that the existing
Worker already drafted and the existing Controller already reviewed.

This is a **narrow first DW6.5 increment**, not general-purpose permission
renewal, not a local Windows executor, and not AgentRelay integration.

## Bound origin / exact scope

- Source project/repo: `adaptive-reservoir` / `kymuco/adaptive-reservoir`.
- Source terminal phase/reason: `blocked` / `NEXT_STAGE_FILE_POLICY:PATH_OUTSIDE_ALLOWLIST`.
- Source state SHA-256: `fb483eabdec863ca1e9cd1139ffbe836fef020fe3396b1b64a40156a7a37cb08`.
- Source PR #65, head: `fc4823b96e3c8c065952485a5765a01a67ce3001`.
- Source Worker: `dfeaad04-cf65-4edd-b646-50eef6ac0639`.
- Source Controller: `33bee043-8eff-4ca7-a088-4fab42690e18`.
- New permission is limited to the *exact* file `docs/reports/tdnr01_stage4c_execution_review.md`; not all Markdown files, nor the rest of `docs/reports/`.
- 1 draft PR; at most 1 same-PR repair; at most 2 further Worker turns; no merge or shell. CI is verified against the exact head.
- The existing terminal journal stays untouched in `goal_continuity/state.json`; new sealed state is stored separately in `goal_continuity/dw65_scoped/state.json`.

## Execution boundary

1. `inspect` is strictly read-only: validates sealed parent state, exact PR and CI,
   observed Work frontier, latest Worker/Controller identities, proposal base
   SHA and **content**, allowed path and filename. Emits stable proof digest.
2. `authorize` obtains a new **independent explicit human approval**, rechecks
   the entire proof after approval, and writes only a new sealed state file.
   It does not call the model or mutate GitHub.
3. `dw65_scoped_runtime_v1 status` reads the new state without effects.
4. `dw65_scoped_runtime_v1 drive` (a **separate human action**) begins in
   `prepare`: reuses completed Worker+Controller reviews, issues no duplicate
   messages, verifies exact source proposal bytes, prepares the original GitHub
   Gate plan, then publishes a new draft PR only within the new scope. CI failures
   may enter bounded repair. After first successful draft CI, the one-draft
   budget stops the epoch. `stage_complete` alone does not prove TDNR-01 research.

Any ambiguous GitHub write or model send stops without retry; inspect and
reconcile evidence before authorizing new work. A parent-state change after
new grant admission fails before any new external effect. A simple process
restart is **not** blanket permission to resume an admitted phase.

## Commands (PowerShell)

Set paths:

```powershell
$repo = 'W:\dev\codexia-daily'
$cwa = 'W:\dev\chatgpt-web-adapter'
$root = "$env:LOCALAPPDATA\Codexia\pilots\adaptive-reservoir"
$env:PYTHONPATH = "$repo;$repo\src;$cwa\src"
Set-Location $repo
```

Read-only inspect; no new grant or sends:

```powershell
python -B -m tools.dw65_scoped_continuation_v1 inspect `
  --state-dir "$root\github_pr_gate" `
  --registry "$root\registry.sqlite3" `
  --store "$root\work.sqlite3" `
  --auth-file "$cwa\auth_data.json"
```

After examining the inspect output, to explicitly delegate **one exact file**:

```powershell
python -B -m tools.dw65_scoped_continuation_v1 authorize `
  --state-dir "$root\github_pr_gate" `
  --registry "$root\registry.sqlite3" `
  --store "$root\work.sqlite3" `
  --auth-file "$cwa\auth_data.json" `
  --expires-hours 24
```

This requires typing `SCOPE <first 12 characters of proof sha>` by hand. The
CLI shows the new grant scope before asking. No content or PR is published
by this step.

New epoch status, read-only:

```powershell
python -B -m tools.dw65_scoped_runtime_v1 status `
  --state-dir "$root\github_pr_gate"
```

**Run only after separately reviewing the sealed new grant, never as part of
install/inspect/authorize:**

```powershell
python -B -m tools.dw65_scoped_runtime_v1 drive `
  --state-dir "$root\github_pr_gate" `
  --registry "$root\registry.sqlite3" `
  --store "$root\work.sqlite3" `
  --auth-file "$cwa\auth_data.json" `
  --supervisor-file 'W:\dev\codexia-supervisor-lab-v164\chat_turn_supervisor.py' `
  --steps 64 --poll-seconds 30 --model gpt-6 --reasoning-effort high
```

## Next DW6.5 increments

- Generalize from a one-document continuation to reviewed per-task scopes.
- Remove the fork of DW6.4.1 runtime in favor of an explicit, tested epoch-state
  interface; do not change active source behavior opportunistically.
- Unified remote-effect reconciliation and structured CI diagnostics.
- Windows Host capability registry, process ownership, stop semantics, budgeted
  permissions and API, *before* exposing Codexia to AgentRelay or Ragna.

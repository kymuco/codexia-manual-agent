# DW6.4.1 PR64 committed-repair reconciliation v1

## Incident

The authorized Stage 4A PR #64 repair was committed on GitHub, but the
local repair publisher recorded `blocked_ambiguous` after a later verification
failure. The parent goal-continuity journal remained `repair_publish_admitted`.

Exact anchors:

- Grant: `f5df4368463129bf5f6afd8b956f9f3c7b34db05ffea5875eb335a746b77f234`
- Continuity state: `017f456fb8bf6cb33a1f467653eb17b0b04351f8307a5fdbadcecd13938e3fe6`
- Pending repair plan: `6ad5890759ba9324fbd8c9b385bfb4cfb67196fd30b41bc0949ba329ef501eaf`
- PR #64: `codexia/adaptive-reservoir-a293d0b332f5`, based on `codexia/adaptive-reservoir-3f48a5bd5215`
- Previous HEAD: `711fa11583757b5ca384d85ddd24b0fdf6bb4a24`
- New HEAD: `3f79d7a4928f7429f577f981aa1a6c2066c63745`
- Exactly one modified file: `tests/benchmarks/test_tdnr_experiment.py`
- Authorized after SHA256: `3951ad872449f21abbc01533adcbbac76a0ace72b22d5169eb14790508d43934`
- Git blob: `8fb5ca54db1facae8d79938998328796ccc76915`
- Successful CI run: `45006106133`

## Contract

`inspect` is read-only, using local journal/plan/receipt + GitHub `GET`.
It checks exact state identity, plan, receipt and lock, committed branch tip,
PR status and changed-files scope, remote file bytes and both SHA systems,
commit parent, exactly one changed path, and CI success at current HEAD.

`recover` takes the same proof under the shared DW6 project lock, requires
one explicit `RECONCILE <proof-prefix>` confirmation, and verifies everything
again. It performs **one local state update only**:

- `phase`: `repair_publish_admitted` → `check_ci`
- `active_head_sha`: old → already committed new HEAD
- `repairs_on_pr`: 0 → 1
- `expected_worker_id`: the verified Worker that authorized this repair
- `history`: append exactly one `same_draft_repair` with recovery provenance
- `pending_plan_sha256`, `ci_evidence`, `mode`: clear to force fresh CI read on next drive

It does not modify the repair `blocked_ambiguous` receipt, `.lock`, or plan;
those are immutable proof that the remote write is *not* to be repeated.
It does not send to CWA, PUT/POST to GitHub, create PRs, merge, reset quotas,
modify the original DW6.4 journal, or resume the Worker.

Expired delegated time does **not** prevent recording the already-completed
remote effect. The next DW6 `drive` still enforces expiration and may stop.

## CLI

```powershell
python -B -m tools.dw6_goal_continuity_repair_reconcile_v1 inspect --state-dir "$env:LOCALAPPDATA\Codexia\pilots\adaptive-reservoir\github_pr_gate"
python -B -m tools.dw6_goal_continuity_repair_reconcile_v1 recover --state-dir "$env:LOCALAPPDATA\Codexia\pilots\adaptive-reservoir\github_pr_gate"
```

Never rerun `drive` from the admitted frontier; never repeat GitHub PUT. Run
`inspect` first. Only when the proof succeeds and the scope is reviewed should
an operator invoke `recover`, and only once. Then check status separately.

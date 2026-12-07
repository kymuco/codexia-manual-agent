# PI Product Pilot 1 — first useful diff, not another DW6 infrastructure milestone

This is an **opt-in, isolated proof of usefulness**, not a replacement for Codexia Gen2 or the established DW6 Worker/Controller lifecycle.

## Goal

Create one *reviewable* change for `unknown` versus explicit `0` in Player Intelligence. Measure the result, not the number of protocol features added.

## Deliberate compromise

For this first vertical, Codexia invokes the existing **Codex CLI** as a temporary tool-backed implementation worker. That external coding worker is not the earlier GPT-6/CWA Worker. This proof therefore tests the *product workflow* (bounded delegation → code diff → tests → human review), **not** whether CWA Worker tool-use is solved. After the first useful diff, integrate the proven workflow with Codexia's normal Gen2 Work lifecycle.

The previously unresolved DW6 Replan (`send_admitted`) **must remain untouched**: do not clear its fence, reuse its conversation, or resend its POST. This pilot is a new independent, human-authorized local experiment.

## Exactly what is authorized

- Base repo must be on `feat/genshin-real-talent-cost-preview`, clean, and at its currently observed HEAD.
- Create an independent `git worktree` and a new `feat/codexia-pilot-*` branch from that commit.
- One noninteractive `codex exec` run with `workspace-write`, approvals `never`, default no extra user config, finite timeout, and an explicit nine-file allowlist.
- Check changed paths, staging and diff size. Independently run four fixed PI Python tests using an explicit Python interpreter.
- Keep all output under an explicit run directory. Report `candidate_ready` only if a real diff is in scope and all selected tests pass.
- Never commit, push, merge, overwrite an existing run directory, or retry an ambiguous agent process.

**Caveats:** a CLI worker is a separate model-dependent execution engine, not a Codexia Gen2 `CapabilityNeed`. The worker's `workspace-write` sandbox is provided by Codex CLI; verify Windows sandbox support locally. The *post-run pytest* process is launched with the selected Python interpreter without an additional sandbox, so run only on a trusted PI checkout. UI TypeScript checks are not run automatically. `candidate_ready` means **ready for human review**, not accepted, merged, or proven correct.

## Local Windows invocation

First check `codex --version`, `git --version`, and that the PI repo is clean on the expected branch. Ensure the selected interpreter can run the PI tests.

Run from `W:\dev\codexia-daily` with the file `tools\dw_pi_product_pilot_v0.py` present:

```powershell
$repo = "W:\dev\codexia-daily"
$py = "W:\dev\codexia-m66-pilot\.venv-m66\Scripts\python.exe"
& $py "$repo\tools\dw_pi_product_pilot_v0.py" run `
  --repo "W:\dev\player-intelligence" `
  --worktree "W:\dev\pi-codexia-pilot-unknown-zero" `
  --run-dir "$repo\.codexia\pi-product-pilot-unknown-zero" `
  --branch "feat/codexia-pilot-unknown-zero" `
  --python "$py"
```

If the preflight reports a dirty branch or another location mismatch, **stop and inspect**, don't reset files or force the run. The script prints the exact scope and asks for `RUN PI-PILOT <digest>` before making any changes or starting the model.

Check local state without a network call:

```powershell
& $py "$repo\tools\dw_pi_product_pilot_v0.py" status `
  --run-dir "$repo\.codexia\pi-product-pilot-unknown-zero"
```

Review `review.diff`, `tests.txt`, `worker.jsonl`, and `worker.stderr.txt` in the run directory. Nothing is committed or merged automatically. If `send_admitted`, `unknown_worker_timeout`, `worker_failed_no_retry`, or `host_failed_no_retry` appears, **do not re-run the same attempt**.

## Product outcomes to record

`candidate_ready` / `tests_failed` / `scope_violation` / `no_changes` / `worker_failed_no_retry` / `unknown_worker_timeout`. Count human confirmations, useful changed files, test exit code, wall-clock duration, and whether the human accepts the diff. The next change to Codexia should address whichever actual defect prevents acceptance.

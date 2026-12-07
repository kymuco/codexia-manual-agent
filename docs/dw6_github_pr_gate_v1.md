# Codexia DW6.2 — Governed GitHub PR Gate v1

**Status:** additive local-first development candidate. No real GitHub write has been made through this new gate. This does **not** replace DW6, the Controller, the Supervisor, or Gen2 capability authorization.

A separate explicit host action for publishing code proposed by the **existing persistent Worker**. This is not a general shell command executor, a resident agent, an unattended GitHub writer, or a branch merge tool.

## What it actually does

1. **`prepare` (read-only to GitHub):** verifies the project's existing `dw5_project_binding_v1` and latest `dw5_controller_turn_v1` records from an open SQLite registry; requires the Controller to have reached `ready` for the latest Worker reply; retrieves the original implementation and optional correction from the same Worker conversation using CWA Direct HTTP; checks the exact model message IDs and SHA-256 hashes; applies exact, uniquely matching replacements; validates explicit allowed path prefixes, new-file-only budget, base commit and remote absence of files and target branch; persists an immutable, reviewed local publication plan with full text and file hashes.
2. **`publish` (human-authorized, one-way):** displays the exact plan and requires a fresh `PUBLISH <12-hex>` confirmation, rechecks GitHub state, writes an `admitted` journal and lock **before** any remote write, creates exactly one new `codexia/*` branch at the pinned base commit, creates only the planned UTF-8 files, then opens a **draft** pull request. It never modifies `main` directly and never merges.
3. **`check` (read-only):** verifies the created PR's branch, base and draft status, reads associated GitHub Actions runs and returns `CI_PASSED`, `CI_PENDING`, `CI_FAILED` or `CI_NOT_OBSERVED`, with failing job steps where available. It does **not** send another Worker model turn automatically.

Publication journal is at `--state-dir`, independent of the DW5 registry. If a remote write is ambiguous, all future `publish` attempts for the same plan fail closed. Inspect the remote repo and receipt manually; do **not** rerun the write.

## Installation

Extract the zip; from Windows PowerShell (Python 3.11+ with `pytest` installed):

```powershell
python -B .\install_additive.py --codexia "W:\dev\codexia-daily" --apply
```

Installer verifies module syntax, runs the supplied 34 isolated offline tests in a temporary copy, and **only creates** three previously absent paths (`tools/dw6_github_pr_gate_v1.py`, `tests/test_dw6_github_pr_gate_v1.py`, and `docs/dw6_github_pr_gate_v1.md`). Existing code, databases, existing artifacts, and `main` are never modified by the installer. Existing matching files are left unchanged; differing files stop installation.

## Prerequisites for actual GitHub publication

- The [GitHub CLI](https://cli.github.com/) executable `gh` must be present and authenticated in the user's account. `gh auth status` is a local preflight; the gate does not request or print credentials. The account must have permissions to create a branch, commit files, and create a PR.
- CWA `BrowserlessHTTPClient` is available through `PYTHONPATH` alongside Codexia `src`.
- The selected **exact** Worker reply must already have been interpreted by the existing Controller as `no_commands`. For an implementation + correction, the correction message must be the latest Controller-interpreted Worker message. If Controller is still behind, do the existing DW6 `--interpret` step **first**.
- Only use bounded scopes that the human has deliberately selected. `prepare` does not grant permission to `publish`. A GitHub CLI token may have broader privileges than this code gate. This gate is **not an OS security sandbox**.

## Example: reconstruct the earlier TDNR-01 candidate as a read-only rehearsal

**This example only prepares a plan. Do not publish it:** the valid TDNR-01 Stage 1 PR already exists as [#58](https://github.com/kymuco/adaptive-reservoir/pull/58). It can be useful as a fixture to verify the gate against real CWA messages. After the Controller has interpreted the correction, run:

```powershell
$repo = "W:\dev\codexia-daily"
$cwa = "W:\dev\chatgpt-web-adapter"
$root = "$env:LOCALAPPDATA\Codexia\pilots\adaptive-reservoir"
Set-Location $repo
$env:PYTHONPATH = "$repo;$repo\src;$cwa\src"
python -B -m tools.dw6_github_pr_gate_v1 `
  --state-dir "$root\github_pr_gate" `
  --repo "kymuco/adaptive-reservoir" prepare `
  --registry "$root\registry.sqlite3" `
  --project adaptive-reservoir `
  --worker-conversation "6b0011be-d220-83ed-8394-e802d22cc395" `
  --proposal-message-id "4a2b70d3-c6e1-4dd2-9bd8-ff22ebb478aa" `
  --proposal-sha256 "3df083e2ae8842a235d7ea6895c48e99abfb37d4a1d0a21d4a42a14f40c634fb" `
  --correction-message-id "ffa3457a-c49e-454c-b4d4-2b7bdfc116c3" `
  --correction-sha256 "55471bb5d5b90a5b160bb7166e3a45bf7fc61b0e6a6066c397df7ca687b512e9" `
  --auth-file "$cwa\auth_data.json" `
  --base-branch main `
  --title "TDNR-01 Stage 1 publication rehearsal — DO NOT PUBLISH" `
  --allow-prefix "src/adaptive_reservoir/benchmarks/" `
  --allow-prefix "tests/benchmarks/"
```

When successful, `prepare` returns `REVIEW_REQUIRED_NO_GITHUB_WRITES` and a deterministic plan digest. Running `prepare` a second time for the same exact plan intentionally fails with `STATE_ALREADY_EXISTS_OR_AMBIGUOUS` rather than overwriting the reviewed artifact.

## Future *new* candidate

Only when you have reviewed a new plan and explicitly authorized its publication:

```powershell
python -B -m tools.dw6_github_pr_gate_v1 --state-dir "$root\github_pr_gate" publish --plan-sha256 "<64-hex>"
# Review scope. Type PUBLISH <first-12-hex> ONLY if authorized.
python -B -m tools.dw6_github_pr_gate_v1 --state-dir "$root\github_pr_gate" check --plan-sha256 "<64-hex>"
```

No automatic retries, merge operations, AI sends, credentials handling or schedule/background activity are included. CI failures can be given to the Worker as a **new human-authorized DW6 continuation**, using the existing Worker/Controller flow.

## Offline tests and limits

34 tests exercise source hash binding, path allowlists, applied corrections, repository frontier binding, dry-run persistence, new-file-only GitHub writes, explicit human confirmation, journal fencing, ambiguous writes, CI reporting, and state tamper rejection. Tested in Python 3.13 here. Native Windows integration and real `gh` API sends are **not yet verified**; the first live publish must be a deliberately reviewed pilot in a safe repo.

# DW6.3 Autonomous Chat Loop v1 — CI-first, bounded

The Worker remains the planner in its **existing** ChatGPT project chat. Codexia
transports exact CI receipts and maintains admission, no-replay and publication
boundaries. No new planner/model is introduced.

This is an **additive experimental pilot** for the already installed DW6.1 and
DW6.2 GitHub PR gate. It does NOT modify those files, the DW6 registry, GitHub,
`main`, or any local project checkout during installation.

## What it does

One initial explicit `DELEGATE <digest>` admits up to N **additional** draft PRs
and M Worker continuation turns for one project/repo, one existing Gate PR,
one fixed path allowlist and expiry time. Only source/test *new files* are
allowed by DW6.2. It cannot merge or update any existing file.

The durable state machine is:

```
check_ci -> worker_resume -> interpret -> prepare -> publish -> check_ci
       \-> CI_PENDING (poll only)                \-> next draft PR
```

- The existing GitHub Gate `check` supplies CI evidence for the exact current
  PR commit; the program pins its `head_sha` and `pr_number` and revalidates CI
  immediately before sending another Worker turn.
- No local `pytest`, `ruff`, project clone, shell command from Worker, or local
  build is run by this module. GitHub Actions is the test execution boundary.
- The Worker chooses its next research increment. Its next response must be one
  JSON object with `base_sha`, `files:[{path,content}]`, and optional `title`,
  or `{"kind":"complete","reason":"..."}` when done. Controller interpretation
  **must** return `no_commands` before a Gate prepare may be attempted.
- `prepare()` uses existing canonical Worker message ID/digest, exact ready
  Controller frontier, new-file + path policies and remote base SHA checks.
- `publish()` is given a one-time authorization string *only within the previously
  confirmed grant*. The unchanged DW6.2 Gate still writes immutable locks and
  receipts before any GitHub mutation. It creates only a **draft PR**.
- CI failure evidence goes back to the Worker, but an **edit to a published file**
  is outside v1: it stops for human-approved extension/reconciliation rather
  than silently giving the Worker wider permissions.
- Crashes/ambiguous errors after a model send, Controller interpretation,
  prepare or publish admission stop permanently pending operator
  reconciliation. Do not delete state/locks to force retry.

## Installation

Unpack `codexia_dw63_autochat_v1.zip` anywhere. From the active Codexia Python
venv, run:

```powershell
python -B .\install_dw63.py --codexia "W:\dev\codexia-daily"          # preflight only
python -B .\install_dw63.py --codexia "W:\dev\codexia-daily" --apply # additive files + offline tests
```

The installer checks source SHA-256, existing DW6.2 Gate module signatures,
refuses any differing target files, copies only three **new** files, and runs
isolated offline tests. It does not send messages or perform GitHub API calls.

## First authorized pilot, starting at PR #60

Use the existing Codexia venv and set PYTHONPATH including CWA SDK src:

```powershell
$repo = "W:\dev\codexia-daily"
$cwa = "W:\dev\chatgpt-web-adapter"
$root = "$env:LOCALAPPDATA\Codexia\pilots\adaptive-reservoir"
Set-Location $repo
$env:PYTHONPATH = "$repo;$repo\src;$cwa\src"

python -B -m tools.dw6_autochat_v1 authorize `
 --state-dir "$root\github_pr_gate" `
 --registry "$root\registry.sqlite3" `
 --store "$root\work.sqlite3" `
 --auth-file "$cwa\auth_data.json" `
 --project adaptive-reservoir `
 --initial-plan-sha256 535f0769854bd6883198b4b1d5e703899f7542804c2f68a5a0b116fd23397846 `
 --allow-prefix src/adaptive_reservoir/benchmarks/ `
 --allow-prefix tests/benchmarks/ `
 --max-drafts 2 --max-worker-turns 3 --expires-hours 12
```

Review the *full* displayed scope. Only type `DELEGATE <digest-prefix>` if
unattended draft PR creation under that policy is intended. `authorize` itself
performs no Worker send and no GitHub writes. PR #60 is the **initial** PR and
does not count toward the draft budget.

To start the bounded drive (after delegation, from a persistently running
Codexia host):

```powershell
python -B -m tools.dw6_autochat_v1 drive `
 --state-dir "$root\github_pr_gate" `
 --registry "$root\registry.sqlite3" `
 --store "$root\work.sqlite3" `
 --auth-file "$cwa\auth_data.json" `
 --supervisor-file "W:\dev\codexia-supervisor-lab-v164\chat_turn_supervisor.py" `
 --steps 32 --poll-seconds 30 --model gpt-6 --reasoning-effort high
```

You can inspect the persisted grant and phase with:

```powershell
python -B -m tools.dw6_autochat_v1 status --state-dir "$root\github_pr_gate"
```

`drive` is **not** a daemon: it stops at budgets/terminal states or a safety
boundary. If long CI is pending, the loop polls at the specified interval
until its step budget is consumed; rerunning the drive is safe only when the
last phase is a confirmed non-admitted one such as `check_ci`.

## Host independence

**The GitHub Actions builds already run without the user's PC.** The Codexia
orchestrator itself still needs a live host process to read CWA/GitHub and send
new Worker turns. For actual laptop/desktop-off operation, run the installed
Codexia and this driver on a user-controlled remote VM with CWA credentials and
`gh` API access. Do **not** commit auth tokens or CWA `auth_data.json` into the
public repository or GitHub Actions workflow. This bundle does not set up a
remote VM and does not claim to have executed any online AI/GitHub mutations.

## Stop limits

- `worker_send_admitted` / `controller_send_admitted` / `prepare_admitted` /
  `publish_admitted`: **do not rerun**; inspect DW6 and Gate journals first.
- `blocked` on unexpected Worker output, altered PR head, elapsed grant,
  foreign chat turn, invalid Controller decision, unsupported file edits,
  or exhausted budgets: stop and review. No silent escalation.
- Stale `driver.lock` after hard termination: investigate state and audit logs
  before touching it. A lock alone is not proof that no effect happened.
- This is an experimental composition of existing DW6 APIs. Offline tests
  alone do not prove real CWA/Controller supervision or GitHub correctness.

## Known v1 limitations

1. No automatic amendment of existing files/PR after CI failures; such
   follow-up stops rather than bypassing DW6.2's new-file-only gate.
2. The Worker response is constrained to code proposals or completion JSON;
   complex intermediate research steps that don't fit this envelope may stop.
3. The initial grant expires within 48 hours; worker turns and draft PRs are
   bounded. There is no indefinite, hidden execution authority.
4. The pilot does not provide process hosting/scheduling; start `drive` on a
   continuously available host or integrate it into an external supervisor.
5. Read-only CI run evidence is from DW6.2 `check` and head SHA. Workflow
   architecture and coverage are determined by the target repository CI.

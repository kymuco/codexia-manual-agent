# Codexia Manual Agent

Codexia is a **portable governed runtime for durable delegated intellectual work**.

The repository name reflects the project's origin as a manually governed coding agent. The current Gen2 architecture is broader: Codexia owns the continuity and semantic lifecycle of delegated Work while keeping external execution authority separate.

> **Status:** alpha (`0.5.0a0`). Gen2 is the current product-development baseline. The standalone daily-use product is not yet considered proven; product proof is tracked through DW0–DW6.

## Start with a task

With the web extra installed and your own CWA session configured, run
`codexia` and type a goal in your language. Or pass it as one quoted argument.
A persistent Controller chat receives the goal first. It can answer directly,
delegate to a separate persistent Worker, replace it when useful, execute
authorized work directly, and manage follow-ups.
Neither a checkout nor GitHub Actions is required. Local files are not attached.
Every new Controller and Worker prompt includes GitHub and UI/UX Pro Max 2.0
mentions. The Controller keeps the goal and chooses one testable outcome per
assignment. The Worker receives the assignment, SCOPE and CHECK without the
full goal payload. Missing fields trigger one Controller correction before
REVIEW. A handoff in a Worker reply signals the Controller to narrow the next
assignment. Scope is expressed in prompts, not enforced by GitHub permissions.
Use history to inspect the delegated scope and evidence. Existing jobs keep
their original prompt format on resume. Availability depends on the
session. Verify actual changes on GitHub. Never submit credentials.

```powershell
codexia ask "Compare three approaches to handling interrupted tasks and recommend one."
codexia tasks
codexia show TASK_ID
codexia ask --after TASK_ID "Adapt the proposal to Windows."
codexia ask --resume TASK_ID
codexia ask --resume TASK_ID --wait
codexia publish TASK_ID
```

For an adaptive Controller/Worker task, `WAITING` is a resumable state, not
a result: the exact local dispatch is recorded, but its response is not yet
canonical. Inspect it with `codexia tasks`, `codexia show TASK_ID` or `history`.
By default, resume manually. With `--wait`, Codexia stays in the foreground
and retries read-only reconciliation of a visible pending turn, or honours an
explicit valid Retry-After. It never reads before the stored deadline, including
after restart. When the cooldown is unknown, it stops at WAITING rather than
guessing or repeatedly polling. Ctrl+C stops foreground waiting; the saved
dispatch is unchanged and a later resume continues the exact task.
No waiting state grants permission to resend an uncertain request. If a first
turn has no known conversation, use the existing explicit `--recover-chat`
procedure; branch conflicts and authentication errors still block. Do not
combine `--wait` with `--retry-unseen`, `--recover-chat` or `--max-turns`.

Set `CODEXIA_AUTH_FILE` or use `--auth-file` for a specific session. Otherwise
Codexia checks `~/.codexia/auth_data.json`, then on Windows the existing
`W:\dev\chatgpt-web-adapter\auth_data.json`. Use the same session for follow-ups.
The local task directory is `CODEXIA_HOME/tasks` if configured, otherwise
`%LOCALAPPDATA%\Codexia\tasks` on Windows or `~/Codexia/tasks` elsewhere.
Keep it private. It contains the task, conversation identifiers, replies and
a UTF-8 `result.md`. Make a copy to edit. The archive command verifies the original.

Give the goal, target and permitted effects in ordinary language. For example:

```powershell
codexia ask "Review kymuco/example and compare open PRs. Read only."
codexia ask "Fix the date bug in kymuco/example on a new branch, add tests and open a draft PR. No merge."
```

The Controller or Worker can make authorized remote edits through native tools during the
task, before any local archive command. Prompts describe scope and account
(kymuco). They are not a permission sandbox. Use appropriate connector
permissions. Controller receives every Worker report and chooses the next
assignment, runs work itself, rotates the Worker chat, accepts the report,
returns a final answer or describes a blocker. Only one actor works at a time.
For exact GitHub CI evidence the Controller can request a read-only local
observer using an already authenticated kymuco gh session. It checks the
specified repository, head, branch, run attempt, job, step and optionally a
standalone marker in the job log. It does not prove independent product
behavior, and a job-log marker is not attributed to any particular step.
If gh or the evidence is unavailable, the Controller sees that result and
can choose another verification method. No credentials are solicited.
A reported DONE is not independent verification. History contains messages,
not a tool audit. Use `--review` to request extra independent checks.

Tasks run in the foreground without a default message cap. Each exchange uses
additional requests. `--max-turns 5` budgets five new messages across both chats
for this invocation. PAUSED retains the task. Use `codexia history ID` for
the goal, private chat links and dialogue. Use `codexia ask --resume ID` after interruption. Repeated
assignments are first returned to Controller for a change of strategy.
Malformed routing may stop with REVIEW. The new transport recovery retries
only transient failures before send admission; a known delivered turn can
be checked by read again while it is pending. No automatic replay of an
uncertain send. HTTP 429 is retried only with a usable explicit retry delay.
History includes redacted transport status, any saved CI observations and
metadata visible on the canonical conversation ancestry. These metadata
are partial evidence, not a complete native tool audit.
A lost follow-up is checked without resending. For a lost first message supply
`--recover-chat UUID` for the affected chat. Check remote effects before retrying.
Use `--after ID` for a new goal in the same pair of chats. Old tasks resume
under their original protocol. Following up on a legacy result starts fresh
with the prior goal and saved answer as background. If the inherited Controller
parent changed before the first follow-up send was claimed, Codexia retains the
original intent and observation and starts a fresh Controller with the saved
human context; it retires the inherited Worker too. This never replaces a
claimed or uncertain dispatch, nor changes the chat in the middle of a task.
A follow-up without an explicit repository reference can use the previous
explicit human goal for read-only `CI_CHECK`; model reports cannot expand that
scope. New tasks instruct both native roles to inspect effective branch rules
before repository writes, including feature branches. This is a native-model
preflight instruction, not a technical interception of connector writes.

`CI_CHECK` uses the GitHub CLI for scoped read-only observations. The separate
`publish` command invokes it to export a DONE result. It checks the
kymuco account, previews the exact Markdown and requires `PUBLISH`. It creates
`artifacts/TASK_ID.md` on a new `codexia/tasks/TASK_ID` branch of
`kymuco/github-workspace`. No automatic push to main, merge, or pull request.
An interrupted publication may already have created its branch. Check it first.
For the separate governed draft workflow, use `runtime delegate` instead.

## Core idea

Codexia is built around a strict separation:

```text
model intent != execution authority
```

A model may reason, progress Work, delegate child Work, request capabilities, produce artifacts/evidence, ask for human judgment, or make a completion claim. None of those acts automatically grants permission to execute a process, mutate a workspace, change Git state, use the network, or perform another external effect.

Important invariants include:

```text
worker output != WorkCompletion
AttentionNeed != approval
CapabilityNeed != host authority
CapabilityOutcome.UNKNOWN != retry permission
restart != replay
```

## Current Gen2 runtime

The current Gen2 baseline includes:

- durable `Work` with exact ingress identity and append-only chronology;
- `Workflow` / `WorkflowRun` progression;
- `Role` / `RoleRun` bounded cognition;
- durable child-Work delegation;
- `ContextProjection`;
- `CapabilityNeed`, durable capability handoff, and `CapabilityOutcome`;
- `AttentionNeed` / `AttentionResponse`;
- `ArtifactRef` / `EvidenceRef` relationships;
- `CompletionClaim` and guarded `WorkCompletion`;
- semantic `Pack` membership and exact Pack pinning;
- restart-safe durable Work-yield projection;
- finite bounded progression of one existing Work without a generic scheduler.

The unit Codexia owns is **Work continuity**. Host environments remain responsible for concrete external authority and effects.

## Durable Work lifecycle

A simplified Gen2 flow is:

```text
human / host delegates Work
        ↓
Work
        ↓
Workflow / Role cognition
        ↓
optional child Work
optional CapabilityNeed
optional ArtifactRef / EvidenceRef
        ↓
AttentionNeed when genuine human judgment is required
        ↓
CompletionClaim
        ↓
guarded WorkCompletion
```

Current durable host-return projection recognizes only:

```text
COMPLETION
    exact guarded WorkCompletion

ATTENTION
    exact AttentionNeed at the current Work chronology head

NONE
    no current durable return frontier
```

`NONE` is not a Work state and does not mean that progress is automatically safe or required.

## Bounded progression

One existing Work can be progressed under an explicit finite budget.

Mechanism-level results include:

```text
YIELDED
BOUND_EXHAUSTED
QUIESCENT
TERMINAL_NON_YIELD
```

These are not canonical Work states. They describe only the result of one bounded progression call.

Each bounded semantic step is tied to the exact observed Work frontier. Concurrent durable changes invalidate stale progression decisions before they can continue from the old frontier.

## Standalone viability

The SV1–SV4 line proves increasingly strong standalone properties:

- **SV1** — real standalone process Work from ingress to guarded WorkCompletion;
- **SV2** — restart-safe continuation of the same Work without redispatching already durable handoffs;
- **SV3** — durable process attempts, one-shot authority consumption, and an independent runner;
- **SV4** — exact runner-liveness ownership and safe hard-kill reconciliation to `UNKNOWN` without replay.

These proofs establish that Gen2 can survive real external-effect boundaries without making Codexia itself a general authority root.

## Historical runtime and research substrate

The repository also retains the earlier governed runtime and computational-lab lines:

- **M1** — bounded read-only model/runtime foundation;
- **M2** — governed process/workspace/patch/Git authority and execution;
- **M3** — durable sessions, authority chronology, and delegation recovery;
- **M4** — computational-lab contracts, governed execution, evidence, comparison, and bounded conclusion;
- **M5** — bounded governed automation;
- **M6 / Simple Work** — historical delegated-work continuity and product experiments.

Those lines remain valuable implementation history and evidence, but new product development should not treat M6.x / Simple Work internals as the normative Gen2 architecture.

See [`docs/roadmap.md`](docs/roadmap.md) for milestone history and [`docs/gen2_product_baseline.md`](docs/gen2_product_baseline.md) for the current product baseline.

## Current product roadmap

Gen2 product development is now tracked by the DW roadmap:

```text
DW0  freeze Gen2 baseline / retire legacy product branches
DW1  standalone Gen2 Work surface
DW2  Research Work Pack v1
DW3  real Research Work vertical
DW4  restart + genuine human-attention continuation
DW5  Software Work Pack v1
DW6  general daily-use delegated-work pilot
```

The roadmap is tracked in GitHub issue **#84**.

The development rule is intentionally failure-driven:

```text
real vertical
→ concrete failure
→ smallest missing invariant
→ bounded repair
→ rerun vertical
```

Major integrations such as HDE or a Runplane-backed technical host are intentionally deferred until the standalone Gen2 product proof is complete.

## Try Codexia on real Research Work (opt-in alpha)

There is now an operator-facing command built on **existing Gen2 Work,
Research Work Pack v1, and CWA Direct HTTP**. It handles up to four bounded
research/critique/revision/synthesis model turns, returns for genuine human
attention, and can materialize the resulting Markdown report. It does **not**
edit a project, run tests, commit Git changes, or grant model-selected effects.

On Windows, from a Codexia checkout containing
`tools/dw_research_http.py`, using the existing CWA Python environment:

```powershell
$env:PYTHONPATH = (Resolve-Path .\src).Path + ";" + "W:\dev\chatgpt-web-adapter\src"
$cwaPython = "W:\dev\chatgpt-web-adapter\.venv\Scripts\python.exe"
$cwaRoot = "W:\dev\chatgpt-web-adapter"

& $cwaPython -m tools.dw_research_http run `
  "Review the project state and propose the next bounded improvement" `
  --file docs\gen2_product_baseline.md `
  --send --cwa-root $cwaRoot `
  --auth-file W:\dev\chatgpt-web-adapter\auth_data.json `
  --out .\artifacts\research-summary.md
```

The command prints a durable `WORK_ID` before any model dispatch. Typing
`SEND` authorizes **up to four** model messages for that one Research Work;
without `--send`, `run` only creates a local Work. Explicit Markdown/TXT
files are embedded as *untrusted reference content* within the immutable
Work objective (16,384-character total limit), kept in the local SQLite
WorkStore, and sent to ChatGPT when you authorize the run. Choose files
without secrets you do not want to send.

If it yields `attention`, answer the displayed `human_question` and
explicitly resume the **same** Work:

```powershell
$workId = "<UUID printed as WORK_ID>"
& $cwaPython -m tools.dw_research_http answer $workId "Prioritize reliability"
& $cwaPython -m tools.dw_research_http resume $workId `
  --send --cwa-root $cwaRoot `
  --auth-file W:\dev\chatgpt-web-adapter\auth_data.json `
  --out .\artifacts\research-summary.md
```

Read-only status and explicit report export are also available:

```powershell
& $cwaPython -m tools.dw_research_http status $workId
& $cwaPython -m tools.dw_research_http export $workId `
  --out .\artifacts\summary-copy.md
```

Use `--store <sqlite-path>` **before** the subcommand for a custom local
WorkStore. Output creation is explicit and will never overwrite an existing
file. No HTTP POST is retried when a durable CognitionHandoff exists, even
after a crash. The CLI requires exact canonical assistant-message readback
before a successful cognition result can be admitted. Unknown outcomes
remain unresolved under Issue #88; neither the readback nor the model's
completion claim grants execution authority.

If the first response was a **plain report instead of exact Research Role
JSON**, Codexia preserves the original `role.completed` event and does not
retry the admitted handoff. The operator now reports
`INVALID_ROLE_OUTPUT_PRESERVED` and offers a read-only extraction of the
exact original text:

```powershell
& $cwaPython -m tools.dw_research_http status $workId
& $cwaPython -m tools.dw_research_http export-role $workId `
  --stage initial --out .\artifacts\first-role-raw.md
```

`export-role` creates a **new** file (never overwrites) and prints the
raw SHA-256. This is **not** a valid synthesis artifact, a repaired RoleRun,
or WorkCompletion; it is a salvageable human-readable model response.
Ordinary `resume --send` detects this state **before confirmation** and
does not make another HTTP request. The operator also supplies the full
nine-key JSON serialization schema to subsequent new Research Role prompts
without modifying the pinned role/Pack semantics. These instructions
improve compliance but cannot guarantee it; noncompliant outputs still fail
closed and are exportable. Existing Work chronology is never rewritten.

For some ChatGPT responses, the product renders a valid Research Role JSON
as one outer `<escape>...</escape>` block. `ResearchRoleOutput.parse()` now
accepts **only** that complete display envelope around an otherwise exact
nine-key valid JSON object. The immutable `RoleRun.output_text` is not
changed and `resume` on such a Work can continue from the next stage after
a fresh explicit `SEND`, without replaying the already admitted handoff.
Free-form Markdown, arbitrary HTML, multiple JSON objects, wrong stage,
extra fields and unsupported schemas remain invalid and exportable with
`export-role`. The wrapper does **not** grant effect authority.

This is the first useful **research/reporting workflow**, not yet the
DW5 software-maintenance automation product. Local code editing, tests and
Git changes continue to require their separate human-governed authority.

## Existing governed local execution surfaces

The older local-runtime surfaces remain available for bounded, explicitly governed work.

Read-only inspection:

```powershell
codexia inspect --workspace W:\dev\some-repository list
codexia inspect --workspace W:\dev\some-repository read README.md
codexia inspect --workspace W:\dev\some-repository search "TODO" src
codexia inspect --workspace W:\dev\some-repository git-status
```

Human-authorized bounded process execution:

```powershell
codexia exec `
  --workspace W:\dev\some-repository `
  --approve `
  --timeout 60 `
  -- `
  python -m pytest -q
```

These surfaces are not the future DW1 product UI and should not be read as a complete capability reference.

## Requirements

- Python **3.11+**
- Windows or Linux, depending on the capability being exercised
- Bubblewrap for Linux process containment where required

On Windows, the governed M2.5.1 HTTPS credential transport requires patched CPython with private `tempfile.mkdtemp()` directory semantics: CPython **3.11.10+**, **3.12.4+**, or **3.13+**. Older 3.11/3.12 patch releases and unproven alternative Python implementations fail closed for that transport rather than materializing a credential response in a namespace whose confidentiality is not established.

Some high-assurance mutation primitives are intentionally platform-constrained. Codexia fails closed rather than silently substituting weaker guarantees.

## Install

Core development install:

```bash
python -m pip install -e .
```

With optional ChatGPT web transport:

```bash
python -m pip install -e ".[web]"
```

With test tooling:

```bash
python -m pip install -e ".[test]"
```

## Test

```bash
python -m pytest -q
```

The test suite exercises successful paths together with denial, corruption, concurrency, replay, restart, ambiguity, and authority-boundary behavior.

## Documentation

Useful entry points:

- [`docs/gen2_product_baseline.md`](docs/gen2_product_baseline.md) — current Gen2 product baseline and DW policy;
- [`docs/roadmap.md`](docs/roadmap.md) — historical milestone roadmap;
- [`docs/architecture.md`](docs/architecture.md) — governed runtime architecture;
- [`docs/governance.md`](docs/governance.md) — project and authority principles;
- [`docs/hde_durable_work_yield_projection_v1.md`](docs/hde_durable_work_yield_projection_v1.md) — durable Work-yield projection contract;
- [`docs/hde_bounded_existing_work_progression_v1.md`](docs/hde_bounded_existing_work_progression_v1.md) — bounded existing-Work progression contract;
- [`docs/sv4_process_runner_ownership_reconciliation.md`](docs/sv4_process_runner_ownership_reconciliation.md) — hard-kill runner reconciliation.

Historical M1–M6 documents are retained for provenance.

## Security

Do not commit authentication state, cookies, tokens, private keys, or live credentials. See [`SECURITY.md`](SECURITY.md) for vulnerability reporting and the supported security posture.

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md).

Changes that expand authority, weaken fail-closed behavior, alter durable evidence semantics, introduce replay, or add new canonical Work semantics require explicit tests and review.

## License

Codexia is **source-available** under the [PolyForm Perimeter License 1.0.1](LICENSE).

The public license permits use, modification, and distribution for permitted purposes, but it does not permit providing others with a competing product as defined by the license.

Internal professional and business use is not prohibited merely because it is commercial. Separate written **commercial licenses** may be offered for competing products, OEM or white-label distribution, or other uses that require rights beyond the public license.

Because the public license restricts competing use, Codexia is not OSI open-source software. See [`LICENSING.md`](LICENSING.md) for licensing and commercial-use details.
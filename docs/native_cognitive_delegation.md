# Native Cognitive Delegation v1

## Evidence and decision

On 2026-12-13 the real one-message HSP trial produced draft PR #23,
head 1a25a9cd2b275233ca79bb7494e50905064cc9ca, from base
b9d9b6120483c2462fadbf008b87de5e34e4b065. The user log records 223.453
seconds and one outer chat request. Native connector activity is not a
count of model internal calls. Independent GitHub inspection confirmed five
changed files, open draft, unchanged main, and 508 tests passing on Python
3.11 and 3.13 in run 49074187740; checked-out merge tree equals head tree.
PR #22 (managed) had 505 tests and two changed files. Native adds targeted
regressions, early stop, API/UI explanation and documentation. This is one
paired warm task, not a general performance or cost benchmark.

## Product entrypoint

```
codexia runtime delegate --registry REG --repository owner/repo --auth-file AUTH --native-chat --github-login LOGIN "Improve the project..."
```

The opt-in sends one natural request using CWA. It does not use the managed
workspace or interpret the report as tool commands. The existing project
cognition claim, local ownership, sealed plan, durable canonical turn and
CI observation adapters are reused. It does not register/complete a Gen2
Work yet. Legacy and managed routes stay available. One new chat per
native activity; no automatic follow-up or fallback. Re-enter the same
command to recover known receipts or observe a pending/unknown effect.
After an ambiguous send, no automatic retry. A missing draft or unresolved
scope retains project ownership and needs reconciliation. A completed
draft/CI receipt settles the project cognition activity, not the goal.
Saved settled results are historical observations.

The local GitHub observer is GET-only. Native connector actual permissions
are independent of local gh identity and of the prompt. The host can
verify the observed branch/tree/PR/CI, not enforce provider-side scope or
prove no other effects took place. Native mode is explicitly opt-in for
a suitably restricted connection; never auto-approve provider actions.
Source/test/documentation categories are broad, not an editable file list.
The observer conservatively flags other paths and nonregular leaf changes;
it only checks the final tree, not every historical intermediate effect.
Existing CI can execute candidate code; owner must authorize that effect.
CI metadata does not prove checked-out bytes or behavior. No automatic
merge or authority widening, Android test, generalized native connector
sandbox, continuous activity, or automatic semantic repair is claimed.

## Feedback continuation

The HSP trial on 2026-12-13 continued the existing PR #23 conversation once.
The chat investigated actual provider acquisition and elected to leave the
exact head unchanged. It identified non-global price ranking, repeated HTTP
requests beneath the six planner-call cap, and absent real market latency
measurements. The operator log reports unchanged main and draft. These facts
support continuity and a justified no-change decision, not unattended long-term
ownership or a live market performance claim.

For activities created with the installed native delegation route:

```sh
codexia runtime feedback --registry REG --activity ACTIVITY --round 1 --evidence 'Observed facts'
```

ACTIVITY is the path returned by `delegate`; no new goal or chat is created.
Each explicit round admits a single natural continuation on the exact current
chat anchor and draft. Re-enter the same round with the same evidence to
observe, not resend. New rounds require the previous round to be settled.
Old evidence is bound to the earlier tree and is not a proof of a revision.
A lost response or unsettled CI retains the activity; a new project claim
cannot bypass an approved unfinished continuation. A prose decision not to
change code is valid. The host never parses the report into tool operations.
The operator must still approve each round; the sixteen-round limit is a
resource envelope, not an intellectual workflow. This route does not import
older standalone trial journals or register canonical Gen2 Work, prove
checkout identity from CI metadata, enforce provider ACLs, or automatically
recover a lost unobserved response.

## Evidence-triggered project advancement

```sh
codexia runtime advance --registry REG --repository owner/repo
codexia runtime advance --registry REG --repository owner/repo --evidence-head SHA --evidence 'New observed facts'
```

The current native activity is resolved from the existing validated project
claim history, not a new index or user-entered chat/round ID. The first
unconsumed CI observation, a new bound CI observation after a revision, or
additional operator evidence on the exact current head can justify one
continuation. The same observation and evidence do not trigger repeated
chat turns. An approved unfinished round is recovered before another is
considered; new evidence cannot replace a pending request. An unchanged
frontier yields awaiting_new_evidence, not successful goal completion.
A missing or non-native current activity does not create a chat. A pending
initial delegation must be reconciled through its existing command.

The route observes GitHub independently, validates prior receipts and
rechecks the project and selected observation at continuation admission.
It still uses the existing single-round approval and native permissions.
The model selects its method, not the host. This is evidence-triggered
advancement, not automatic semantic acceptance, an unattended scheduler,
standing write authority, or full project ownership. Operator text is
untrusted evidence; the head binding does not authenticate its claims.
No new Gen2 Work completion is inferred.

The independent HSP provider witness (run 49079439613) also confirmed the
cost/price tradeoff with a fake HTTP transport: native used 4 vs managed
12 transport calls for the second viable option, 0 vs 10 for covered-only,
12 each on all failures, and 2 vs 12 when a later option was cheaper
(90 vs 60 KGS). This is synthetic behavior, not live latency evidence.

## Canonical Gen2 evidence linkage (observation-only)

```sh
codexia runtime link-native --registry REG --repository owner/repo
codexia runtime list --registry REG
codexia runtime timeline --registry REG --work WORK_ID
```

Link the current settled native activity to one deterministic canonical Work
identity in the existing registry and WorkStore. The original goal and sealed
job identity are retained. Each settled native turn contributes two exact
EvidenceRefs (canonical chat receipt and observed draft/result record); later
feedback appends to the same Work. Digests bind the canonical sealed JSON
records, and exact source and prior-round validation is repeated on inspection.
A crash between evidence relations permits prefix recovery; retry neither
creates a second Work nor sends a message. Pending approved feedback is
reported as native_recovery_required. Missing activities create no Work.

This is a deliberately non-executable registry entry, not another runtime or
standing grant. The existing runtime factory cannot arm it; no WorkCompletion
is manufactured. The Work remains active. Native project claim/feedback
journals still own effect admission and recovery, and registration is local
only. A linked result is historical, not a fresh GitHub observation or proof
of provider-side scope. Imported evidence is not proof of semantic validity.
The explicit link command is a transitional reconciliation boundary; older
standalone experiments are not imported. Unattended execution is not enabled.

## Bounded standing observation

The existing foreground host loop can observe registered native Works only:

```sh
codexia runtime serve --registry REG --native-observation-only --sweeps 12 --poll-seconds 60
```

This opt-in mode is mutually exclusive with managed execution within that
loop. It neither ticks managed Works nor sends native messages. Each sweep
reconciles already durable local evidence for current linked native Works,
observes new GitHub evidence via the existing fixed GET adapter, and reports
whether feedback needs approval, recovery, or no new evidence exists. An
already persisted canonical response awaiting CI can be settled using the
existing feedback validation and Gen2 evidence linkage; the observer cannot
send, acquire a response, or create a fresh round. Unknown dispatches are
not resumed. The original activity identity is
rechecked before selecting evidence. Superseded Works are not advanced.
The same host-loop lock is reused. There are at most 120 sweeps, with 30–300
seconds between sweeps; this is not a wall-clock deadline or an HTTP request
budget. The observer uses the actual configured gh credentials and does not
send them to a model. Stop the foreground process to end observation.

A single observation is also available via `runtime advance --observe-only`.
No new feedback round or approval is created. Local evidence synchronization
by the host loop is an authorized local write, not a remote effect.

The existing program authority journal can enforce managed port effects,
not the internal operations of an opaque native connector. The observer
cannot establish provider-side scope, revoke a remote action, or grant
unattended native write access. No standing native effect authority is
admitted. No new executor, scheduler, WorkCompletion or background service
is created. Future effectful standing authority requires an independently
enforced scope and a new explicit owner admission.

## Independent review discovery (read-only)

The existing `runtime review --registry REG --work WORK_ID --verification FILE`
accepts either the full `codexia.native-review-verifier.v1` descriptor or a
`codexia.native-review-discovery.v1` descriptor with the same fields except
`run_id` and `job_id`. The owner still selects a trusted verifier commit,
workflow and named job/step for an exact target repository, head and tree.
The host resolves exactly one push run for the pinned workflow and commit,
checks the full count without filtering for success, resolves exactly one
named job, then reads the exact run and job metadata through the existing
verification path. Zero, multiple, incomplete, pending, failed or retried
runs do not become successful evidence. Only fixed GETs are admitted. The
resolved descriptor is rechecked after approval; the durable v1 review
record is unchanged, so an existing identical review is idempotent.

This removes manual lookup of ephemeral run/job IDs; it does not choose the
semantic experiment, launch a workflow, prove target checkout from metadata,
or grant effects. The trusted mapping between the verifier's code and the
target remains an owner judgment. No broad search for successful workflows,
no model dispatch and no target write. A ready-for-review pause is not
WorkCompletion. The full earlier descriptor remains supported.

## Native differential witness execution (optional local runner)

```sh
codexia runtime verify-native --registry REG --work WORK_ID --witness independent_test.py --runner-image sha256:IMAGE_ID
```

Before a review pause is recorded, an owner-selected external unittest file
can be executed against source projections of the exact base and draft head.
The existing Git readback and blob-byte validation pin both trees. Existing
project tests are excluded from the projection, and the same witness bytes
are inserted at a reserved path in both snapshots. All omitted files and
snapshot digests are recorded. The existing isolated Python container runner
and its durable claim/receipt contract are reused: no host mount, network,
image pull, credentials, arbitrary shell or model dispatch. Unknown outcomes
are not replayed. A single approved experiment per settled frontier bounds
the local work. Repeat with the same input to read known outcomes. The result
is appended to the same canonical Work before an optional review record;
new experiments cannot be inserted retrospectively into reviewed history.

This is owner-selected differential execution, not autonomous witness design.
The exit transition is not proof of meaningful test collection, independence
from candidate code running in the same interpreter, or semantic completion.
The projection is not a full checkout; dependencies and non-source resources
may be absent. An unavailable runner blocks rather than invents evidence.
The original remote-CI review path remains available for execution-independent
hosts. No native write authority, new runtime or automatic review is admitted.

The existing `runtime advance` automatically includes a bounded summary of
the current frontier's validated witness receipt if no explicit operator
evidence is supplied. The witness result is not an instruction or an effect
admission. A recorded review pause still takes precedence. The ordinary
feedback approval, durable request identity, and duplicate suppression remain
in force. The observer reports the exit transition without dispatching a turn.

## Model-selected research judgment

```sh
codexia runtime research-native --registry REG --work WORK_ID
codexia runtime verify-native --registry REG --work WORK_ID --proposed --runner-image sha256:IMAGE_ID
```

The first operation presents the original goal, exact draft and CI observation,
and bounded changed Python excerpts to one fresh proposal-only conversation.
The model chooses a falsifiable unittest witness or explains why no experiment
is warranted. The response must bind to the supplied context and cite an exact
observed excerpt. The durable canonical turn and validated proposal are retained
in the same Work as a research-proposal relation, not behavioral evidence.
The second operation resolves the current saved witness and shows its exact
source before separate owner approval for the existing container executor.
No automatic model send, code execution, publication or review is admitted.
Completed proposals are idempotent; unknown dispatches are not repeated.
New proposals cannot be inserted after verification starts or a review pause.

The context is a bounded projection, not a full project investigation.
A separate conversation is not evidence of model independence, and prompt-only
restrictions do not technically disable native connectors. The owner explicitly
admits the proposal turn; the host itself makes no GitHub writes. A proposed
witness may be invalid, irrelevant or deceptive despite syntax and excerpt
validation. Human review and observed execution remain necessary. Stopping
research is not semantic acceptance or WorkCompletion. Remote verification
remains separate; the model-selected remote execution route is not implemented.

A saved experiment proposal awaiting execution is surfaced by the existing
observer and advance operation as research_witness_approval_required instead
of opening another developer turn. Explicit owner evidence can still warrant
continuation. A stop proposal means no further experiment was selected; it
is not an acceptance or suppression of a failed CI. Once an identical witness
has executed, the feedback summary carries the hypothesis, falsifier and
bounded source excerpt along with the actual observations. A different manual
witness is never described using the unrelated research hypothesis. No model
turn is dispatched by observation.

## Portable remote witness handoff

The controller need not have Docker. With an approved image ID and existing
research proposal, export the exact projected source bytes and witness:

```sh
codexia runtime verify-native --registry REG --work WORK_ID --proposed --runner-image sha256:IMAGE_ID --remote-export
```

The returned request path is a bounded JSON capsule. Review it before transfer:
public repositories can still contain sensitive source. On a trusted Linux
Docker host with the same Codexia revision, the exact image already present,
and an existing dedicated state directory, run:

```sh
python -m codexia_manual_agent.standalone_host.native_remote_witness --request request.json --state worker-state --result receipt.json
```

Transfer the receipt back through a trusted channel; retain the same worker
state directory for recovery. Import with the same registry, Work, witness
selection and image using `--remote-result receipt.json` instead of
`--remote-export`. The owner must explicitly confirm receipt provenance.
The existing verification record and feedback retain the remote origin and
request/receipt digests. A digest is not a signature, and the transferred
receipt is not provider-attested. No local Docker execution occurs on import.
The observer reports pending remote evidence; it cannot dispatch remote work.

No generic remote GitHub dispatch, automated upload/download, Runplane grant,
or default-branch deployment is added by this change. The CI fixture executes
the portable handoff in a trusted test job; it is not a live provider service.
A worker running in a different state root may execute the same request again;
there is no distributed exactly-once guarantee. Unknown container effects
are fenced within the retained worker state. No semantic completion follows.

## Trusted SSH witness transport (opt-in)

The portable worker can be reached using OpenSSH instead of copying files.
Runplane's canonical process SDK is not a network transport; no Runplane
surface is changed. This adapter uses the existing portable worker, not a
new service or an arbitrary remote shell. The operator must configure a
trusted dedicated account on a Linux Docker host (or a Linux environment
on a PC), with a single forced command and no forwarding or PTY. Use a
separate credential; do not reuse general remote administration access.

The forced command is an absolute, installed Python executable invoking
`-I -m codexia_manual_agent.standalone_host.native_ssh_witness` with fixed
server-side `--state`, `--repository`, `--repository-id`, and `--image`.
The state directory must already exist and persist across connections.
Configure this in the host's SSH account/key restrictions (e.g. an
OpenSSH authorized_keys restrict,command= entry); the worker rejects
SSH_ORIGINAL_COMMAND other than codexia-witness-v1. No setup is automatic.
Keep the installed worker revision and image trusted, and restrict account
access to the dedicated state and required Docker execution. Docker daemon
access is highly privileged; this is not a multi-tenant hostile-user service.

Client profile (owner-created, absolute paths; independently verify host
keys out of band, never accept unknown or changed keys automatically):

```json
{
  "schema":"codexia.ssh-witness-profile.v1",
  "host":"worker.example",
  "user":"witness",
  "port":22,
  "known_hosts":"/absolute/path/to/pinned_known_hosts",
  "identity_file":"/absolute/path/to/dedicated_key"
}
```

```sh
codexia runtime verify-native --registry REG --work WORK_ID --proposed --runner-image sha256:IMAGE_ID --ssh-profile worker.json
```

The exact source and witness are sent only after VERIFY NATIVE approval.
The endpoint identity and key-file path digest (not private key bytes) are
bound to the existing intent. Strict host-key checking, explicit identity,
no agent forwarding or inherited SSH config, fixed command and bounded
binary messages are used. One execute claim is durable before any transfer.
If the response is lost, repeat the same command: only an observe request
is sent; it reads an existing remote receipt without starting a container.
A missing receipt remains pending; no automatic resubmission is allowed.
The local receipt is imported automatically after validating request identity
and the stored SSH observation, using the same native evidence and feedback.
No automatic GitHub write, model dispatch, merge or semantic completion.

The test suite uses an in-process protocol exchange and real Docker fixtures,
plus an opt-in disposable loopback sshd fixture on CI hosts with OpenSSH.
The loopback fixture checks real host-key verification, the restricted command,
execution and receipt observation. Its results do not establish deployment on
separate devices; check the exact CI log for whether the fixture ran. A successful SSH channel checks
host identity under the operator's known_hosts trust; it does not attest
worker code, machine integrity, or independent test meaning. The source
capsule may contain sensitive data even when GitHub is public; review before
approving transfer. The fixed endpoint is not portable across different
worker state directories and there is no global exactly-once guarantee.


## One-intention product journey

The existing native `runtime delegate` entrypoint observes pending initial CI
for a bounded interval and automatically links a settled draft to canonical Work.
The result includes the current Work and observation; no link-native command is
necessary. A historical activity cannot silently link another current project.

An explicitly configured `--follow-through-image sha256:IMAGE_ID` opts into
one foreground activity budget with a single START WORK confirmation: initial
draft and up to two model-selected research proposals (or stop), two baseline /
candidate isolated unittest pairs and two evidence-triggered developer feedback
turns on the same original draft. The second judgment receives bounded prior
witness observations and the latest developer report. Exact repeat tests on
an unchanged tree and runner stop without another execution. A budget limit is
reported separately from semantic readiness. Existing checks and durable receipts govern each
operation. No new cognitive loop, provider, transport or standing grant.
The owner authorizes model-selected witness code within the configured runner
and understands native connector prompt scope is not a technical ACL. No
automatic merge, semantic acceptance or new project objective. On re-entry,
known outcomes are reused and fresh effects require fresh consent; frontiers beyond the selected budget are not admitted by the initial bounded slice. A stop or a failure
may still require a human decision. This is a foreground product acceptance
slice, not an always-on project owner.


## GitHub-only product journey (preferred for repository development)

Use `runtime delegate --native-chat --github-login LOGIN --follow-through-ci`
with the existing registry, auth file, repository and natural goal. One START
WORK confirmation admits the initial draft and up to two evidence-triggered
continuations. The native developer chooses tests within the existing draft
and CI configuration; the host observes existing pinned GitHub CI. The host
does not run target code, start Docker, require an image, send a separate
research proposal or transfer an experiment to a worker. An unchanged
observation quiesces, a pending/unknown operation is not replayed, and a
previous review or experiment is not silently taken over. GitHub CI metadata
is not independent behavioral verification. No new workflow or merge.
The optional local experiment mode is separate, never an automatic fallback.


## Semantic continuation for the GitHub-only product journey

The two-round trial policy is superseded. With `--follow-through-ci`, the
owner admits foreground work on the exact same isolated draft until the
model recommends review, decides further work is not useful, identifies
a real blocker, requests material human judgment, or the operator cancels.
There is no feedback-round count used as a stopping criterion in this route.
The model may continue an investigation on unchanged CI/code. Under D294,
identical valid continuation judgments on identical observations do not stop
the activity; the model remains responsible for deciding whether further
investigation is worthwhile. GitHub-only target execution is unchanged.

A new feedback record opts into native-semantic-v1. Its natural report ends
with exact-head-bound judgment metadata, parsed from the canonical receipt.
Historical records retain their original prompt digest and remain readable;
legacy prose is not retroactively interpreted. Missing/invalid judgment
pauses truthfully. Green CI and a recommendation for review are not
independent behavioral verification or canonical WorkCompletion.
An unknown dispatch is never automatically replayed. A fresh invocation
requires consent for new effects; this remains foreground, same-draft
activity, not a standing grant or a new-project-task scheduler. Pending GitHub CI is observed until settled, cancelled or genuinely blocked;
no fixed polling count is a completion criterion in this route.
The optional local-runner route is unchanged.


## Resume existing native Work

`codexia runtime resume --registry REG --work WORK_ID` resumes the current
registered native Work in the GitHub-only semantic route. It reads the
original goal, account, auth-file reference, attempt and chat identity from
durable records. No repeated intention, new draft, Docker or new transport.
A historical/superseded Work is not eligible. Known feedback CI is observed
until settled without a new send or consent; an unknown dispatch stays
fenced. New model effects require RESUME WORK once in the new invocation.
The latest explicit model judgment appears in Work status as a historical
observation, not a canonical terminal transition. A recommendation for
review still requires appropriate evidence and completion admission.


## Explicit acceptance of one native Work

A model review recommendation is not completion. When the owner actually
accepts the specific result as satisfying the original Work objective,
`runtime accept-native --registry REG --work WORK_ID --head EXACT_HEAD --reason "why the result satisfies the objective"`
records one exact acceptance after ACCEPT WORK confirmation. The current
draft and its successful observed CI must match the saved frontier. Either
an exact model review recommendation or existing owner-selected independent
review record is needed. Pending feedback/research/verification blocks
acceptance. The criterion is explicit owner attestation, not automatic
semantic verification. An acceptance workflow and Pack start at acceptance,
not retroactively during earlier native development. Gen2 CompletionClaim
and WorkCompletion are admitted through existing core services. A durable
acceptance freezes further native actions on that Work; an interrupted
local completion can be resumed with the same acceptance arguments and
no new confirmation. No GitHub writes, merge, new Work, or project grant.
Completion is historical for the accepted revision, not proof that the
repository or its branch can never change externally. A broad ongoing
project objective must not be accepted merely because one improvement
is ready. Project-level delegation and autonomous successors are not
admitted by this operation.


## Model-selected successor Work

`runtime continue-project --registry REG --work ACCEPTED_WORK --direction "project direction"`
uses the exact accepted predecessor and an observed current main and previous
PR state. One START PROJECT WORK confirmation admits a native read-only
selection conversation and, if useful work is selected, one new isolated draft
using the existing GitHub-only semantic journey. No task or file list is
specified by the owner. The selector can instead stop, report a blocker, or
request a material human decision. It must not treat unmerged prior changes
as part of main. The selection receipt is durable, bound to the predecessor,
direction and base. The new Work records the predecessor and selection origin;
the predecessor remains completed. A stale base, competing activity or unknown
dispatch is not replayed or silently replaced. No local target execution, new
workflow, merge, previous draft mutation, or standing authority. Prompt scope
is not a provider ACL. A stop is not project completion. This admits one
successor draft, not indefinite project ownership; further delegation still
needs appropriate authority. Model selection and CI are not independent
behavioral proof.


## Foreground project responsibility for draft delivery

`runtime own-project --registry REG --work WORK_ID --direction "project direction"`
admits one foreground invocation with START PROJECT RESPONSIBILITY. It
starts from an accepted native Work or resumes a Work explicitly selected
under the same draft-delivery direction. The model chooses the next useful
improvement or stops, requests judgment, or reports a blocker. New Work
objectives explicitly concern delivery of a reviewable isolated draft.
An exact observed draft, successful existing CI and a current explicit
model review recommendation permit the separate native-draft-delivery
completion criterion. The originating selection binds the policy; older
objectives cannot be retroactively treated as delivered. This is not
owner-attested product acceptance or independent behavioral verification.
Previous deliveries are supplied as historical context. No preset Work
count, no local target execution, no merge, no automatic restart or
standing provider permission. A fresh invocation requires consent for new
effects. Resume from the current Work rather than re-running older
predecessors; unknown dispatches remain fenced. Cancel the foreground
process to stop further scheduling; an already dispatched external turn
may still have effects. Model judgment and CI remain insufficient for
asserting product-level success.

## Native text continuation stream recovery (2026-12-17)

For a native ordinary text turn with an existing exact conversation and parent,
Codexia opts into the pinned CWA 0.4.2 stalled-stream reconciliation capability.
CWA may observe the canonical conversation through read-only requests and
return the exact completed answer without replaying the generation request.
New chats, media turns and non-native turns do not enable this option.
Existing receipt validation, unknown-outcome handling and provider permissions
remain unchanged. This is not unlimited transport lifetime or proof of
recovery from every disconnection: CWA's own transport bounds remain, and
an unresolved outcome remains unknown. No new provider or execution path.

## Repository-first project responsibility

New project chat requests use GPT 6.2 Sol Instant (`model="gpt-6-2"`,
`reasoning_effort=None`) for selection, development, and feedback. This
sets the requested route. A provider-side model assignment requires live
verification. Existing receipts and unknown dispatches are never resent
to switch models.

A fresh registered repository can start without a predecessor Work ID:

```sh
codexia runtime own-project --registry REG --repository owner/repo --auth-file AUTH --github-login LOGIN --direction "Improve the project in this direction"
```

One foreground consent admits a first model-chosen reviewable draft and
subsequent distinct Work through the existing GitHub-only product loop.
The first objective has an immutable root origin bound to its intent,
account and base, not a synthetic predecessor. Subsequent Work retains the
existing successor relationship. Re-enter the same repository command to
resolve the current native activity; an unfinished exact activity is resumed
or observed rather than replaced. Existing `--work` entry remains supported.
Account/auth reference and existing delivery direction must match; ordinary
active Work cannot be reinterpreted retroactively as a draft-delivery Work.
A new invocation still requires consent for new effects. A root that finds
no worthwhile change must report that rather than manufacture a PR, but
the existing Native initial observation path still cannot canonically settle
a no-draft outcome. No standing authority, background process, merge,
new scheduler, or independent product acceptance is introduced.

### Recover a pending project chat

For a pending first send with a durable dispatch but no receipt, add
`--recover-chat UUID` to the same repository command. Supply the UUID of
the original private conversation. Codexia checks the exact user message,
prompt, final answer and current branch before saving the observation. It
does not resend the initial request. A missing or changed turn needs attention.
After that Work settles, omit the recovery option.

During foreground project work, a 401 on conversation read triggers one
in-memory session renewal per client and one retry of the read. An expired
session may still require sign-in. No authentication file is rewritten by
the renewal. The requested model may differ from the provider's actual route.

An explicit final `CODEXIA_PROGRESS: INCOMPLETE` can trigger up to two
same-chat continuations before a draft exists. A narrow compatibility check
also recognizes the old incomplete source investigation report with explicit
no-mutation and access statements. New sends require foreground consent,
unchanged repository basis, no observed branch and no prior draft or CI
binding. A blocked or inconclusive report, exhausted continuation budget,
or uncertain write stops automatic scheduling. These checks do not enforce
connector permissions. No-draft outcomes remain open for attention.

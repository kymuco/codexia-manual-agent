# DW8.3B.2 — Governed Draft PR Publication

Status: targeted simulated-GitHub implementation and regression, native/live acceptance pending.

`tools.dw83b_github_publication_v1` supplies `GitHubDraftPublicationPort`,
`BINDING`, `OPERATION`, and `PublicationGrant`. The host creates a canonical
CapabilityNeed with parameters repository, plan_sha256, base_branch, base_sha;
then supplies a trusted, exact grant with work_id, need_digest, those parameters,
resolved store_path and gate_directory, and expires_unix. The host must obtain
explicit approval of the grant digest before passing it as approved_digest.
The digest is a binding, not proof of a human's identity. No model text, handoff,
existing plan, or legacy approval automatically grants authority. Plan creation
and Worker/Controller provenance remain the existing reviewed DW6 preparation
procedure; this adapter does not itself interpret a Worker or prepare a plan.

The adapter verifies the exact canonical Need and Handoff, Work revision and
state, and existing gate plan (including paths, content hashes and budgets).
It saves exclusive admission and invokes existing gate.publish, adapting the
legacy confirmation string only after host approval. The API wrapper admits
only exact ordered branch creation, new file PUTs and draft PR creation, with
exact bodies; precondition reads are scoped. The first-write fence binds the
handoff to the existing gate admission before a mutation is sent. Before each
subsequent mutation, the branch HEAD must equal the last observed commit.
Expiry and canonical frontier checks precede external mutations. Gate locks and
receipts remain untouched by the adapter. The exact target branch is derived
from the approved plan, never from model-supplied raw endpoint/command text.

After the gate returns, independent GET readback verifies the open unmerged
draft PR's repo, base and head, changed-file count, exact compare base/merge
base, added paths and blob identities, and branch HEAD. PR identity is checked
again. The canonical succeeded outcome means publication observed, not CI pass
or goal completion. GitHub CI observation uses a separate Need (DW8.3B.1).
The exact result is exclusively persisted before canonical outcome admission.

Recovery reopens the same store and grant. A saved outcome is admitted without
remote calls; if absent, only a final gate receipt plus matching first-write
fence permits read-only GitHub verification. Expired authority does not prevent
observation of previously admitted effects. A partial/ambiguous receipt or
missing first-write fence blocks recovery; no retry, rollback, cleanup, new PR,
merge or main update is performed. Repeated recovery is idempotent. A failure
before gate admission cannot be used to adopt a later legacy publication.

Assumptions: one trusted host owner of the Work and gate directory, trusted
local filesystem, stable resolved paths, correctly configured GitHub API host.
The gate's multi-write publication is not atomic; separate WorkStore and
sidecar transactions and remote check/write races remain. HEAD checks detect
observed drift but do not implement compare-and-swap or eliminate concurrent
remote races. Exact base movement can block readback even if writes succeeded.
No generic goal grant, automatic planning, CI repair, new scheduler, or
StandaloneWorkSurface integration yet. No actual GitHub writes in these tests.

Tests: 24 new cases; combined regression 288 passed in 8.35 seconds (Linux,
Python sandbox). Native Windows and live API response compatibility pending.

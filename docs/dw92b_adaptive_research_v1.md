# DW9.2B.5 — adaptive development and reviewed research v1

## Scope and status

Additive implementation on the 858-file DW9.2B.4a source baseline. Historical
Pack bindings, Work IDs, journals and completion are not migrated or rewritten.
This is an **offline acceptance package**. The new canonical hosts explicitly
admit fixture-mode transport only. No real model send, GitHub mutation, remote
experiment, candidate execution, or scientific performance claim was made in
its creation or tests. The historical DW9.2B.4a live result remains accepted.

## Architecture

- `dw92b_adaptive_pack_v1`: reviewed-draft workflow/Pack v2.0.0, policy and
  role instruction digests versioned. One Gen2 Work, up to two proposal rounds.
  `repair_steps` is an explicit operator-pinned tuple of (job, required step)
  pairs. Empty tuple means no autonomous post-publication repair. The profile
  is immutable and included in the exact parent grant.
- `dw92b_adaptive_ports_v1`: reuses prior execution Profile, CI verification
  and pure readback methods. New slot binding `<canonical-work-uuid>-r1` or
  `-r2`; publication slots are not Work IDs. New branches are
  `codexia/dw92b-adaptive/<slot>`. Each candidate is compiled against the
  same frozen original base; no updates to old candidate branches or PRs,
  no force, merge, rerun, workflow change or cleanup. Exact two independent
  slots at most. Each POST is single attempt, guarded by the parent capability
  handoff, with its own checkpoint intent/receipt, followed by exact tree and
  PR readback. Only an identified completed failing CI with a failing explicitly
  pinned test step and no other failed required step permits another candidate.
  Pending/cancelled/skipped/ambiguous CI does not. Only job/step status evidence
  is supplied to the model, not detailed CI logs.
- `dw92b_adaptive_host_v1`: common frontier, exact native cognition reservation,
  capability intent/receipt, recovery, EvidenceAdmission and route composition
  used also by the research Host. Inherits native progression; no independent
  workflow state, scheduler, Program or WorkStore per call. The old DW89 Journal
  format is used only as authority/effect receipt storage. Final seal checks
  latest successful PR/CI again. Prior candidate history retained, including
  failed CI evidence; distinct head and PR identities checked. No historical
  draft closure. Completion is reviewed draft, not merged/delivered software.
- `dw92b_research_pack_v1`: one canonical reviewed-research Work, up to two
  rounds under frozen DW89 short-episode protocol. Scope includes predecessor
  SHA-256 and pinned head/workflow/audit identity. Each protocol compiled by
  existing DW89 compiler. RUN need binds Work, profile, plan, approved trace;
  campaign ID hashes the exact request plus deployment. The second round
  uses disjoint pinned seed set, distinct schedule and predecessor digest of
  first verified observation. No retuning, changed gates, publication or
  holdout. A valid `hypothesis_fail` may support WorkCompletion; negative
  findings are not infrastructure failures. Worker and Controller must echo
  exact assessment and supply rationale. Scientific validity is not claimed.
- `dw92b_research_ports_v1`: typed dispatch boundary, exact campaign/run/actor/
  workflow/attempt/job/step/artifact binding, durable dispatch intent/ack and
  readback checkpoints. Reuses bounded ZIP parser, canonical JSON parser,
  DW89 online replay, scorer and manifest recompilation. Archive raw bytes
  retained under a content-derived campaign path, exclusive create, fsync;
  verified before receipt, on EvidenceAdmission and again at final seal. Model
  context receives bounded summary, not full trace. `Dw89Transport` prepares
  the original typed GitHub workflow_dispatch request, calls legacy deployment
  audit and GET adapters; it is not admitted by the fixture-only Host. Its
  request construction was tested with a fake opener, deployment audit with a
  fake return. Real deployment audit requires the original DW89 fixture YAML
  and original publication/audit evidence. These external resources were not
  revalidated in this package; the supplied Python/docs source export does not
  contain the YAML fixture. No claims about its presence on the Windows machine.
- `dw92b_research_host_v1`: specialization of shared adaptive Host, using
  pinned archive root and per-need costs. Each RUN consumes 49,152 model-step
  units; deterministic compilation and seal consume one step each. Maximum
  two runs = 98,304 science-step units + three deterministic steps. In fixture
  tests the science-step units correspond to synthetic trace metadata, not
  training or remote execution performed by this package. Final seal recomputes
  all retained archives, not merely the latest result.

## Recovery and authority

No new authority from model output, previous result, missing response or a
restart. Parent grant binds Work, workflow, Pack, scope, budget, storage path,
branch slots or archive root. Each exact native cognition request gets its own
existing single-turn grant. Format correction uses separate RoleRun and budget.
Each completed capability records a receipt before canonical admission. Pending
handoff with matching durable outcome receipt can recover without external
calls. A missing receipt (including crash after external acknowledgement but
before parent outcome receipt) blocks, even if a checkpoint exists. There is
no observation-only recovery from partially finished POST or dispatch yet.
Unknown writes are never replayed. A revocation prevents subsequent effects;
trusted local single-owner execution assumed, not a security sandbox. Known
CI failures are verified observations; partial research infrastructure failure
currently fails closed instead of automatically retrying. Attention revokes
existing grant; answering Attention does not resume this version.

## Tests and acceptance

New tests: 13 development tests and 8 research tests. The final development
suite passed in one run (13/13, 59.72 s). Research: first four integration tests
passed before a test assertion failed because the expected inner archive-hash
exception is wrapped by CapabilityHostPortError. The fixed assertion verifies
that exact cause; the corrected tamper test and independent archive verifier
passed (2/2, 10.65 s). Two additional typed live-request/identity tests passed
(2/2, 0.80 s). Thus all 21 distinct new tests passed across separate runs.
No actual GitHub or model calls were performed. The full 192-case combined
Windows regression is pending. Older Windows acceptance: 170 passed and one
symlink test skipped; expected 191 passed, one skipped (or 192 passed if the
symlink operation is available). No changes to accepted sources.

Development scenarios include repair with two isolated draft candidates in
one Work, failed CI receipt recovery, pending CI/infra failure Attention,
duplicate candidate refusal, both drafts fail, ambiguous second publication,
slot/API scope, and explicit repair-step eligibility. Research scenarios include
one/two cycles with independent scorer and synthetic archives, receipt recovery,
unknown dispatch, changed retained archive before seal, incorrect identity/hash/
assessment, exact request body and moved head denial. Completion checks prove
canonical bounded protocol/evidence processing, not actual scientific performance.

## Next live acceptance prerequisites

Separate versioned live CLI/admission gate, explicit authorization for both
branch slots or the exact frozen research deployment, current read-only
preflight, independent CI log/artifact diagnosis policy, verified prior DW89
publication/audit/template, and exact live scope. No real effect should be
started from this package's fixture hosts. Before moving to permanent service,
verify adaptive live development and canonical live research with genuine
artifacts and bounded recovery. More general arbitrary repositories, new
research protocols, and partial external-effect reconciliation remain work.

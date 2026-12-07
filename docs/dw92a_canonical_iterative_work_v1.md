# DW9.2A — Canonical Iterative Work Composition, fixture acceptance v1

Date: 2026-12-04. Status: deterministic implementation batch verified on the
restored Linux copy. Windows acceptance and live capability composition remain
open. This is not a production universal runtime or a new authority grant.

## Source and scope

- Source baseline archive SHA-256: `24a1133a829068f46e0367d8765a4ca47faa7d840b8345687f91ea5abcece264`.
- Baseline HEAD: `9cc7b8e7d08f0d514f3686e019a03dbf79d321d6` (working-copy bytes, not merely the commit).
- Preserve all 830 supplied baseline files. The older 834+2 manifest is not available here; no claim of revalidating those additional historical bytes.
- New implementation: `tools/dw92a_iterative_work_v1.py`, `tools/dw92a_fixture_host_v1.py`.
- Tests: `tests/test_dw92a_iterative_work.py`.
- No existing source, historical journal, model conversation, remote repository or live work mutated.

## Ownership

The new versioned fixture Pack implements a common iterative policy on existing
`StandaloneWorkSurface`, `ComposedWorkHost`, and Gen2 progression. It derives
plan/critique/action/interpret/review/next cycle from the canonical chronology.
Every role and capability uses the original root Work. Two distinct candidate
cycles are required for these pinned fixture goals. Rejection stops progression
without fabricating a terminal result. The Pack does not own authority or dispatch.

`DW89 Journal` is used strictly as a bounded fixture grant, intent/receipt and
usage ledger. Its Program and checkpoint API are not used. Its stop event is
used only as grant revocation, not as semantic completion. The grant binds exact
Work, WorkflowRun, Pack, store path, fixture registry, budget and expiry. One
trusted host owner is assumed. No renewal, new live permission or new scheduler.

The fixture host routes cognition and capabilities through native Gen2 handoffs.
A durable receipt can be admitted via `CognitionTransportBridge` or
`CapabilityHostBridge` without redispatch. A missing receipt fails closed.
Revocation can leave uncertainty; it is not cancellation of an already issued
external request. In this fixture there are no actual external requests.

EvidenceAdmission registers only canonical CapabilityOutcome references after
checking exact journal receipts and the pinned oracle. Research uses two small
sum-of-squares calculations; development uses two in-memory text-normalization
examples, **not** a repository mutation or proof of software delivery. Expected
fixture values are independent constants. JSON comparisons distinguish numbers
from booleans and integers from floats. A review-attestation capability binds the
exact action outcome and actual canonical role transcript. The completion
criterion reconstructs the context digest of every role from prior observations,
role references and any attention response, checks two distinct results and all
four exact evidence refs, and delegates admission to existing Gen2. This is not
cryptographic authentication of external scientific evidence or of human authorship.

## Verification

Linux / Python 3.13.5:

- 14 initial new tests on the final hardened implementation: PASS (48.92 s).
- 5 additional new tests: PASS (15.87 s), including abrupt separate-process exit
  after durable capability receipt and restart in a fresh process.
- 54 existing targeted tests: PASS (25.60 s), with historical files unchanged.
- Total: 73 targeted tests, not a full regression.
- Independently inspected both completed fixture WorkStores: SQLite integrity ok,
  exactly 1 Work row each, revision 52, 8 RoleRuns, 4 CapabilityNeeds, 4 EvidenceRefs,
  one canonical WorkCompletion each. Full IDs in bundle ACCEPTANCE.json.
- Missing cognition/capability receipts, invalid evidence including float/int
  substitution, role rejection, premature completion, mismatched context,
  attention/answer, exhaustion, revocation and cross-profile reopen tested.

## Remaining work

This batch intentionally pins two narrow fixture profiles and a two-cycle
objective. It does not migrate DW8.9/DW9.1 production behavior, support arbitrary
Work or general re-planning, perform live CWA/GitHub/local effects, or prove
unattended production recovery. The fixture Journal is not a new general
production authority contract. Preserve the existing live adapters and exact
recovery mechanisms. After Windows acceptance, compose one already proven safe
live profile through the same canonical Work lifecycle, with a new scoped grant.
General capability profiles and recovery policy remain DW9.2B; permanent standalone
service DW9.2C; federation DW9.3. No PI, Gen3, retroactive completion or auto-merge.

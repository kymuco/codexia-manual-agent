# DW9.2B.1 — Dynamic Work and pinned capability contracts v1

Status: first restricted implementation slice; deterministic/injected cognition;
actual local filesystem reads and bounded arithmetic; no live provider or GitHub.
DW9.2A and the Gen2 Core remain byte-identical. This is not acceptance of all DW9.2B.

## Boundary and semantic owner

`tools/dw92b_dynamic_work_v1.py` is a versioned Pack provider over the existing
StandaloneWorkSurface, RoleRun, CapabilityNeed, EvidenceAdmission and Completion
Criterion. The workflow derives its next step from the ordered canonical roles
and capability outcomes. It owns no external effects, grant renewal or scheduler.
The host composes the existing ComposedWorkHost and reuses DW89 Journal solely
for permission, reservations and receipts. The host uses injected cognition;
there is no native Supervisor/CWA route in this slice. No external model sends.

The trusted Profile pins a kind, purpose label, capability specs and a maximum
of 1–4 rounds. Purpose is context only. The Work objective is generated as
`Verify and review all pinned <kind> capability keys: ...`. This is deliberately
not arbitrary product delivery or scientific hypothesis acceptance. The pinned
criterion independently verifies all required observations and requires final
Reviewer completion. Role decisions alone never establish successful effects.
The review seal is a trusted host attestation of the exact trace, not a new
semantic state or an independent security boundary against a compromised host.
The Gen2 criterion sees capabilities rather than the full role transcript; the
host checks the seal against canonical roles at dispatch. The criterion replays
the sealed trace and verifies the capability evidence and sorted EvidenceRefs.

## Contracts

* `Spec`: exact key, operation, version and canonical JSON payload; identity is
  its SHA-256 digest. Registered keys and scope come from the trusted host, not
  the model. v1 supports only `read-text` (explicit relative path and expected
  SHA-256, UTF-8, maximum 4096 bytes) and `sum-squares` (1–64 bounded integers).
* Path validation rejects traversal, absolute paths, Windows device names,
  reparse points and symlinks below the resolved trusted root. No repository
  discovery, shell, write, Git, HTTP, CI or remote dispatch. A trusted local
  owner and filesystem are assumed; path checks are not race-proof sandboxing.
  The allowlist must not contain secrets or private files not intended for the
  cognition context. No automatic secret scanning is promised.
* A read or computation result is checked separately against the pinned digest
  or arithmetic oracle. The evidence refs bind the admitted outcomes. A final
  coverage seal records exact trace, covered keys and digest. Failed reads are
  terminal failed capabilities, not successful evidence.
* Every new role sees canonical prefix, purpose, stage, round, repair state,
  covered keys, and an explicit response binding. Responses are strict bounded
  JSON with exact fields and allowed decisions. Existing DW89 strict parser
  handles its supported presentation wrappers and rejects duplicate keys and
  nonfinite values. Valid JSON with a wrong binding is a hard rejection.
* One format correction per stage/round with a fresh RoleRun and separate send
  and repair reservation. The bad original output and digest are retained. No
  replay of an old request. A new semantic round consumes cycle budget; critique
  rejection performs no action; interpret/review rejection can start a new
  bounded round. A premature complete request does not bypass coverage. A
  continue request after complete coverage yields attention instead of inventing
  another target. Attention in this slice is a boundary: a response does not
  automatically resume or grant new scope.

## Recovery and budget

Exactly one host owner. Handoff present with missing receipt blocks redispatch.
A durable exact receipt can be re-admitted to the same Work without another
port call, even after authority has been revoked (no new effects). Read retries
are limited to two attempts inside a single reserved logical dispatch, for
TimeoutError or InterruptedError only; each checks live authority. `steps` and
`dispatches` count logical operations including seal; observation records the
number of actual read attempts. Known mismatch, permission/missing file, path
rejection or exhausted transient read records a failed CapabilityOutcome with
classification; incorrect content is not retained, only observed digest where
available. Unknown exception or missing receipt is recovery-only, not retry
permission. Known failed capabilities remain blocked; automated domain repair
for them is not implemented. Parent Journal is unchanged; no claim of
concurrent revoke/in-flight atomic receipt behavior beyond the prior contract.
Completion revokes the parent grant. No implicit renewal or new permissions.

## Acceptance

`python -B -m pytest -q -p no:cacheprovider tests/test_dw92b_dynamic_work.py`

Tested: one/two/three rounds, both profile kinds, exact coverage, premature
completion, critique revision, format repair and repair exhaustion, wrong
response binding, scope rejection, cycle/send fences, known read failures,
transient read retry, recovery from saved receipt, no replay of unknown cognition,
revocation, unsafe path checks and independent result verification. Symlink test
may skip on Windows if the process cannot create symlinks. Tests run on temporary
source files and injected deterministic cognition, not real user repositories.

## Non-goals / next

No arbitrary model-generated patches, dynamic registration or shell execution.
No new core ontology, no HDE or AgentRelay integration, no migration of old Work.
Need generic remote repository/CI/experiment profiles, real PersistentCognitionPort
integration with exact grant and anchor handling, safe external GET retry/cache,
Supervisor-only recovery and substantive evidence revision. Only after those
are accepted should a bounded real repository/experiment be admitted. The
first slice does not demonstrate general autonomous scientific or product work.

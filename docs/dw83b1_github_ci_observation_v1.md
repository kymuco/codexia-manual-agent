# DW8.3B.1 — Canonical GitHub CI Observation

Status: implementation and targeted simulated-API regression, native Windows acceptance pending.

## Contract

`tools.dw83b_github_ci_observation_v1` implements `CapabilityHostPort` for
`BINDING` (`github-ci-observation` 1.0.0), operation `observe-ci`. Trusted host
composition supplies an `ObservationScope` (exact Work ID, Need digest, repository,
existing gate plan SHA-256, PR number, head commit), canonical SQLite WorkStore,
local existing gate directory and API dependency. The Need parameters must match
scope exactly. No authorization is inferred from model text, a handoff, or an
existing publication receipt. The host must choose the scope explicitly.

The port uses the existing DW6 `gate.check` rather than duplicating CI status
classification. It validates the existing plan digest, publication receipt,
canonical Need and Handoff, active Work and exact handoff frontier. It admits a
local observation before remote reads. Only GETs to the exact PR, exact head run
list and jobs of observed failed run IDs are permitted. It verifies repository,
PR number, open draft state, branch, head and PR association on matching runs;
refuses incomplete lists (including pagination), changed gate files and moved
head. A second PR read checks head identity at the end. This is an observation,
not a remote transaction or proof of an immutable snapshot. Empty PR associations
fail closed (actual GitHub response shape still needs live verification).

## Semantics and recovery

`CapabilityOutcome.succeeded` means **the observation was obtained**, not that CI
passed. `observation.ci.status` is the existing gate's classification for the
observed pull-request runs at the specified head. Even `CI_PASSED` is not proof
that branch protection, all required workflows, or scientific criteria pass.
`required_checks_verified` and `completion_authorized` are always false.
The observation includes the plan-file and publication-receipt byte hashes.

Admission and exact serialized outcome are exclusively created under the
canonical SQLite path's `.github-ci-observation-v1` sidecar directory; no changes
to legacy journals. `recover(request)` uses the original host-supplied scope and
canonical handoff, validates receipt identity and admits only the saved outcome
via the existing bridge. No remote calls in recovery, including repeated recovery.
If receipt is missing or invalid, stop. A fresh poll requires a new admitted Need
and host-selected scope. One Work progression owner is assumed; local sidecars
and WorkStore are not one transaction, and the local trusted filesystem is not
an adversarial security boundary. A copy/relocation of the database is not an
admission or replay authorization.

No publication, merge, repair, remote dispatch, model send, scheduler or new
Gen2 Core changes in this increment. The adapter remains in `tools` while it
reuses the existing pilot gate; product composition/package integration follows.
It is not wired into StandaloneWorkSurface or an autonomous Pack yet.

## Tests

Real SQLite WorkStore, CapabilityHostBridge and existing gate.check with fake API.
16 cases, including pass/failure/pending/unknown/absence, exact scope and receipt,
head movement, incomplete run list, missing PR association, transport failure,
changed gate input, recovery after receipt and before canonical admission,
repeat suppression and missing receipt. Targeted combined regression: 264 PASS
in Linux sandbox, no live API. Windows and real API acceptance pending.

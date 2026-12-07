# DW8.3C.1 — Governed GitHub workflow dispatch

Status: implementation and simulated acceptance, native/live acceptance pending.

This increment connects a single explicitly authorized `workflow_dispatch` to
Gen2's existing CapabilityHostBridge. It follows the exact `gh api` protocol
used by the TDNR-01 DW7.13 pilot (API version 2026-03-10), without importing
its historical run, grants, frozen-source constants or experiment-specific
validation. Existing source files are unchanged.

## Boundary

`DispatchGrant` is supplied by trusted Host after explicit approval of its
canonical digest. It binds one Work, exact Need digest, canonical SQLite path,
repository, actor, workflow ID and path, reviewed workflow SHA-256, branch ref,
expected head commit, canonical JSON string of non-secret inputs, and expiry.
One POST at most per admitted handoff. This is not an authorization service or
proof of human identity. The caller must ensure the workflow, its dependencies,
inputs, resource limits and effects are actually appropriate for the objective.
The port itself does not enforce runner-minute, cost, or job-count limits.

The port verifies the exact canonical Need and Handoff, active Work and unchanged
frontier. It checks actor, repository, active workflow, file bytes at the approved
commit, and branch head. It creates an exclusive fsync'd local intent before
POST. The only mutation is the exact workflow dispatch endpoint and payload.
The GH transport has an endpoint/payload fence and never retries in code.
The dispatch response must contain a positive integer `workflow_run_id`. The
port saves this ID before remote GET verification. Run ID, attempt 1, actor,
repository, head repository, workflow, event, branch and commit must match.

A `succeeded` dispatch Outcome means the run identity was acknowledged and
verified; not that it ran successfully, produced artifacts, met a scientific
criterion or completed the Work. `execution_verified` and
`completion_authorized` are always false.

## Recovery

The journal is rooted at `<canonical store path>.github-workflow-dispatch-v1`,
keyed by canonical handoff ID. Intent, ACK and Outcome are separate exclusive
records. Recovery with an exact local receipt makes no network calls. Recovery
with a saved ACK but no Outcome performs only a GET for that ID, even after the
original grant expires. A missing/invalid ACK, missing records, or mismatched
remote identity blocks; no heuristic selection of recent runs, new POST, or
rerun. A new Need is not automatic permission to retry the original effect.

Host must maintain a single owner of Work progression and trusted local storage;
this is not a tamper-proof journal or multi-host coordination protocol. WorkStore
and sidecar transactions are separate. Exclusive file creation and flush/fsync
are used, but physical power-loss guarantees and directory metadata durability
are not established. The branch ref check and POST are not atomic; a race may
start a different commit, detected only by run identity verification. Host
must review workflow code and use a controlled ref; checking bytes alone does
not constrain dependencies or subsequent workflow effects. GitHub may accept a
POST despite a lost response. Such an attempt remains blocked if ACK is absent.

Next: a read-only run observation port, then domain-specific artifact evidence
admission and an isolated live dispatch/recovery smoke. No legacy pilot re-run.

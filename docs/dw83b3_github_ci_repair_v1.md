# DW8.3B.3 — Canonical bounded CI repair

Status: offline integration; Windows and live GitHub acceptance pending.

## Boundary

`tools.dw83b_github_repair_v1.GitHubCIRepairPort` implements the existing
CapabilityHostPort contract. It accepts a trusted Host's exact `RepairGrant`
and approved digest. A digest is a binding, not authentication of a human.
The Host supplies previously verified Worker text, Worker message ID and
Controller message ID; this adapter does not perform live cognition or verify
a Controller decision on its own. Approval of the exact repair plan is required.

`prepare_repair_plan` is a GET-only preview using DW6 `_edit_plan`, not an
execution grant. It returns the exact plan including prior and proposed file
hashes, original draft PR and head, prior CI outcome identity, Worker digest
and Controller ID. `RepairGrant.parameters` binds the canonical Need to that
plan, source publication plan, repository, PR, prior head and prior CI Need and
Outcome. The grant also binds WorkStore and gate directory, and expiry.

The operation requires an earlier successful *observation* in the same Work
and Workflow with a terminal failed CI run and failed steps. Its publication
plan and receipt hashes must still match. A fresh exact CI observation must
match the earlier one before the repair plan is recomputed. New/changed CI
requires a new observation and approval, not a retry. Only existing new files
in the original draft are eligible, at most four bounded unique-text edits
according to the DW6 policy; empty and net no-op file changes are rejected.

## Execution

The canonical handoff must be the active frontier. The adapter creates an
exclusive local admission receipt, recomputes the exact approved plan, and
uses DW6 `_publish` directly (not `authorize`, `step` or `drive`). Legacy
repair state is isolated in a WorkStore-path-bound sidecar, not in prior pilot
journals. A separate first-write fence binds the legacy lock to the canonical
handoff. Only the exact sequential PUT bodies for approved paths are allowed.
Before each PUT the adapter checks expiry, canonical frontier, plan, draft PR
identity, base SHA and current branch head. Legacy blob CAS and commit-parent
checks remain active. No branch creation, new PR, merge, main write, shell,
model send, rerun or experiment dispatch is supported by this port.

After a complete legacy receipt, GET-only readback checks the PR, branch,
commit chain, full old-to-new changed file set, and remote blob hashes. It
returns a successful `CapabilityOutcome` with `kind=ci-repair`, the new head
and edited files. It explicitly does not claim CI passed or Work complete.
Observe CI again using a new CI Observation Need for the new head.

## Recovery

If the local outcome receipt exists, recovery admits it without GitHub calls.
If it does not exist, a completed legacy receipt and exact first-write fence
permit GET-only readback. Expiry does not prevent observation of the prior
effect. Missing/partial/ambiguous receipts are blocked; no replay. Already
admitted canonical outcomes return idempotently. No old DW6 grant is extended.

## Limitations

One exact repair per grant, not a whole research goal grant. More than one
repair requires new Need, failed CI evidence and authorization. This does not
implement the full CI repair cognition loop or automatically detect weakened
tests; the Host must review the proposed changes. GitHub Contents writes are
not atomic across files; a blob CAS cannot atomically guard the branch tip.
Pre-write checks and post-write ancestry/readback detect many races but do not
eliminate them. Partial and ambiguous effects still require reconciliation.
As in earlier DW8 slices, one Work progression owner and a trusted local
journal filesystem are assumed; no atomic cross-store transaction or external
exactly-once guarantee. CI observation depends on GitHub returning complete
lists and correct PR associations. No live external operations performed in
these tests. The targeted suite does not establish a green full repository.

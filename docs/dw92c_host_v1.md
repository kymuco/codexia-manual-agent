# DW9.2C.3 — Persistent Work Host v1

## Scope

Trusted local operator. Registered, fresh **reviewed-draft v1** GitHub-live sessions only. Existing `WorkStore`, Pack, native cognition, `GhApi`, and parent effect journal remain the authority for the work. The service is a local serial dispatcher, not a second Work lifecycle, and does not create work or infer permission from an objective. The historical native-smoke, adaptive-development and reviewed-research packs are not activated by this service.

The host can remain running in a separate PowerShell console. This is a bounded foreground polling loop, not a Windows service, network server, or OS scheduler. It stops when the configured sweep limit is reached, when the process exits, or on interruption. The operator can restart it from the same registry. No grant is renewed, no new session is implicitly created. Work may expire while waiting. There is no promise of parallel execution, strict real-time fairness, or cancellation of an in-flight provider operation.

## Operator workflow

Use DW9.2C.2 `plan` and `submit` to create a new ungranted Work; inspect the exact prepared scope. Use an isolated public test repository with read-only GitHub-hosted CI credentials, no secrets, and reviewed context. Candidate code may execute in CI; a pinned workflow is not a sandbox.

```powershell
$registry = "$env:LOCALAPPDATA\Codexia\registry_v1"
python -B -m tools.dw92c_host_v1 status --registry $registry
# Replace these placeholders with the IDs returned by the actual Submit.
python -B -m tools.dw92c_host_v1 arm --registry $registry --work <work-id> --session-sha256 <session-sha256>
# Review printed scope and type START <exact session SHA-256>.
python -B -m tools.dw92c_host_v1 serve --registry $registry --sweeps 1200 --poll-seconds 5 --steps 8
```

`arm` performs existing anchor/base/branch checks and admits the existing session grant using `Host.admit_native`. It sends no model requests and creates no GitHub writes. The original session expiration and budget are unchanged; it is not another grant or a fresh two-hour window. Each new Work requires its own explicit confirmation. Registration alone is insufficient. `arm` only accepts fresh ungranted sessions. A completed or previously granted session cannot be armed. If a session is already armed, do not also run the legacy direct `start`/`resume`/registry `advance` commands for it. The existing registry `revoke` is supported between slices. Do not start the service on the assumption that it is read-only: it can advance any armed Work with a still-live grant.

`status` observes all registered Work, including unarmed completed historical ones, without constructing the live transport. `tick` performs one bounded slice of one armed Work. `sweep` visits all armed Work IDs in deterministic sorted order, one slice each. `serve` repeats sweeps; default 120, allowed 1..10000. Interval 1..300 s. A slice allows 1..16 host steps, default 8. One host step can contain a long provider operation or CI polling; the interval is not a deadline or wall-clock cap on work. The service does not attempt to cancel a provider operation. Do not terminate a sender and assume it did not send.

## Persistence and fail-closed recovery

Under the registry, `host-v1/<work-id>/arm.json` binds the exact session and the initial observed frontier after grant admission. Before grant admission the directory is reserved exclusively; if interrupted before final arm record creation, the directory is incomplete and the service refuses to advance. Review the underlying Work and revoke any existing grant through the existing operator path; do not manually delete evidence, re-arm, or re-create the Work. This v1 has no repair for incomplete arm. No external effect is allowed until the final arm record exists.

For each slice `NNNN.intent.json` is written exclusively and fsynced before `Host.drive`. It includes the previous receipt digest, exact observed frontier, bounded step count and exact arm binding. `NNNN.receipt.json` records the result reason and observed frontier after return. Every record's digest and sequence are checked. At most 256 slices per armed Work. These are operational observations; no capability outcome, evidence, budget, or completion is manufactured by the service. The registry lock and root lock serialize cooperating CLI owners during each slice. The separate loop lock prevents a second `serve` loop. Locks are advisory, not a security sandbox; trusted local operators must not bypass them. Registry mutations and revocation may wait until the current slice releases the registry lock. A normal slice receipt permits restart on the exact unchanged frontier. A changed frontier outside the service stops it; revoked, expired, terminal and Attention states never auto-advance. Unknown or unresolved effects never get retried by service policy.

If a process is interrupted after the slice intent and before its receipt, `status` or `tick` exposes `pending_slice_sha256`/`intent_sha256`. Do not blindly run `resume`. Confirm all previous sender/observer processes are stopped, then run:

```powershell
python -B -m tools.dw92c_host_v1 reconcile --registry $registry --work <work-id> --intent-sha256 <exact-interrupted-slice-sha256> --previous-owner-stopped
```

The service verifies the unchanged canonical prefix and uses the existing exact receipt recovery method only. No call to `drive` and no external read or send is permitted: the recovery host is constructed with deny-only transport, latest-anchor and GitHub subprocess adapters. A full stored cognition/capability receipt may be admitted; an unknown POST or missing receipt blocks. Even after a slice is reconciled, an orphan native reservation or otherwise incomplete ledger can still block subsequent advancement in the original Host. No retry permission is inferred. A graceful return with no progress or a non-continuation reason also stops further automatic advancement for that Work. An exception leaves the operational intent pending; subsequent sweeps report a recovery requirement. A failed inspection or partially written record is not permission to retry. The SHA-256 chain detects accidental changes, not a malicious local administrator who can rewrite all state. Multi-file writes are not one atomic transaction and directory durability across abrupt power loss is not proven; interrupted or corrupted state is fail closed when detected.

Completion and Attention remain canonical. On normal terminal yield the service ensures grant revocation. A completed Work never automatically starts a new task. Neither a green CI nor a model's text alone completes a Work. For the currently supported v1, failed CI yields Attention, not post-CI adaptive execution. Answer, live adaptive/research, fully automatic external reconciliation, OS daemon packaging, automatic creation of chats and external grant delegation remain later work.

## Acceptance

Use `tests/test_dw92c_host.py` plus the accepted admission, registry, execution and native-cognition tests. External model and GitHub subprocess are simulated; the real Pack, WorkStore, journals, GitHub adapter validation and native receipt admission are used. Tests cover separate arm/no sends, two works progressing through serial sweeps and clean reopen, unknown POST/no replay, Attention, revocation, expiry, out-of-band progression, partial arm, missing slice receipt, stored native receipt recovery even without live transport, tampering, idle bounded service and read-only status. No live grant or model/GitHub writes are authorized by installing or testing the package. Before actual live use review scope and explicitly arm only the intended Work.

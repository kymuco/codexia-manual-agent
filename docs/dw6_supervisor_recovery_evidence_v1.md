# DW6 Supervisor Controller recovery evidence

`tools.dw6_supervisor_recovery_v1.inspect` checks a single existing DW6
Controller journal and the current canonical chat branch. It is read-only.
The separate `recover` function asks for an explicit digest-bound human
attestation and performs no model send. The deterministic journal path is bound to the
registry directory, Controller conversation, and predecessor. The inspector
requires one dispatch identity and one verified final result, matching Worker
identity, request/response digests, current-branch order, and a valid Controller
command-plan contract. Inputs, chat text, and credentials are not returned.

`recover` rechecks evidence after attestation, then atomically rechecks the
DW5 Controller frontier and journal digest, creates a unique index over all
Controller turn result IDs, inserts an audit record and compare-and-swaps the
admitted row to `ready`. A concurrent ordinary callback can win first; if so,
recovery fails. If recovery wins, the callback's existing phase compare fails.
Duplicate historical Controller turn IDs make index creation fail closed. The
index also constrains legacy writes to this table after installation.

This is limited to a single DW5 registry and its Controller-turn table. It does
not fence other databases, provider accounts, Gen2 Work, legacy bootstrap
bindings, or arbitrary writers that can alter the SQLite schema. It cannot make
the remote read and SQLite commit atomic. The operator must use it only after
the sender has stopped and must investigate any concurrent chat modifications.
It does not replace the separate Gen2 Work reconciliation gates. `inspect`
continues to return `admission=DISABLED` because evidence alone is not approval.

The offline Windows tests terminate a separate recovery process before audit
insertion, after audit insertion, after the Controller update, and immediately
after commit. Reopening SQLite must show either the original admitted fence
with no audit or the ready result with exactly one audit. A separate process
also competes for the Controller row while the recovery write transaction is
held; the tests exercise both writer-first and recovery-first outcomes. These
are process-termination tests on disposable databases, not power-loss or
filesystem durability tests, and do not send model requests.

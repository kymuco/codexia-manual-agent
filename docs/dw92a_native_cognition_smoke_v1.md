# DW9.2A — native cognition bridge and smoke profile v1

Status: local fake-transport tests only; real CWA/Supervisor acceptance and
Windows regression pending. No model sends, GitHub operations or remote runs
performed for this batch. Not a migration of DW89/DW91 or a general Work host.

## Ownership and version

The previous fixture pack 1.0.0 remains supported; its original binding IDs,
definition digests, role bindings, selector and initial context were checked
identical for both fixture profiles. The new explicit `native-smoke-v1` response
contract selects pack/workflow/role version 1.1.0, keeping the same deterministic
fixture capabilities. A model echoes a supplied `response_binding` digest of
context material without the token. The full context bytes still bind the
native CognitionRequest; the Pack checks both reconstructed full context digest
and echoed token before progression and again during completion. A token is
correlation, not proof that a model understood the context or authority.

`NativeHost` uses one root Work, existing ComposedWorkHost and native
PersistentCognitionPort. It does not call DW89 Program or DW91 NativePort.
The parent DW89 Journal reserves at most eight model sends; its cognition
receipts mean **reservation only**, not verified external response. Each native
single-turn ledger holds the actual request-bound verified provider receipt.
Prior chat anchors are derived from canonical completed roles and exact native
receipts, not from whichever message happens to be latest. The live CLI checks
both initial ready anchors, pinned Supervisor bytes, and fresh operator approval.
Two local actions and two review attestations remain deterministic fixtures;
no repository/remote scientific task is performed. Prompts are not ACLs.

## Recovery and limits

Resume uses the same session and existing grant, never auto-renews, and requires
operator confirmation that prior sender/observer stopped. A pending handed-off
turn is recovered only from an existing native receipt; missing receipt stops
without replay. A crash after parent reservation but before native handoff may
also fail closed; automatic Supervisor-journal-only reconciliation is not
implemented here. One owner lock in the CLI; revoke is a separate operation
when the owner is stopped, not cancellation of an in-flight send. Grant is
revoked on canonical completion. A rejected response/attention/blocker is not
completion; no automatic repair or attention answer in this CLI. No remote
write authority, no GitHub, no new WorkStore per turn, no Gen2 Core changes.

## Verification

Eight distinct native integration tests passed across separate runs: two
multi-cycle profiles; recovery after native receipt; unknown receipt no replay;
wrong response token; changed chat anchor; budget and revocation; CLI exact
approval and terminal no-resend. The first combined test run timed out after the
two completed tests; remaining cases were run separately. Old fixture bindings
and initial material were checked identical (2/2 profiles). A repeat of the
19-case old suite timed out after six passing cases, so full regression is not
claimed. Windows acceptance must run the old 73 plus all eight new tests.

Live smoke: fresh Worker/Controller chats, eight allowed model calls under
explicit two-hour grant; local fixture only. Do not interpret live completion
as proof of arbitrary Research/Development or production recovery.

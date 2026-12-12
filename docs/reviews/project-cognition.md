# Project Cognition — focused differential review

Baseline: 624f3eea1cd66d3666ad1a7ab576180e495ad7df.
Review scope: semantic discovery v4, project_cognition.py and CLI diagnostics.
Manual source review; no independent reviewer, live provider invocation, or
complete security audit.

## Boundaries
Project journal ownership is local to one registry and repository. It binds
the observed repository ID and configured CWA settings (auth file path, not
verified provider account identity). A trusted local writer and a dedicated
conversation are assumed. Project ownership does not grant GitHub writes or
Work execution. Existing independent profile admission and START remain.

The new selection turn derives its previous receipt only from the settled
project frontier. Assessment uses its own selection receipt. The existing
transport verifies the exact current parent, dispatch edge, native attachment
metadata and canonical answer. A local lock does not establish remote
compare-and-swap or exclusive provider access.

## Findings and mitigation
- Two unrelated goals could previously allocate different research chats.
  v4 uses ordered immutable claim/settlement records; pending ownership
  prevents another invocation taking an unresolved conversation.
- A crash after saving result.json but before settlement could unnecessarily
  require the user to rerun the original goal. reserve() now reconciles an
  exact saved result or explicit stop before allocating the next slot.
  No remote retry. Regression: test_saved_project_result_is_reconciled_for_next_goal.
- Previous research proposals are not verified Work outcomes. Each new
  goal reads fresh repository evidence and the new prompt explicitly
  distinguishes prior proposals from accepted implementation.
- Previous schemas v1/v2/v3 are retained; no historical adoption by guessing.

## Residual limitations
Invalid model judgments or unresolved effects can leave a pending research
slot requiring inspection; automatic recovery beyond known receipts is
not claimed. A modified remote branch is fenced, not automatically rotated.
History validation is linear in the number of settled research invocations
and rechecks local records, so future checkpointing/rotation needs separate
measurement and design. This is not cross-registry locking, generalized
development, or Worker/Controller reuse. CWA native tools are not a
provider-enforced sandbox; no live tool or media claims are made.

Verification: exact-head focused CI must be observed before accepting this
increment; historical full regression and installed live acceptance remain
separate. No Household Supply Planner changes.

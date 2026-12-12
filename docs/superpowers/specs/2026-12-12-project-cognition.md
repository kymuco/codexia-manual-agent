# Project Cognition — project-scoped research ownership

Goal: reuse a research conversation across distinct delegated goals of the
same repository, without equating prior proposals with accepted Work results.

New semantic v4 uses a dedicated append-only research ownership journal
scoped to the local registry and repository. Pin repository identity and CWA
settings. Each invocation reserves an exclusive slot before any send;
the slot contains the last settled receipt/anchor and exact discovery identity.
A second goal cannot take over a pending slot. On successful discovery or
a verified explicit stop, settle the slot with the exact final receipt and
local result. A crash after result publication can finish that settlement
without sending. Repeat of a settled invocation returns its own saved result,
not the current project head. Keep the exact current-parent and media edge
checks. No automatic replacement after unknown effects or branch drift.

v1/v2/v3 jobs retain original behavior and identity. New v4 projects do not
adopt historical conversations by guessing. Research ownership is separate
from Work execution grants; no new permission UI. Fresh repository evidence
must be read for each new goal; old context is advisory, not current truth.
A research proposal is not evidence of implemented or merged work.

Scope: one local registry, one repository identity and configured auth path;
no proof of remote account identity, cross-registry mutual exclusion, project
chat rotation, or reuse of Controller/Worker. No provider-enforced native
tool sandbox. Invalid judgments/unresolved outcomes may require inspection.
Test cross-goal same-chat continuity, pending isolation, branch drift,
explicit stop then new goal, old routes and complete product regression.
No Household Supply Planner changes; CI external doubles only.

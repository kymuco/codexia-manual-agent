# Exact publication — focused differential review

Baseline 23b1da26ebfdaff591e255c065bb1eb63288dfdb, CI 48988348476:
117 passed, two opt-in skips followed by two real Docker fixture passes.
Manual source review only.

The new adapter does not call a developer or compile a new patch after the
candidate is saved. It validates the sealed workspace identity and candidate
hash, reconstructs immutable base bytes, checks new-path collisions, pins the
existing workflow, and uses existing tree/PR/CI readback. POST blob and tree
validation are derived from the exact approved candidate; other endpoints
retain prior validation. START is bound to a sealed plan. Per-write intent
and receipt are exclusive. Interrupted publication fences subsequent writes.
No merge or workflow mutation. Existing remote checks do not provide atomic
compare-and-swap against concurrent external actors. Actor checks assume the
trusted local gh context remains consistent between check and request.

The owner approval is necessary because PR/push can execute generated code
with repository CI privileges. The host cannot prove CI has no credentials
or external effects. Local test result is optional and explicitly displayed;
green CI cannot authorize a semantic completion. Changed test helpers may
weaken tests. No independent semantic reviewer in this route. The inherited
tree proof envelope remains; resource limits are distinct from cognitive scope.
Known publication observation is historical, not a live current-state claim.
No Work registration, autonomous CI repair, or reconciliation of partial writes
yet. Legacy route unchanged. External doubles verify exact bytes and no replay;
live GitHub/CWA integration remains unverified. No HSP edits or merge.

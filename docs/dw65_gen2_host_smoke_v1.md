# DW6.5.2 — isolated Gen2 Host smoke v1

This is **not yet** a Stage 4C experiment runner and it does not make Codexia an autonomous local agent. It is the first verified integration slice between the already-ended DW6.5 scoped epoch and the existing Gen2 standalone-process Work/Host implementation.

## Security boundaries

- Operates only when the exact sealed DW6.5 Stage 4C epoch state matches SHA-256 `7430c0a8...` (PR #66, CI success from previous run, `DRAFT_BUDGET_REACHED_AFTER_CI_PASS`).
- Never edits the source epoch, its grants, source code, or GitHub.
- One narrowly defined action: Gen2's built-in `python -V` standalone-process workflow. No arbitrary shell, scripts or user-controlled arguments.
- Uses a new journal at `<state-dir>/local_host/dw65_gen2_host_smoke_v1/` with an unchangeable planning digest.
- First run requires an operator to type the exact `RUN GEN2 SMOKE <digest>` challenge. A preexisting journal blocks rerunning; examine its receipts before any recovery.
- The process is launched only by the existing `DurableStandaloneProcessCapabilityPort` and existing `ProcessExecutor`; the wrapper does not call subprocess itself.
- A local pinned structural provider mirrors the frozen SV2 semantic bindings through `service.get(exact_ref)` to avoid needing a second Invariant installation for this **smoke**. Not an arbitrary extension mechanism.

## Next planned milestone

Adapt the same durable `CapabilityNeed` boundary to a verified multi-step Stage 4C plan with an exact approved commit and constrained output directories. Development and holdout executions require their own explicit authorization, and should never be silently launched by this smoke.

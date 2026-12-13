# Independent native vs managed HSP comparison

The exact same independent, deterministic, offline witness runs on the
immutable baseline, managed PR #22, and native PR #23. It isolates the
market planner but uses actual recipe assessment, inventory and ranking.
Five scenarios exercise availability, infeasibility, covered-only results,
a covered result plus a feasible sixth shortage, and all failures. It
also checks reversed input order, exact demands, hard budget, quote cap,
no changes to household history and no plan/checkout claim. No live
market or HSP writes. The remote test runner is network-disabled and
read-only. This is a task-specific paired behavioral comparison, not a
general agent benchmark or complete security/correctness audit.

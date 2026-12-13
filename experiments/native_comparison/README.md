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

## Provider-level follow-up

The native chat's live feedback report identified that six planner calls do
not bound all HTTP requests and that early stopping may miss a cheaper recipe.
The second witness uses real demand-scoped service, Globus provider factory,
HTML parser, compilation and planner against a fixed fake HTTP transport with
two exact listing bindings. It observes request multiplicity and the price
tradeoff on three immutable revisions. Summed per-GET timeout settings are
not measured elapsed time, a total timeout bound, or a real-world latency
estimate. No retailer is contacted. The fixture is deliberately synthetic;
it does not establish catalog-wide behavior or population preferences.

## Research follow-up: request-local reuse

Hypothesis: repeated exact product-page acquisitions account for much of the
search tradeoff. The new offline witness runs each of the same three pinned
implementations with direct transport and with an experimental per-invocation
response reuse wrapper. It requires exact recommendation payload equality,
unchanged planner-call count and history, and a bounded underlying GET count.
It checks fresh price data between independent calls and non-reuse of failed
HTTP responses. The wrapper is fixture code, not a production change. A raw
HTTP cache can incorrectly refresh the apparent observation timestamp or reuse
an invalid 200 response, and a fixed clock cannot test live freshness. A real
implementation must preserve observation provenance, expiry, error semantics,
concurrency, and scope. No live latency, network savings in production, or
user preference claim follows from this synthetic experiment.

## Actual PR24 independent witness

The same controlled-clock probe runs on the immutable main baseline and
PR24 head 4b207a12e22bb2c1a89c9a79b30eb5c82b75f87a. No transport cache is
injected: it measures the actual recommendation implementation. It compares
complete payloads, changed prices in a fresh invocation, failed-batch retry,
and the age of a reused observation when another listing acquisition advances
the clock across the reuse window. The latter is reported separately as a
counterexample if reproduced; a green workflow is not a freshness verdict.
No live retailer access. The fixture is intentionally narrow.

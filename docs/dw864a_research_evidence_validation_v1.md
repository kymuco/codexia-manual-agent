# DW8.6.4A — Research evidence validation v1

Additive host/product increment. No existing source, Gen2 semantic core, historical Pack,
source Work, or grant changes. This is not an execution authority or completion policy.

- `dw86_research_evidence_v1`: immutable report bytes with independent expected run identity,
  hash and a small domain validator protocol. A plugin's scope and version are explicit.
- `dw86_tdnr02a_evidence_v1`: TDNR-02A v1 domain validator. Checks exact report schema,
  scientific source, research frontier, approved config digest, run ID/attempt, candidate,
  Python/NumPy versions, declared exploratory/no-holdout protocol, 9 unique condition/seed
  rows per report, exact score layout, finite nonnegative numbers, MAE <= RMSE within
  1e-12, and agreement of the three repeated reference arrays across runs within 1e-10
  absolute. These are post-execution audit tolerances, not preregistered thresholds.
  Computes 144 comparison summaries (two candidates x three conditions x four window
  aggregations x two metrics x three references); includes paired delta, relative change
  of means (null for zero reference) and lower/higher/tied counts. Average RMSE means
  average window RMSE, not pooled RMSE. No significance tests; the three seed and
  windows do not establish independent population-wide inference.
- `dw86_tdnr02a_audit_v1`: explicit historical import bridge, only successful two-run
  no-repair Unified Pack 1.2.0 TDNR-02A shape. Requires a revoked source Grant and stopped
  owner; validates exact session, pinned scope, plan, role receipts and historical contexts,
  completed capability receipts using no-remote adapters, existing reservation identities,
  dispatch/observation/artifact/report linkage, approved config Git blob, and registered
  artifact refs. Rereads bounded local ZIPs, never extracts them or downloads anything.
  Checks canonical report bytes against member and outcome hashes. SQLite WorkStore
  read connections are query-only. Source event/snapshot/reservation identity rechecked.
  The ordinary owner lock is used; CLI creates only a new explicit export outside source.
  Historical Work state remains active; original authority remains revoked.

The exported digest binds the validation summary and source Work identity/revision,
pack/grant, publication, CI and both run/outcome/artifact/report identities. It is a
local integrity binding, not a signature or proof of current GitHub state. It contains
no credentials, full chat transcripts or raw archives. Future synthesis must revalidate
source and bind the exact export; do not treat report or model prose as instructions.
`scientific_validity_verified` and `completion_authorized` deliberately remain false.
Required CI checks were not formally verified in the original Work. No independent
model replay, proof of scientific validity, synthesis, report publication or WorkCompletion.
Missing/tampered data fail closed. No repaired config, partial run, or arbitrary domain
support in this historical bridge; future general Pack integration is separate.

Regression fixtures: exact config and report bytes extracted from the user's TDNR-02A
read-only audit. SHA-256 verified against recorded values. Integration tests use actual
local WorkStore, existing authority and receipt logic, simulated model/GitHub, and
rewritten fixture identities to match the simulated run. No external calls.

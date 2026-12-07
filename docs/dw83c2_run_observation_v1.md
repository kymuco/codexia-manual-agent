# DW8.3C.2 — Exact remote run observation v1

Adds `tools/dw83c_run_observation_v1.py`. No Gen2 Core or existing adapter changes.
The trusted Host constructs `RunObservationScope` from an admitted successful
DW8.3C.1 dispatch in the same Work and WorkflowRun. The observation Need carries
the source Need ID, Outcome ID and digest, repository, run ID and attempt.
The SQLite path and Need digest bind the host scope. No new write grant is issued.

`GitHubRunObservationPort` uses the existing CapabilityHostBridge. It reads the
canonical dispatch and its handoff, admits one local observation identity, and
checks the exact frontier before/after external reads. No latest-run search.
For a nonterminal run, exactly one GET is performed. For a completed run, read
the exact attempt jobs endpoint, require a complete list of at most 100 jobs,
and re-read the run's identity, status and conclusion. The job payload may omit
run_attempt (as in the documented GitHub API example); the exact attempt endpoint
is mandatory, and a contradictory supplied run_attempt is rejected. The API
version is pinned to 2026-03-10 and all transport operations are GET-only.

A successful CapabilityOutcome means an observation was obtained, including
failure, cancellation, timeout and other supported terminal conclusions. It does
not mean successful computation, verified artifacts or Work completion. A new
observation requires a new Need; historical snapshots are immutable. The port
has no polling loop. No runner-minute claim, job logs, artifact bytes, or domain
validation is provided. A missing/partial receipt after an error blocks the
existing Need; no automatic redispatch or fabricated result. Saved outcomes are
recovered through the canonical bridge with zero remote calls. The journal and
WorkStore are separate transactions; one owner and trusted local files assumed.
The read sequence is not an atomic GitHub snapshot. Unknown states, changed
attempts and lists over 100 jobs fail closed; no pagination in this increment.

API contract: https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run-attempt

Tests: actual SQLite WorkStore, CapabilityHostBridge and dispatch port, fake API.
Real GitHub compatibility is to be verified in DW8.3C.4.

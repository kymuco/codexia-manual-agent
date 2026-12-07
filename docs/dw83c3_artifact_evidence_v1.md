# DW8.3C.3 — Bounded artifact evidence v1

Adds `tools/dw83c_artifact_evidence_v1.py` without changes to Gen2 or earlier
adapters. One named artifact per Need, supplied by the trusted Host. Scope is
bound to the exact successful terminal DW8.3C.2 observation in the same Work and
WorkflowRun and its canonical DW8.3C.1 dispatch. No latest-run search. Only run
attempt 1 is supported. A new named artifact requires a new Need. The product
must separately enforce an aggregate artifact/download budget for the whole Work.

The host commits an exclusive admission record at the canonical handoff frontier,
reads the run, reads the complete artifact listing (at most 100 entries), selects
exactly one matching name, and checks expiration, positive ID, size, SHA-256 and
workflow_run identity (run ID, repository IDs, head branch and commit). It then
GETs the selected ZIP (no arbitrary URL or name-based extraction), validates bytes
against metadata and re-reads the run to check it still represents the same
successful attempt. There are four logical GET calls including download; gh may
follow the documented download redirect. No remote writes or reruns. Each read
has a deadline; stdout is binary and bounded. Only the narrow transport uses gh.

Limits per Need: compressed bytes <=16 MiB, uncompressed bytes <=128 MiB, <=256
members, portable ASCII relative paths (<=240 characters), no traversal, device
names, duplicates, case collisions, special file types, encrypted entries or
unsupported compression. Stored and deflated entries only. Verify CRC via ZIP
reads and compute each file SHA-256. The archive is saved without extraction or
execution, with exclusive create and fsync. ZIP parsing is not a security sandbox.

CapabilityOutcome records the verified archive metadata, member manifest and
content-bound ArtifactRef candidate. `artifact_bytes_verified=true` is not
scientific verification; `domain_evidence_verified=false` and
`completion_authorized=false`. No EvidenceRef claim about scientific meaning.
The explicit `record_artifact(request)` step rechecks the local receipt and bytes
and uses existing ArtifactAdmission to register the immutable reference in
WorkStore. Its deterministic UUID is bound to the handoff and remote artifact ID.
This separate step is idempotent. The local file URI refers to this host's storage.
Product composition must call this step before relying on a canonical ArtifactRef.

If interrupted after the receipt, `recover(request)` revalidates local bytes and
receipt and admits the same Outcome without GET. A subsequent `record_artifact`
adds the reference if missing. Repetition does not create additional events.
No automatic redownload after a missing receipt, download failure, or partial
local file; the original state stays blocked. Receipts/archives and WorkStore
have separate transactions; one owner and trusted local files assumed. GitHub
run/list/read is not an atomic snapshot, and artifact metadata does not carry
run_attempt; the before/after run checks enforce the currently supported first
attempt, not proof of arbitrary rerun provenance. No pagination or cleanup.
Real gh binary ZIP download and Windows deadline behavior require live/native
acceptance. No new experiment, remote execution or external model call in tests.

API contract: https://docs.github.com/en/rest/actions/artifacts?apiVersion=2026-03-10

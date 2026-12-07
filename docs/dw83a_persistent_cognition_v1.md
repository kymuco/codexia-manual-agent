# DW8.3A1 — single-turn persistent cognition admission (offline)

Status: implementation increment, fake transport only. This is not DW8.3A live acceptance or a general Goal Grant. Baseline DW8.1.1 archive SHA-256 `5e106512f13947cc0ec9245219743688d94ccd0a1e6e8f9ffc611947c89af2ac`. Native targeted baseline: 110 passed (operator report).

## Composition

`CognitionTransportBridge.dispatch_once` records its normal canonical `CognitionHandoff`. `PersistentCognitionPort` uses a host-owned `SingleTurnCognitionAuthority` to validate the exact admitted request and current handoff, reserve one send in SQLite, and recheck the frontier and expiry before invoking an explicitly injected `PersistentTurnTransport.send_once`. A `VerifiedTurn` must bind the exact conversation, parent, prompt digest, distinct user/assistant message IDs, final `stop`, and response digest. Only then is the exact `CognitionOutcome` serialized into the receipt; the existing bridge admits that outcome in WorkStore. No core files or historical pilot journals are modified.

The grant is for **one already materialized canonical request**, including exact Work/workflow/role identity and digests, role ID, conversation/parent, deterministic prompt hash, expiry, and model/effort. `admit` is an explicit trusted local operator boundary; an approved digest is an integrity binding, not a cryptographic identity or automatic authorization. `ledger_path` derives one location per request beside the canonical SQLite WorkStore, and exclusive creation prevents accidental re-admission there. The journal records host reservation and receipt, not an independent Work lifecycle. The transport is trusted host code, not model-controlled code; a `VerifiedTurn` value alone is not proof of a provider response. This increment does not implement a live adapter, goal budget, revocation, multiple conversations or model routing. The port is not registered into default CLI composition.

## Recovery

- Before handoff: explicit operator admission only; no automatic grant creation.
- After handoff but before reservation: normal Gen2 bridge will not redispatch. Do not use direct `complete` to resume a handoff.
- After reservation, with or without actual send: no second reservation; missing receipt remains unresolved. `read_outcome` returns `None`, never calls a transport.
- After verified receipt but before core outcome: reopen the exact ledger and call `read_outcome` with the exact request/handoff; use `CognitionTransportBridge.record_outcome` only on the matching pending RoleRun. Outcome ID/digest are preserved.
- No recovery from a deleted/rolled-back ledger, no live Supervisor reconciliation yet. Keep one owner of the canonical Work; SQLite reservation serializes contenders on one ledger, but the ledger and WorkStore are separate transactions, so this is not a proof of atomicity against concurrent external Work mutations or malicious local filesystem changes. A second frontier check narrows the gap. The real transport must independently enforce the reservation and exact provider identity before dispatch.

## Validation

18 new offline tests using genuine Gen2 WorkStore/RoleAdmission/CognitionTransportBridge and injected fake transport: success and re-open; ambiguity; receipt-before-core-outcome; six malformed readbacks; operator approval and exclusivity; expiry; other Work; moved frontier; missing ledger; corrupted receipt; alternate ledger path; competing reservations; expiry after reservation. 153 tests passed in the extracted Linux source snapshot (110 baseline + 25 existing G2.13/G2.15 + 18 new). No external effects. Tests are not a full-suite result or Windows result. Test fixture reuses `_requested` from the existing G2.13 test module.

Next: DW8.3A2 adapt the existing DW6 prepared Supervisor transport to check the exact canonical Gen2 handoff and host reservation before spawning. Reuse request identity/ACK and independent lineage verification, then provide observation-only recovery from the exact Supervisor journal. Test with fake Supervisor before a separate operator-authorized real single-turn smoke on a new isolated conversation, never the closed TDNR-01 pilot.

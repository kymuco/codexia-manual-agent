# DW9.2C.1 — local Work registry and operator surface v1

Status: additive host-side increment; Linux targeted tests, Windows acceptance pending. Not an always-on daemon, a second Work owner, an API for untrusted callers, or a live activation of DW9.2B.5. Historical WorkStore and authority ledgers are not migrated.

## Contract

One registry directory contains an immutable local scope (`registry.json`, absolute pilots root), immutable exact session registrations (`<work_id>.json`), and an advisory owner lock. Registration checks the exact session digest, reconstructs the existing provider/config with the real canonical WorkStore, checks there is exactly one Work in the session store, and verifies the original store path binding. Only the existing DW9.2A native-smoke and DW9.2B.4a reviewed-draft session schemas are recognized. Registering is never a grant. Duplicate exact registrations are idempotent, different identity/root/scope or shared chat IDs across registered Works are rejected. Chat IDs are reserved permanently for registered sessions in this version. No removal/transfer or relocation is implemented. No directory scan outside the explicitly selected registry and session roots, no symlinks/reparse paths, no credential contents.

The operator can inspect status or a chronology of event IDs, timestamps, kinds and digests. All Work and authority database reads use SQLite mode=ro and query_only. Source files are not initialized, restored, rewritten or backed up by the registry. The original core verifies canonical event chronology and the existing Journal verifier checks the parent hash chain. The registry is not an independent verification of all native/remote receipts or a cryptographic trust boundary against a privileged local attacker. It reports canonical Work state and separate observed phase: approval required, active observed, recovery required, attention, authority inactive, completed or terminal. Recovery required means a handoff or intent has not been fully admitted; it may have an existing receipt. No retry permission follows from it. CI status and minimal publication proof fields are projected separately. No prompt, answer, raw evidence, config, chat anchor or credential path in read outputs. Objective is represented by a digest. Local read snapshots are not atomic across independent databases; a changed canonical head fails closed, and no readiness or grant claim is made from observation alone. Direct CLI effects outside registry are not serialized by the registry lock. Existing per-session owner lock still applies. Trusted single operator; previous process/sender/observer must actually have stopped before resume.

## CLI

Set PYTHONPATH to repo;repo/src (and CWA/src only for an existing live effect path). Commands:

- `python -B -m tools.dw92c_registry_v1 init --registry <new-registry-dir> --pilots <existing-pilots-dir>`
- `... register --registry <registry-dir> --root <existing-session-dir> --session-sha256 <exact digest>`
- `... list --registry <registry-dir>`
- `... status --registry <registry-dir> --work <uuid>`
- `... timeline --registry <registry-dir> --work <uuid>`
- `... start --registry <registry-dir> --work <uuid> --session-sha256 <exact digest>`
- `... advance --registry <registry-dir> --work <uuid> --session-sha256 <exact digest> --previous-owner-stopped`
- `... revoke --registry <registry-dir> --work <uuid> --session-sha256 <exact digest>`

The last three commands are explicit, synchronous routes to the original CLI main functions with their existing per-session owner lock, manual START/REVOKE challenges and bounded progression. There is no implicit creation, grant, renewal, replay, auto-merge, global authority or daemon. Registry-level lock limits effect routing to one registered Work at a time. A completed/revoked Work is returned locally without reopening its provider for advance or revoke. A fixture-mode session is never activated by the registry. Original interactive live CLI output is unchanged and may include session data; only registry read outputs are minimized. No new external transport is introduced. Attention answer/admission, unified prepare/submit, live adaptive/research Host admission, external partial-effect reconciliation, scheduling, bounded concurrent workers and federation are not implemented here.

## Product runtime route consolidation

For registered reviewed-draft sessions in `cwa-unified-live` mode, use the common Persistent Host (`arm`, `tick`, `serve`, `reconcile`) instead of registry `start`/`advance`. A reserved `host-v1/<work-id>` directory blocks legacy registry start/advance for any session, even if arm did not finish. The registry checks under its existing owner lock; no new grant, session, or journal format is introduced. Legacy unreserved supervisor sessions retain their original registry route. Operator revocation and read-only terminal observation remain available. The same mode guard rejects direct reviewed-draft CLI `start`/`resume` and its programmatic `run()` for CWA Unified live sessions before approval, transport access or execution. Status and revocation remain available. Historical supervisor-mode direct per-session CLI calls remain supported; do not mix them with Persistent Host for the same Work. This is an operator-surface guard, not an OS sandbox or a restriction on trusted low-level host primitives.

## Acceptance

`tests/test_dw92c_registry.py` covers multiple independent sessions, persistence and read-only projection, exact enrollment/idempotency, root/anchor conflict, tamper detection, fixture activation denial, mocked live CLI routing, canonical completed and attention projections, unknown POST, expiration, native session schema, process lock contention and SQL write denial. Real Gen2 and fixture API/model are used for canonical development paths. All 14 new tests passed on Linux. Historical live Work remains untouched. Full regression not repeated after this additive increment. No real external effects during implementation/testing.

# DW6 supervised integration — Phase A (offline candidate)

Based on the supplied local snapshot `codexia_integration_757cfd5d.zip`, not a reset to a published commit. No runtime registry, Gen2 Work, IRR, approvals, auth files, existing journals, or historical recovery fences are migrated or altered by this patch.

## Transport boundary

The parent owns the original append-only journal. The child requires the explicit CWA `on_dispatch_identity` callback, validates conversation and parent, sends only the identifier fields to the parent and waits for a matching private pipe ACK. The parent records the dispatch identity, flushes and fsyncs the same journal, and only then writes the ACK. The child verifies the exact prepared prompt in the subsequent `on_event` callback. Missing/mismatched ACK, EOF or failure to persist the ID stops the callback. This is not a provider receipt or a proof of server non-acceptance. Existing DW5/DW6 `send_admitted` remains authoritative. No automatic POST retries. Earlier bootstrap/prepare operations can occur before this boundary. The protocol is not a power-loss proof and relies on the inspected CWA callback semantics and a trusted local parent process.

## Observation

New watches append a unique `watch_session_id` and a read-only summary. Recovery selects one summary per ordered session; the most recent session must have a summary. Unscoped legacy multiple summaries, conflicts and blocked outcomes are not upgraded. Old journals with one original summary remain supported. Existing manual recovery checks, digest-bound confirmation and SQLite compare-and-swap admission remain unchanged. The readback window can expand 10 -> 40 -> 80 only when the predecessor is not visible. This does not widen accepted identities or permit bypassing canonical readback.

Controller watch now reads the current ambiguous Controller turn and checks the deterministic journal path and its fence before and after observation. `controller_known` can be observed, but the old manual Controller recovery still only handles `send_admitted`. Do not append observations to an already admitted/audited journal. Existing audit digests are immutable. The copied pure evidence helper is identical in the two roots to preserve standalone Supervisor operation.

## Scope and limitations

This patch covers Worker/Controller supervised dispatch and manual observation compatibility, not the separate DW5 `--post` Work handoff. It does not enable automatic recovery, claim gate, or a live pilot. The installed CWA files are unchanged; the installer checks the archived CWA source digests but does not attest runtime import identity or account identity. Historic sends lacking this ACK cannot gain it retrospectively. On Windows, full repository regressions and actual local dependencies must be checked before a fresh, separately authorized pilot. Never retry the old ambiguous mini-project attempts.

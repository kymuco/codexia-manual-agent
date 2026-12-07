# DW6 Worker Supervisor recovery

`tools.dw6_worker_recovery_v1.inspect` checks a single ambiguous supervised
Worker continuation without writing to the registry. It requires a current
Controller matching the grant, an unchanged task and predecessor, a journal
bound to the Worker conversation and predecessor, exactly one dispatch identity
and verified summary, and a canonical current branch containing the exact
reconstructed prompt and completed response. `worker_known` additionally
requires the response ID already recorded in the grant to match.

`recover` repeats the inspection after explicit digest-bound human attestation.
It then rechecks the binding, grant, Controller and journal under a SQLite
write transaction, creates a unique Worker-result index, writes one audit row,
and atomically transitions the exact grant to `verified`. It does not send a
message or authorize commands. A concurrent ordinary writer either wins first
or loses the phase comparison; duplicate result IDs in this Worker table fail
closed. Inspect alone never grants admission.

This is an opt-in module, not an automatic DW6 path. It covers one DW5 registry
and the Worker continuation table, not other databases, Gen2 Work, external
writers or writers able to alter SQLite schema. The operator must first ensure
that the sender has stopped and investigate concurrent chat activity. Remote
reads and SQLite commits cannot be made atomic. These checks are not a durable
cross-provider result claim or a replacement for the Gen2 recovery gates.

Offline tests cover both ambiguous phases, changed identities and hashes,
concurrent recovery attempts and process exits before/after audit, update and
commit. They use synthetic chats and disposable databases; no model request
is made. The `known_id` mismatch case is deliberately skipped for the
`send_admitted` phase, which has no result ID to compare.

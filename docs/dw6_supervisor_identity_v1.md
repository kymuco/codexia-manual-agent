# DW6 Supervisor request identity

For newly prepared supervised Worker and Controller turns, the adapter requires
a Supervisor with request-identity support before any durable send admission.
The new journal marks identity as required. The sender records the exact user
message ID only after checking the conversation, predecessor, and prompt digest.
The observer verifies that ID against the canonical current branch, and the DW6
adapter independently requires the journal ID to match the verified user ID
before it accepts the result. This is evidence of the observed turn, not a grant
to execute code or retry a model write.

The read-only DW6 bridge also binds the journal to the configured conversation
and predecessor. It reports `WATCH_VERIFIED` only when the journal has the new
required identity and the final Supervisor proof contains the same user and
assistant IDs. Older journals without that identity remain unresolved in the
bridge; they are not silently upgraded and do not become retry permission.
The existing SQLite admission and human approval boundaries are unchanged.

For Worker `watch`, the bridge binds the journal to the latest durable Worker
continuation, not the project's bootstrap Worker ID. The grant must already be
in `send_admitted`, `worker_known`, or `verified`; its task digest, reconstructed
prompt digest, predecessor, conversation and external-fence journal event must
match. For `worker_known` and `verified`, the final assistant ID must also match
the durable result. The grant and journal identity are rechecked after the
watch. A missing grant or an older journal fails closed. `probe` and Controller
watch retain their existing binding rules. `watch` appends observations to its
journal, so use a copy when the original evidence must remain unchanged.
`WATCH_VERIFIED` is read-only evidence, not a state transition or permission
to retry a model send; the provider read and local state cannot be atomic.

The standalone Supervisor bundle must be explicitly selected by the caller;
updating this source does not install or switch a running service, change an
existing registry, or migrate historical journals.

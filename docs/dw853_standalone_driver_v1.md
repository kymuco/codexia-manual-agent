# DW8.5.3 — Standalone Driver v1

Local foreground CLI for the exact Unified Research & Development Pack v1.0.0. The canonical WorkStore, GoalAuthority, UnifiedDriver and ReconcilingDriver remain the semantic and effect boundaries. No new scheduler, executor, grant renewal or completion criterion. `quiescent` is NOT WorkCompletion. No remote effects during installation/tests.

## Commands (local operator, from codexia-daily)

Set `PYTHONPATH` to repository, repository/src and CWA/src. Use `python -B -m tools.dw85_standalone_driver_v1` followed by:

* `prepare --root <new-absolute-directory> --config <reviewed-json-file>`: create a fresh Work and pinned Pack, write immutable session.json containing the exact grant and configuration. No grant admission, ChatGPT requests or GitHub calls.
* `start --root <same-directory>`: verify the saved session and local transport paths, print the full session and require the exact typed `START <session digest prefix>`. Save the approval before admitting the existing UnifiedGrant; run the foreground loop. If approval or ledger already exists, never start again.
* `status --root <same-directory>`: read canonical status and authority ledger locally, no remote calls. Concurrent frontier movement may cause a read to fail closed. Does not advance Work.
* `resume --root <same-directory> --previous-owner-stopped`: reopen the same Work and existing authority. The flag is an explicit operator attestation that the original Sender/Observer and any other owner have stopped; a released process lock alone is insufficient. No additional Grant. Never use this flag while the original processes are alive.
* `revoke --root <same-directory>`: type exact `REVOKE <session digest prefix>`, mark the existing ledger revoked. No new grant; no remote cancellation or rollback. A handoff or sender already admitted before revocation can still complete or send; revocation is checked by existing authority at later admissions and port boundaries. It is not an instantaneous kill switch. Can be used from another local terminal, but concurrent reads may fail closed.

The configuration is trusted operator input, not model output. Shape (replace placeholders with verified values; not a ready-to-run configuration):

```json
{
  "schema": "codexia.dw853.config.v1",
  "objective": "<bounded objective; cognition only, no external tools by the model>",
  "development": {"repository":"<owner/repo>","base_branch":"main","base_sha":"<40 hex>","paths":["<exact new path under allowed subdirectory>"],"max_observations":30},
  "research": {"candidates":[{"repository":"<same repo>","actor":"<login>","workflow_id":123,"workflow_path":".github/workflows/<pinned workflow>.yml","workflow_sha256":"<64 hex>","ref":"main","head_sha":"<same base sha>","inputs_json":"{\"mode\":\"a\",\"source_sha\":\"$verified_ci_head\"}"},{"repository":"<same repo>","actor":"<login>","workflow_id":123,"workflow_path":".github/workflows/<pinned workflow>.yml","workflow_sha256":"<64 hex>","ref":"main","head_sha":"<same base sha>","inputs_json":"{\"mode\":\"b\",\"source_sha\":\"$verified_ci_head\"}"}],"artifact_name":"result","max_observations":10,"max_archive_bytes":65536,"max_uncompressed_bytes":131072,"max_members":16},
  "authority": {"worker_conversation":"<UUID>","worker_parent":"<UUID>","controller_conversation":"<different UUID>","controller_parent":"<UUID>","max_observations":30,"expires_unix":1234567890,"reasoning_effort":"high"},
  "runtime": {"poll_seconds":30,"max_steps":512,"max_seconds":7200},
  "transport": {"auth_file":"<absolute CWA auth_data.json path>","supervisor_file":"<absolute trusted Supervisor path>","supervisor_sha256":"<64 hex>"}
}
```

Candidate inputs_json is canonical JSON, no whitespace. The pinned default-branch workflow must safely fetch and actually run the exact CI-verified source_sha, using read-only/minimal token permissions and no secrets. Paths and Controller review are not a code sandbox. Use a dedicated isolated repository and two dedicated cognition-only conversations during live acceptance. Do not use protected/shared dialogs, repos with privileged CI or production secrets. CLI uses local gh credentials (GH_HOST=github.com), existing Supervisor and CWA. Pin and verify their versions/actor before live acceptance. Model connectors/tools outside Host are not controlled by this CLI. No credentials are copied into session records; the config stores paths only. Keep local session directory private.

## Runtime semantics

- One OS-advisory owner lock for one session directory. Not a global lock across duplicate roots or unrelated tools; trusted operator must ensure a single owner of Work and both conversations. Persistent lock file is not an authorization or indication of a stale sender; OS releases the advisory lock when process exits.
- Exact approved session digest is also saved create-only, so ordinary session edits after admission fail closed. Hashes are bindings, not protection against a malicious local administrator. Crash between approval and grant admission is blocked, not automatically repaired.
- Poll interval 15–300 seconds is measured from canonical pending observation admission; after restart, use the existing event timestamp. Recovery gets a separate one-step slice. No busy loop on no progress, terminal/quiescent, attention, invalid/missing receipts or exhausted budgets.
- Invocation bounds: 8–512 progression steps, 60–14400 seconds; measured between synchronous slices of up to 8 steps. Not a hard time limit for a blocking Supervisor/gh request. Expiry and cumulative external-effect budgets remain the existing GoalAuthority's; resuming cannot renew them. Time waiting uses monotonic deadline and wall-clock observation timestamp. Local authority checks happen periodically while waiting, not remote polling.
- Receipt-only recovery can run without opening CWA or initializing live API clients. External reconciliation uses existing bounded read-only routes. No generic retry. Missing or ambiguous receipts still stop, including local plan/preview/report handoffs not supported by existing recovery.
- Host-local RuntimeStore uses the existing SqliteWorkStore schema and methods with explicitly closed connection context managers. No Gen2 source change. This addresses the observed connection lifetime problem for this runtime, not other callers.

## Acceptance status

15 new tests pass in Linux (existing Gen2 and actual adapters with fake external transports). Includes exact CLI prepare/start/resume, session admission, rebind denial, OS lock contention, SQLite closure, CI pacing and revocation during wait, receipt recovery, bounded slices and actual Supervisor adapter with fake Supervisor. Real Windows process termination, real transport end-to-end and compatible remote workflow are DW8.5.4. The unified research policy still stops without scientific WorkCompletion.

# DW9.2C.4 — Operator Workspace v1

Local read-only observation of registered works. Uses the existing verified Registry and Host projection functions, never `runtime`, `arm`, `tick`, `drive`, `reconcile`, or a provider adapter. WorkStore and the authority journal remain the source of truth. No parallel semantic lifecycle or new authority. Python standard library only; HTML/CSS/JS served locally. No CDN, telemetry or background model calls.

## Start

```powershell
$registry = "$env:LOCALAPPDATA\Codexia\registry_v1"
python -B -m tools.dw92c_workspace_v1 --registry $registry --port 18763
```

Open the exact printed `http://127.0.0.1:18763/#...` URL in the browser. Keep the fragment private; it is a random per-process read-access token, not an execution grant. Stop with Ctrl+C. Restart generates a new token, and the old URL will no longer work. No registry initialization or mutation is performed. A port collision fails instead of selecting another port silently. The Workspace can run in another console while the existing `serve` Host is running. **Launching this Workspace does not launch that Host.** No process-liveness inference is made.

The four overview counts are observations, not independent lifecycle counters: an active work may also need operator attention if its Host frontier does not match. The details show the canonical objective, state, revision, grant/admission/expiry, usage vs budget, publication, CI, completion/attention, identifiers, and up to 200 most recent chronological event summaries. `armed` means the persisted arm record exists and validates, not that a worker is running. `null` means Host inspection failed, not unarmed. Unresolved handoffs may reflect a normal in-flight operation; never treat them as retry authority. Data refreshes every ten seconds after the preceding refresh finishes. List/detail observations are not a cross-store atomic snapshot. Concurrently changing state can produce a temporary inspection error. No stale snapshot may be used to authorize execution. The v1 registry cap is 100 works; above it, inspection fails closed. Raw prompts, event payloads, transport settings, chat IDs and file paths are not exposed as separate fields. Objectives and attention text may themselves contain sensitive operator/model-supplied information; do not share them indiscriminately.

## Local security boundary

Only IPv4 loopback; Host must exactly match the local address/port. Cross-origin requests are rejected when an Origin or cross-site fetch header is supplied. API GETs require the exact token in a header. The URL fragment is not sent in the HTTP request; the frontend reads it locally. The token can remain in browser history, terminal scrollback and clipboard. Do not forward the port, use a remote reverse proxy or share the URL. The UI is not a sandbox against a local administrator, compromised browser/extensions, or a malicious process under the same user. HTTP without TLS is intentionally restricted to loopback. Static assets are served from a fixed in-memory allowlist, not arbitrary paths. No CORS, caching, external scripts, raw HTML insertion or mutation endpoints. The token is not an execution credential. Links to GitHub are user-initiated, derived from validated repository identifiers and numeric PR/run IDs. No live remote requests are made by the server.

The browser is intentionally read-only in v1. Use the already accepted `dw92c_admission_v1` and `dw92c_host_v1` operator commands for Plan, Submit, Arm, Serve, Reconcile. Use `dw92c_registry_v1 revoke` with its exact confirmation to revoke. No grant can be issued, extended or revoked through this HTTP interface; no task can be submitted through it. Do not blindly issue commands based on the display; re-read the exact current scope in the CLI. Future action UI needs a separate command authorization and concurrency design.

## Acceptance

`python -B -m pytest -q -p no:cacheprovider tests/test_dw92c_workspace.py` exercises a real localhost HTTP server, token/Host/Origin gates, mutation rejection, fixed routes, canonical completion and Attention, armed/interrupted Host, isolated corrupt session, concurrent frontier mismatch, and bytewise unchanged fixture sources and registry. External effects in fixture construction are simulated. No model/GitHub access required. Optional frontend contract test: `node tests/test_dw92c_workspace_ui_v1.js` (mock DOM/fetch; not a browser test). The actual desktop/mobile layout still needs browser verification on the user's Windows installation. Only run the read-only workspace after installation and open the private printed URL. Do not paste the token in chat.

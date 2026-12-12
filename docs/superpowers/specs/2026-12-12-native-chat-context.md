# Native Chat Context — first integration

Goal: use the native ChatGPT workspace through CWA instead of treating it only
as a text function. Preserve the existing Gen2 authority and evidence model.

CWA pinned 0.4.2 / a99e6df documents media (file and image), ongoing chats,
experimental Deep Research and generated artifact readback. Its documented
stalled-stream reconciliation excludes media, new chats and Deep Research.
Upload operations can occur before dispatch identity. Native tools vary with
account/model/session; do not infer our own connector access or tool results
from a chat response. No auto-replay of ambiguous uploads or sends.

First slice: exact byte attachments for preparation. Extract manifest and
prepared/canonical metadata projection into native_context_media.py.
Use bytes+explicit filename, never arbitrary paths or URLs supplied by a model.
Validate names, MIME, size, SHA-256 and file-service image pointer. Bind
prepared metadata (remote IDs) to the intent, compare against canonical user
message; this is metadata/edge evidence, NOT remote byte hash attestation.
Durable claim before CWA uploads, no retries after an ambiguous send, saved
known identity canonical readback only. Old text contracts remain unchanged.
PNG/JPEG input contract is internal; only JSON evidence is used by discovery
in this increment. No live image flow claimed.

New semantic discovery jobs attach the exact material as project-context.json,
with a short binding-bearing prompt and native tool invitation. Use available
read-only analysis/search of public project or attached evidence when useful;
do not use connected private apps or perform external writes. Native tool
claims are untrusted; source excerpt/CI/profile admission remains decisive.
Old v1 material/prompt and job identity remain readable. No new user flags.
No attempt to reproduce ChatGPT sandbox/search inside Codexia.

Acceptance: native file route through existing semantic + Work tests; exact
byte manifest and image projection; mismatched attachment identity rejected
on canonical recovery; no arbitrary local paths/URLs; existing text route and
unknown-outcome regressions. CI mocks external service; live acceptance
remains outstanding. Subsequent work: persistent research chats and iterative
tool-assisted project exploration, verified generated-artifact readback and
multifile development. No Household Supply Planner writes.

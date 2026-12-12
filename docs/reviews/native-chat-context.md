# Native Chat Context — focused differential review

Baseline d33cc637ec4903d1eceb3aa9bc5846bc6f9502bc. CWA source pinned at
a99e6df6317651649e6b3cad601c6ea4ec8604f6. Manual static review of the changed
first-turn path, semantic preparation and attached evidence; not an independent
subagent review or a complete security audit.

CWA's upload operations precede its dispatch identity callback. The existing
durable claim is therefore made before client.send, not merely at the callback.
An unknown result is fenced even when dispatch.json is absent. The media
manifest is reconstructed from immutable bytes and checked against the sealed
intent; prepared metadata is stored before stream release; canonical user
attachment IDs, names, MIME types, sizes and image references must agree.
Receipt binds the prepared record. Known returned identity can be observed
without reupload. Text-only READY and v1 semantic job bytes are retained.

Review limits: local digests are not remote byte attestation. Metadata cannot
prove what a model actually read. Filename checks are not DLP. The native tool
invitation is a model instruction, not a provider-enforced sandbox. Do not
assume the configured ChatGPT account exposes the same tools as this chat,
nor that Gen2 guards provider-native connector effects. Use a configuration
where native read-only investigation is available and unrelated external
actions are not authorized. Deep Research and artifact handoff need separate
effect/observation contracts; do not treat final text as proof those effects
completed. No live media call, actual tool invocation, or remote project
change is claimed.

Added tests for pre-dispatch upload ambiguity, mixed file/image prepared
and canonical metadata, known-ID recovery, changed local bytes, and legacy
semantic job compatibility. Verify exact-head CI before acceptance. Full
historical Windows regression is still separate.

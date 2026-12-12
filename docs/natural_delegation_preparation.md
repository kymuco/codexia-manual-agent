# Automatic conversation preparation (UX-01)

Use the installed native runtime and the existing admission request format,
but omit its entire `chats` field. Do not change the other scope fields.
From a configured installation, run:

    codexia runtime prepare --registry <registry> --request <request.json> --plan <plan.json>

The command checks the pinned repository and verification basis, creates two
persistent READY conversations using the supported CWA transport, independently
reads their canonical final turns, then writes a normal ungranted admission plan.
It reports progress on stderr and machine-readable results on stdout. It does
not ask for URLs or READY messages. The existing submit and arm commands can
consume the resulting plan. The existing plan command remains read-only.

If interrupted before a plan exists, use the identical request, registry and
destination path. The runtime reuses verified receipts, can read back a saved
returned identity, and does not automatically resend an ambiguous creation.
If an unknown outcome has no saved returned identity, the preparation remains
blocked and must be inspected; do not interpret absence of a receipt as proof
that no chat was created. Expired plans, cross-Work project chat ownership,
and a single high-level delegate command are subsequent work.

No real project or remote code is modified by this command. The two READY
turns are actual model requests, not part of a Work grant. Current CI uses
deterministic external fixtures; new-chat creation still requires live CWA
acceptance. The user-facing design follows progressive disclosure and
state-specific recovery feedback; the Python UI/UX search engine was not
available in the execution environment, so the documented UX rules were used.

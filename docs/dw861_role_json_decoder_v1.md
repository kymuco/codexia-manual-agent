# DW8.6.1 — Native versioned role JSON decoding

## Incident and decision

Live DW854 Worker produced a verified, valid development proposal wrapped in a
single `<escape>...</escape>` envelope. The role result was admitted but the
strict parser stopped at revision 6. An explicit session-local compatibility
launcher permitted recovery without replay. The live Work then reached revision
70, passed restart idempotency and was revoked. Do not resume or migrate it.

This increment adds an explicit format policy for **new** Unified Work only.
The Gen2 core, canonical role outcomes, receipts, authority ledgers, effect
budgets, ports and recovery algorithms are unchanged. Six host/policy modules
are updated to select the decoder explicitly rather than patch global functions.

- `codexia.dw853.config.v1`: unchanged fields and strict JSON; retains Unified
  Pack/workflow 1.0.0, role version 5.0.0 and existing binding digests.
- `codexia.dw861.config.v2`: same fields plus `role_format` with exactly
  `single-escape-json-v1`. Unified Pack/workflow 1.1.0, roles 5.1.0; policy and
  instructions digests change. Existing session envelope schema remains v1;
  config, Work, Pack, Grant and approval remain digest-bound.

## Decode contract

Accept raw JSON or one exact escape envelope around a JSON object; cap the
original UTF-8 bytes at 8192 before stripping. No recursive wrappers, HTML or
entity decoding, markdown, arbitrary extraction or replacement inside JSON
strings. All existing role-specific schema checks and strict JSON duplicate
key/constant rejection remain mandatory. `role_text` returns a parser input,
not an admitted result. An invalid answer blocks progression; it does not
trigger an automatic resend. Repair retains its existing schema and parser.

Development proposal, review, repair proposal, research choices, research
context extraction and authority revalidation all select the same policy.
Controller hash comparison is always against the original Worker output.
GitHub plan/repair gates receive original response bytes and IDs, and compare
raw digests; normalization is never passed off as the original answer. Contexts
and WorkStore retain raw output. Historical v1.0.0 uses identity decoding.

## Operational notes

Installation requires the exact pre-DW861 source baseline and an inactive
local driver. The installer saves a source-only backup ZIP before changing six
existing tools and adding three files. It checks every source and payload
before writing, but multiple filesystem writes are not a transaction; if
interrupted, inspect rather than retry blindly. The historical smoke launcher
pins old source hashes and will reject the new tree; this is intentional and
does not reopen the revoked smoke Work. Its ordinary status remains readable.
Do not bypass its baseline or reuse its approval.

No network or real model send in the regression. Development and workflow
refs remain coupled, scientific completion is not introduced, and the next
increment must separate trusted workflow identity from research source.

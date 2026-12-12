# Autonomous Development Workspace — candidate preparation

Problem: the current implementation handoff fixes editable files before
the developer acts. Research and editing must be interleavable. Do not
replace Gen2 or remove effect evidence.

First slice: an isolated virtual repository overlay, reconstructed from
the existing durable CWA tool-turn records. No checkout, shell execution
or external writes. This provides reversible candidate edits without
human approval per file. A separate experimental runtime workspace command
uses the same project research ownership, native attachments, continuation,
and resource-slice recovery as open research. Existing delegate command
remains stable until candidate verification/publication is integrated.

Tools: list/read on overlay, exact digest-bound replace, create, restore,
changes (paged), check (static Python syntax only), finish, stop. The model
can read and change any eligible path in any order, including new tests.
No predeclared edit list. Existing verification infrastructure is not
overwritten, hidden paths/credentials/traversal and path collisions denied.
Never execute model-authored code on the host. An empty or syntactically
invalid candidate cannot be finished. A candidate is exact base commit +
before/after blob/content digests and text, not a successful Work. Return
a sealed candidate manifest, unverified tests, no publication authority.
Resource bound is total serialized candidate bytes, not number of files.

Next: isolated executable workspace with independently controlled runner
(no host credentials, restricted network, process/resource bounds),
behavioral validation, exact candidate publication and independent CI,
then make it the ordinary delegate path. No unverified test success or
claim of arbitrary local sandbox. Old v1-v7 sealed contracts unchanged.
HSP PR21 untouched. External fixture verifies the local dialogue only.

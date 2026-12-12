# Exact Autonomous Publication

One opt-in command now connects the existing autonomous workspace, optional
model-selected tests/differential verification, and exact draft publication:

    codexia runtime delegate --registry REG --repository owner/repo --auth-file AUTH --runner-image sha256:IMAGE_ID "goal"

The model develops freely in the same project conversation. The host saves
the exact candidate. At publication it shows changed paths, candidate identity,
local test observations (including absent evidence) and remaining work.
One START approves the exact draft operation and possible remote CI execution.
No additional developer chat or patch regeneration. No merge or main writes.

The adapter reuses existing Git readback and CI contracts, extending only
the allowed POST blob/tree bodies to the exact approved candidate. It pins
repository identity, main, workflow blob, actor, exact before/after bytes,
expected tree and isolated branch. New files are supported; existing tests
may be changed, but workflow/hidden/config paths remain excluded. Every
unrelated tree leaf must match. Existing 1000-leaf/200KB readback resource
envelope remains; candidate envelope 160KB. No delete/rename support.

Plan, approval and per-write intents/receipts are stored under the workspace
activity. A started publication without a saved publication receipt is
fenced, even if some writes are known; manual reconciliation is needed.
A saved draft can resume read-only CI observation. A completed observation
is historical evidence, not a fresh assertion of current PR status.
No automatic fix of CI failures after publication in this increment.
Output distinguishes draft_ci_pending/passed/failed from full goal completion.
There is no Gen2 Work registration or semantic completion for this route yet;
ordinary delegate without runner-image and explicit profiles remain unchanged.
This is an opt-in integration, not a universal default. Do not change flags
or attempt labels to bypass unresolved effects. Existing v1-v10 preserved.

CI execution can have effects beyond a draft: the owner must trust repository
workflows and candidate code before START. No proof of CI safety, independent
semantic correctness, or actual test coverage. Local Docker trust assumptions
and omissions remain. No live HSP publication, no PR #21 merge.

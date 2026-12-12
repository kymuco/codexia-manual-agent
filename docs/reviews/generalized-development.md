# Generalized Development — focused differential review

Baseline 1ea40d07a2f6313c0355335c16fcb6df29eb4fbf. Manual focused source
review of changed admission/session/discovery and existing compile/publish/
readback contracts. No independent reviewer or full audit.

## Observed authority and effect boundaries
- Prior installed admission and session creation constrained edit_paths to
  one file. Existing GitProfile, compile_patch, adaptive Port.publish,
  verify_publication and verify_write_checkpoints already support sets of
  paths. Existing adaptive config derives max_writes from scope size.
- New widened scope requires quality_revision True and two to four distinct
  selected existing source paths. Each natural-discovery additional edit
  must name already read evidence and contain a matching verbatim excerpt.
  The original target and all context pins remain fixed at START. Tests and
  workflow remain outside the multi-file edit scope. Filename classification
  is conservative and is not a semantic proof of a file's role.
- Existing compile and publication enforce path membership, syntax, exact
  before/after blobs, unchanged remainder of tree, exact draft identity and
  CI head. A failed POST is not automatically retried. A two-file publication
  needs six writes, not five; the budget and proof count are dynamic.
- v6 shares the research journal with v4/v5. v5 prompt and result shape are
  preserved. Existing Work contract 2.1.0 already describes multiple pinned
  edits; scope is part of exact profile/config identity. No new authority.

## Verification and review limitations
The first run (48975680029) had 84 passes and one failed CLI journey.
Discovery selected both source paths, but the added external test double
attempted JSON parsing of a plain READY response. Production recovery
correctly classified that send as uncertain. The revised fixture leaves READY
unchanged, uses coupled source changes, checks exact emitted candidate bytes
against an independently defined local test (base and each half must fail),
and adds a second-blob unknown-outcome scenario and v5 compatibility.
The CI provider itself is still a double, not proof of actual live GitHub
publication or model reasoning. Verify exact-head CI before acceptance.
Full regression, live CWA, large-file/new-file support, broader test authoring
and real project delegation remain outstanding. No HSP changes.

The original semantic rationale is stored in research evidence, but Work
receives only the selected task, criteria, source context and editable scope;
a richer evidence handoff is a future improvement. Existing 16KB source,
32KB snapshot, 12KB proposal and two-round limits are unchanged.

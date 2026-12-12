# Differential Verification — exact test comparisons

The new executable workspace schema v10 adds a model-selected verify
operation, without a new CLI flag or fixed development order. Earlier
v9 activities retain their original prompt and identity. For the selected
existing test target, the host constructs these projections:

| Projection | Outside target | Inside target |
| --- | --- | --- |
| baseline | Original | Original |
| regression | Candidate | Original |
| witness_baseline | Original | Candidate |
| candidate | Candidate | Candidate |

Each pair contains identical selected test bytes. Original tests modified
in the workspace are restored in the regression projection; new files
inside the target are excluded there. New/changed target bytes are used
in both witness runs. If target bytes are unchanged, only the original pair
is run. An existing test file (pytest) or directory (unittest/pytest)
must be chosen; "." cannot partition tests from sources. Omitted files
inside the target reject the comparison, outside omissions remain visible.

The model receives exact snapshot and candidate digests, exit transitions,
bounded output and omission counts. Local sealed process receipts preserve
the existing bounded output. Each projection has its own durable claim.
Known results are reused; unknown outcomes fence the remaining runs.
The report attached to a final candidate must match its exact digest.

The comparison is **not** a general proof of independent test selection,
coverage, meaningful collection or semantic correctness. Test helpers and
configuration outside the selected target may differ, and candidate code
can influence test execution. Exit 1 -> 0 is an observed exit transition,
not necessarily a proven bug fix. No semantic review or publication
authority is inferred. Candidate completion is not Work completion.

Run with the existing `runtime workspace --runner-image sha256:...` route.
No additional approval per comparison. Ordinary delegate and publication
remain unchanged. CI includes a real trusted synthetic container experiment,
not real CWA/model competence or HSP behavior. Future integration must
publish the exact reviewed candidate rather than regenerate it via another
developer prompt. Keep publication authorization separate from cognition.

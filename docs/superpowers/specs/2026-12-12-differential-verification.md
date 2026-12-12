# Differential verification (v10)

Goal: make test feedback useful for the user's actual objective, without
restricting the model's choice of editable files. New executable workspace
jobs can request verify(runner,target). Keep v9 immutable prompt/receipt
semantics and ordinary delegate unchanged for now. The model chooses when
and what to verify. The host constructs four exact projections:
baseline (original source and tests), regression (candidate outside target,
original target), witness baseline (original outside target, candidate target),
candidate (candidate everywhere). Existing target bytes in the regression
pair are restored, newly created target files excluded. No test-target root
"." (would revert everything). This establishes identical selected test bytes,
not a trusted test suite or independent semantic proof. Configuration and test
helpers outside target may change; omissions and scope are explicit. Record
exit transitions only; do not infer successful test collection, correctness,
or publication authority. A changed target gives a differential witness;
unchanged target needs only the original pair.

Reuse isolated container adapter and durable claim/outcome for each projection.
Resume known outcomes without rerun; unknown run fences later operations.
Return bounded output and exact candidate association; a new edit invalidates
association. Final candidate remains unpublished. Tests: exact bytes,
changed tests restored, unknown third run, same conversation and real
synthetic fixture in CI. No HSP edits. Publication still needs a separate
exact-candidate gate and independent review of actual intended behavior.

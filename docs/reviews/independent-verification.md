# Differential Verification — focused review

Baseline 200e4651ff8a5d2f28fbb934f890ab10afabc422, whose CI
48987015487 passed 113 regression tests, skipped the opt-in fixture in the
first step and then passed that real container fixture separately.

New model-selected verify operation uses existing snapshot projection,
isolated runner and exclusive durable claims. Trusted host constructs all
four byte sets; model arguments cannot substitute snapshot bytes, executable,
image or external endpoint. The original target and the candidate target are
each held fixed in their respective pair. Whole-project target is rejected;
omissions within target fail preflight. Output projection is bounded; report
uses exit codes, not untrusted stdout as an authorization verdict. Unknown
third execution prevents dispatch of the fourth. A final edit invalidates
prior candidate association. v9 prompts/results retained.

Residual limitations: target choice is model-selected and may be insufficient;
no independent test-author selection, coverage proof, test collection proof,
or protection against candidate code manipulating test semantics is claimed.
Outside-target test helpers and configuration may differ. Container/image/
daemon trust and projected snapshot omissions from v9 remain. All results
are local; no publication or owner responsibility expansion. No HSP changes.
Manual differential review, not independent auditor or formal ARA review.
Exact-head CI must be observed before claiming acceptance.

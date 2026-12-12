# P1b — discovery-backed delegation (first bounded slice)

Product constitution: docs/PRODUCT_CONSTITUTION.md.
The user should supply a repository and goal, not a profile JSON.

    codexia runtime delegate --registry REGISTRY --repository OWNER/REPO --auth-file AUTH "Correct src/math.py square"

This initial slice uses exact target/path/module matching in the goal and
conventional matching test filenames. It is NOT semantic project understanding.
A broad/ambiguous objective is not silently reduced to an arbitrary file.
Model-assisted bounded exploration is P3 work, not implemented here.

Use a new GET-only discovery adapter over gh, bound to the named public repo.
Resolve current main/tree, regular allowed Python source and independent test
context; reject test/config/credential edits. Inspect an active current
workflow with a successful historical pull_request run from the same repo,
first attempt, exact workflow blob at that run's head; verify completed jobs
and named successful test steps. Historical evidence does not prove future CI
or test quality. If multiple qualifying workflows or no evidence, stop before
sending models or publishing. Current account actor comes from GET user.
Default to adaptive 2.1.0, with the existing two-round experimental bound.
Criteria describe the actual goal and independent verification, never invent
domain requirements. Use existing normalize and pin to validate actual basis.

Persist discovered profile and evidence under stable local invocation identity,
with existing preparation/admission/host route. Bind initial preparation to
the exact discovered basis before READY sends and revalidate saved plan.
Repeat uses saved discovery, not a new candidate on a moved repository head.
No autonomous refresh on ambiguous outcomes, no new authority mechanism.

Tests: exact discovery, ambiguous/unsupported goals, missing tests, unrelated
CI, skipped tests, restricted GET adapter, full repository-goal CLI completion
and repeat on existing fixtures. No live model or GitHub effects in CI.

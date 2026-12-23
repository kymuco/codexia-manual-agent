# Household Supply Planner — first recovery-assisted pilot (2026-12-23)

## Claim and scope

Codexia completed the authorized engineering review of Serving-aware meal
planning and published reviewable changes in an isolated experimental branch.
This is a **completed, recovery-assisted development pilot**: it is evidence
of useful delivery and recovery continuity, not yet proof of intervention-free
operation, superior efficiency, or independent product acceptance. No merge
or new PR was authorized for this pilot.

- Repository: `kymuco/household-supply-planner`
- Starting draft PR: [#26](https://github.com/kymuco/household-supply-planner/pull/26)
- Immutable starting head: `7f69141d461368a541523abb24d1d2dbd2eb5047`
- Experimental branch: `pilot/codexia-20261223`
- Final head: `92822ea66a710b804f9a5eb6ed925e20b6e1f29f`
- [Exact accumulated diff](https://github.com/kymuco/household-supply-planner/compare/7f69141d461368a541523abb24d1d2dbd2eb5047...92822ea66a710b804f9a5eb6ed925e20b6e1f29f)

## Independently checked publication and CI

A read-only GitHub recheck on 2026-12-23 confirmed the exact experimental
branch head, five commits ahead of the immutable base, six changed files and
the original PR #26 still open/draft with its original head. The recheck is a
point-in-time observation, not a comprehensive audit of all external effects.

| Commit | Delivered change |
| --- | --- |
| [9c23ec8](https://github.com/kymuco/household-supply-planner/commit/9c23ec8adbb1a55ef720d59768140f6b53cf9efb) | F-07: preserve successful save when refresh fails |
| [53c237b](https://github.com/kymuco/household-supply-planner/commit/53c237b280f500407d40c7b8791e249552adcb25) | F-06: preserve newer plan-view intent |
| [a755e49](https://github.com/kymuco/household-supply-planner/commit/a755e4931c5bf9699d412fb4cef7ee5d84a718a4) | F-06b: parallel confirmation intent |
| [e4e382e](https://github.com/kymuco/household-supply-planner/commit/e4e382ee95770ffb8976fb3f048f2c4ab28fbc0c) | Execute the client regression suite in CI |
| [92822ea](https://github.com/kymuco/household-supply-planner/commit/92822ea66a710b804f9a5eb6ed925e20b6e1f29f) | One-line mobile smoke push trigger for this pilot branch |

The exact final head has two successful push-triggered workflow runs.
The following facts were checked in job logs, not merely inferred from a
green workflow badge:

| Check | Observed evidence |
| --- | --- |
| [Main CI, Python 3.11](https://github.com/kymuco/household-supply-planner/actions/runs/51363795109/job/158690642824) | 509 passed |
| [Main CI, Python 3.13](https://github.com/kymuco/household-supply-planner/actions/runs/51363795109/job/158690642912) | 509 passed (same test suite on a second version) |
| [Recipe client Node job](https://github.com/kymuco/household-supply-planner/actions/runs/51363795109/job/158690642455) | 12 PASS lines, standalone `RECIPE_CLIENT_REGRESSIONS_OK` |
| [Chrome mobile smoke](https://github.com/kymuco/household-supply-planner/actions/runs/51363795405/job/158690642975) | 8 PASS lines, standalone `MOBILE_UX_SMOKE_OK` |

The Node regression fixtures deliberately model DOM/server behavior.
Browser smoke exercises eight broader mobile workflows, not every race or
assistive-technology scenario. The tests were not independently rerun by the
record author; the remote logs and exact branch were independently observed.

## Engineering findings

- F-06, F-06b and F-07: published fixes, protected by the executed regression
  suite in the tested scenarios.
- F-04: numerical precision loss in boundary examples and two candidate
  serializers were reported; an end-to-end HTTP effect was not established.
- F-08: expanded card state can be lost on rerender; keyboard-focus severity
  has not been demonstrated in a full dynamic interaction.
- Other findings remain limitations, unconfirmed risks or negative results
  in the examined conditions. No blanket correctness conclusion is warranted.

No edits for F-04 or F-08 were included. Independent visual/accessibility
acceptance, live production behavior and full defect exclusion are not claimed.

## What Codexia actually demonstrated

The initial delegated run reached a useful partial result but stopped with
F-06b unpublished after repeated Worker nonperformance. The follow-up
Controller could execute authorized changes directly and published the fix
and CI automation. Turn 7 then became uncertain after a read-side HTTP 429.
Canonical history and the operator's direct inspection showed the last
confirmed turn, but absence of a dispatch did not prove non-delivery.

The operator updated Codexia and explicitly authorized one new attempt via
`--retry-unseen`. The original dispatch was retained. In the supplied
terminal transcript the task then executed turns 7–20 (14 turns) through
Controller SELF, Worker replacement, bounded assignments, independent
CI_CHECK and a terminal DONE. No further operator input appears in that
interval. The recovery mode was exercised in a live task; the foreground
WAITING path for a genuinely pending reply was not demonstrated by this
specific successful continuation.

Relevant runtime commits:

- [d548eb3](https://github.com/kymuco/codexia-manual-agent/commit/d548eb32e5d8ce51ba0f6a5d2bd861df290439a5): exact recovery diagnostics.
- [42525a3](https://github.com/kymuco/codexia-manual-agent/commit/42525a3c239ce7204e72b90b3ea8958dfb89a0d0): one operator-authorized invisible-turn replacement, preserving the original.
- [6a8790c](https://github.com/kymuco/codexia-manual-agent/commit/6a8790c9c443694ecaa2ab155626768abaef6ecc): persisted WAITING and read-side cooldown across restarts.

## Efficiency and experimental limitations

The Controller's final report counted 18 delegated assignments: 9 fully
resultative, 2 partly resultative, and 7 unproductive. Approximately 290
logical operations were reported; the accounting method is not uniform and
is not an API-call count. Active operator time, token use and cost were not
measured. The earlier Native Chat comparison had unequal context, was not
randomized, and lacks complete independent blind acceptance. It cannot
establish a comparative winner or an autonomy rate from one case.

This case passes a narrow *useful, externally checkable delivery after
recovery* criterion. It does not pass a strict *zero operator intervention
from task start to completion* criterion.

## Next product experiment

Integrate the proven recovery implementation into the active development
branch and run its existing hosted CI. Use Codexia for another real project
task, with its initial head, conditions, human interventions (including
active time), outcome and verification recorded. Test network interruption
and restart in a controlled environment; simulate HTTP 429 rather than
deliberately exhausting service limits. Do not add features merely to
increase the complexity of the runtime.

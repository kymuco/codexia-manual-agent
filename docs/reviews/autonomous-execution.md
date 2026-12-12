# Autonomous Execution — focused differential review

Baseline: f341497e8d29f912255b02a19d79b4f682bf15cc. Reviewed the existing
CWA/project ownership, new snapshot and process adapter, CLI and Runplane
command runner (e8d80396b34cea915eb8734adb3ce211cdd8401b). Manual targeted
review, no independent auditor or formal ARA certification.

Runplane provides bounded process outcomes; its inspected contract does not
establish a sandbox for generated code. The new adapter is opt-in and uses
an operator-selected local Linux image ID, fixed container arguments and
a bounded snapshot. No host project mount, environment/credential forwarding,
auto-pull or host Python fallback. Docker daemon/context, image and runtime
are trusted. A hostile or misconfigured daemon/image, kernel escape, or
provider-native connector effect is not covered. Model stdout is untrusted.

The exact snapshot digest includes projected bytes and omissions; only
eligible regular repository text is materialized. The test may omit necessary
configuration/binary assets; count/sample/digest describe those omissions.
A successful command does not establish meaningful test collection or
independent behavioral correctness. The candidate can edit tests. The
verification projection associates a test observation only with its exact
candidate and never promotes it to Work completion.

A sealed intent and exclusive claim precede the container operation. Replay
reads its exact saved outcome, or fences an unknown claim. Timeout cleanup
checks ownership label and full container ID; even attempted cleanup does
not establish a known result. Bounded output is drained without unbounded
host memory capture. No automatic retries. The existing local advisory lock
does not protect against a malicious local operator or another registry.

Verification: test-first commit run 48986445915 observed 107 passes and four
expected missing-feature errors, after implementation was already published.
Added stale-result and cleanup regressions, plus a real Docker CI integration
on a trusted synthetic failing-then-passing unittest. The CI fixture explicitly
pulls official python:3.11-slim (mutable tag for the fixture only) and records
its immutable local image ID. Product never pulls. No live Windows/CWA
execution or target-project publication. Observe exact-head CI before
acceptance. Full historical regression and independent review remain separate.

First implementation CI 48986648503: 108 passed, three failed because
the historical external API fixture exposes other.py as a sentinel f*40 blob
without bytes. A full projected snapshot correctly requests that blob; the
fixture raises StopIteration. Provide real bytes and matching blob identity
only in the new execution test module. Do not relax production blob checks.
The intermediate expanded CI may encounter the same fixture defect.

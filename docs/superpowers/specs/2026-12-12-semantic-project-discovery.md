# P1c — semantic project discovery, first supported increment

Product constitution: docs/PRODUCT_CONSTITUTION.md. This extends P1b's
single-command repository delegation when its deterministic target selection
cannot resolve a goal. A broad goal is not silently mapped to an arbitrary
file or reported as complete after one patch.

Design: use the public main tree, allowed regular Python files with conventional
independent test matches, repository README (when present and within existing
text limits), and current workflow evidence. First model turn chooses one
offered candidate to inspect, with a reason; second reads exact selected source
and test contents and proposes one bounded improvement, citing verbatim excerpts
from both. It may stop with an honest reason. The proposal is not proof of a
defect or of test coverage. Reuse the existing P1b CI discovery and Gen2
adaptive 2.1.0 admission. Preserve the original broad goal separately and label
the Work/result as a first increment. Human sees the selected concrete purpose
and criteria at the single existing START.

Use two bounded new-chat preparation turns via a shared durable first-turn
primitive extracted from chat_provisioning. Every request is derived from a
sealed discovery record, exact repository/goal/attempt and pinned data. No
arbitrary tool calls from model output, no repository writes, no Work grants.
Persist returned identities before readback, exact canonical user/assistant
binding, exclusive claim, no replay if unknown. Malformed or ungrounded answers
stop without creating work. Known identity recovery only reads. Existing READY
contract unchanged. Fresh chat count is transitional; P2 will manage project
cognition and continuity. No new work lifecycle or autonomous scheduler.

Budget: at most 2 semantic turns; at most 256 candidate entries and bounded
material/prompt size; exact immutable blobs <= existing 16KB; context <= existing
32KB at admission. No claim of whole-project analysis; unsupported larger
source/test files and nonconventional tests are outside this first slice.
Keep previous deterministic route for named targets and explicit profile route.
Testing: real discovery/Gen2 with external doubles; broad goal, exact grounding,
invalid target/excerpts/binding, stop, known identity recovery, unknown send
no replay, repeat completed invocation, old regressions. Preserve source read
privacy (no auth bytes), no live effects. Real project not modified.

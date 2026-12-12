# P1c focused differential review

Baseline: 18461ab18fb9872abdefefc89be55ef74f9e832f. Scope: new semantic
discovery and changed preparation/CLI routing. Manual review, not independent
subagent review or a full repository security audit.

Observed boundaries: public repository identity and immutable tree/blob
readback; two sealed first-turn materials; model outputs parsed as data;
one offered target; exact observed excerpts; pre-existing CI and admission
pinning; single explicit START before Work admission/arming; no GitHub POST
or Work grant during semantic discovery. The model cannot choose URLs,
arbitrary shell commands or a wider file set. Exact excerpts prove observation
only, not correctness of the model diagnosis or test sufficiency.

Two review findings on the first implementation:
1. If discovery is interrupted before discovery.json is saved, deterministic
   selection could be attempted again against changed repository state.
   Fix: persist semantic-route.json before entering semantic discovery; retry
   follows that route and verifies identical stage material. Regression:
   test_semantic_route_is_not_reselected_after_ambiguous_turn.
2. Distinct broad goals could converge on the same task/profile and therefore
   share a delegation preparation key. Fix: include the original discovery
   identity in semantic-only job keys. Regression:
   test_distinct_original_intents_do_not_share_prepared_work.

Residual limits: local records rely on trusted local ownership, not hostile
filesystem tamper resistance; model may make poor semantic choices despite
valid evidence; known/unknown creation recovery follows existing narrow
first-turn contract. Public files can contain sensitive material; filename
filtering is not DLP. Discovery uses two fresh model chats; no live CWA or
generalized multi-file/whole-project acceptance is established. Full historical
Windows regression and independent audit remain outstanding. No Household
Supply Planner write. Verify the CI for the exact commit before acceptance.

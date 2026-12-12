# Autonomous Judgment & Continuity — proposed design

Status: proposed implementation direction, not an implemented feature or an acceptance claim.
Baseline: c0f4e54237e6d7d8ed75f7c64cc8b97b71d3712a (Product Runtime Consolidation).
The previous Attention-first proposal is superseded as the product direction.
The existing Gen2 Work model and its accepted execution route remain the foundation.

## Product intent

Transfer responsibility for useful work, not just individual execution steps.
The owner provides direction, meaningful constraints, resources and delegated
authority. Codexia investigates, chooses methods, revises its plans, evaluates
results and acts independently within that delegation. An internal plan is a
working hypothesis, not an authority contract. The owner must not become the
runtime's routine scheduler, debugger or reviewer.

A meaningful result should be reported, not silently treated as a mandate for
unrelated new work. When useful work remains within the delegated objective,
continue it without making the owner supervise each iteration. Continuing an
ongoing responsibility after a completed Work may require a new linked Work;
do not reopen terminal Work or pretend completion is perpetual execution.

The owner's stated priority is autonomous usefulness, not more permission
prompts. Safety must primarily be provided by the system, not by forcing the
owner to micromanage routine decisions.

## Observed implementation constraints

At the baseline, standalone_host/adaptive_development_pack.py already advances
after invalid/rejected candidates and verified required CI failures. Its replay
function nevertheless converts interpretation rejection, review continue/reject,
format repair exhaustion and certain CI outcomes to Attention. Its plan response
can request Attention without a substantive human question. All three installed
reviewed Packs decline to propose after Attention/AttentionResponse, and reject
responses when projecting cognition context. reviewed_host.py and persistent_host.py
revoke authority on Attention. PersistentHost binds each slice to a durable
frontier. program_authority.py has an immutable stopped journal.

These are facts about the reviewed code, not evidence of a universal runtime
failure. The prior installed Development proof was successful: draft PR 5,
CI 48843572887, Work revision 40, five model sends, four capability dispatches,
zero observed human interventions after START, revoked authority. It remains
a bounded proof, not evidence that every Pack is live-ready.

## Approaches considered

1. Attention-first: make every interruption resumable through a new grant.
   Preserves boundaries but optimizes a workflow the owner does not want.
2. Unrestricted agent loop: let model output directly choose and execute actions.
   Avoids prompt friction but conflates judgment, effect authorization and evidence;
   loses the existing recovery and verification properties.
3. Autonomous judgment on the existing Work runtime (recommended):
   expand independent decision and repair paths first; use Attention for genuinely
   material owner input. Retain exact effect admission and evidence as internal
   machinery. Later make ongoing delegation and continuation ergonomic.

## Decision semantics

Routine uncertainty is a reason to gather evidence, try a reversible alternative,
or make a reasoned assumption and verify it. Critique, failed experiments and
known test failures normally lead to independent correction. Do not equate a
model's request for help, malformed output, a failed test, exhausted budget,
unavailable provider or unknown effect with a human judgment requirement.

Proposed distinctions, not new canonical Work states:
- Continue: meaningful next action within the objective and available authority.
- Revise method: choose a different plan or repair a known defect; no new owner
  approval merely because the original internal plan changes.
- Investigate: resolve uncertainty through available evidence.
- Report result: verified completion of this Work; report limitations and
  useful next opportunities.
- Request judgment: owner-only preference, material change of objective or
  substantial consequence outside delegated authority; include evidence,
  recommendation, alternatives and consequence of deferral.
- Operationally blocked: unavailable capability, exhausted resources, or
  unresolved effects; explain the actual blocker. Never replay unknown effects
  or fabricate evidence. Distinguish a resource decision that genuinely needs
  the owner from a recoverable technical issue.

Do not add a universal numeric risk score or a blanket permission matrix.
Judge in context. Effect authorization remains a separate trusted host decision,
not an assertion in model text. Delegated authority can eventually be broad and
long-lived, but is not self-issued. Preserve cancellation, revocation, integrity,
and unknown-effect recovery. A human response supplies context; it does not
implicitly revive a revoked grant or authorize an unrelated effect.

## AJC-01: first vertical slice — independent quality improvement

Start from the installed Adaptive Development Pack, not a new agent framework.
When a known published draft passes its pinned CI but interpretation or review
finds a concrete remaining defect within the original objective, Codexia should
be able to propose and verify an improved candidate in the same Work, using
the already supported distinct publication slots and available budget.
This extends an existing adaptive route rather than building a second one.

Design requirements before implementation:
- Bind a substantive judgment to exact candidate, verified CI and original
  criteria; retain evidence and an actionable reason for a proposed revision.
- A later candidate is not a replay of the prior publication. Preserve distinct
  identities and prior evidence. Do not modify independent tests or CI.
- A review finding that calls for wider scope is not an in-scope repair.
- Never turn an unknown dispatch outcome into a new publication.
- A green CI is not a sufficient reason to ignore a verified quality defect;
  a model's unsubstantiated desire to improve is not sufficient reason to loop.
- Existing historical session/profile/role bindings must remain readable.
  Version changed contracts explicitly; do not silently change pinned prompts.
- Reuse the existing WorkStore, RoleRun, CapabilityNeed, evidence and completion
  admission. No Gen3, second scheduler, duplicate lifecycle or new demo product.
- Keep current adaptive execution limits for the first experiment as an
  experimental envelope, not as the desired permanent product policy.

Proof cases: green CI + actionable in-scope defect -> independent second
candidate -> verified completion; already adequate result -> completion
without speculative churn; material change of direction -> meaningful
Attention; unknown effect -> recovery fence; exhausted budget -> truthful
operational stop rather than false completion; unchanged old sessions and
negative cases remain valid. An actual implementation needs new failing tests
and then targeted regression, followed by a real useful task when the route
is ready. No acceptance is asserted here.

## Subsequent increments

AJC-02: meaningful Attention and same-Work human-response continuation when
needed, using existing AttentionAdmission and exact frontier evidence.
AJC-03: standing delegated responsibility and successor proposals for useful
ongoing activity; separate a completed Work from the next bounded objective.
AJC-04: natural delegation and user-facing Work overview. Remove manual READY
chats, raw digests and repeated technical confirmations from ordinary use.
AJC-05: concurrent independent Work and recovery; while one Work requires
human input, other authorized Work can progress. No concurrency claim yet.

Ordering is a proposed engineering choice. Do not defer a useful real workflow
merely to complete every abstract subsystem. Prefer incremental use on real
projects and feedback on the actual burden removed from the owner.

## Human interaction

Default surface: what has been done, what is happening, next direction and
material decisions that really need the owner. A request for judgment should
state why it matters, recommend an option, show consequences and allow
deferral. A routine progress notification is not a permission dialog.
Expose provenance, logs, hashes and scope details on demand. Do not create a
new visual shell before the actual runtime semantics work.

## Evaluation

Primary: amount of useful verified work accepted without human steering,
owner active time, completion quality, avoidable interruptions and unresolved
important decisions. Compare against manual work on comparable tasks where
feasible; do not claim savings from a single fixture. Record actual failures,
duplicate effects, unnecessary activity, cost, elapsed time and scope violations
as countermetrics. Test count is regression evidence, not a usefulness metric.

This document records direction and a first bounded slice. It does not grant
live execution authority or assert that implementation or empirical comparison
has occurred.

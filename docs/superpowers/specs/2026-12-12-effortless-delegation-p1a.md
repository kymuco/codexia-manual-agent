# P1a — one-command delegation with a reusable project profile

Goal: remove manual preparation, submission, hash copying, arming and service
management for one existing bounded development Work. This is not yet full
natural project discovery. The reusable profile contains the existing trusted
development admission fields except purpose and chats. The user supplies a
goal. Command:

    codexia runtime delegate --registry REGISTRY --profile PROJECT.json "goal"

The profile is a one-time configured scope, not a model-generated authority
source. P1b will reduce profile/configuration burden and P3 will discover work.
The existing one-file, two-round, public-main restriction stays until a tested
generalized development route exists. No Household Supply Planner changes.

Plan:
1. Validate profile and goal through existing admission normalization. Derive
   a stable invocation identity from exact request + optional explicit attempt
   label. Persist plan under a dedicated sibling directory outside the registry
   and pilots. Reuse it after interruptions. Do not automatically refresh an
   expired plan or replay unknown bootstrap/arm/dispatch outcomes.
2. Call existing chat preparation only when no plan exists. Validate any
   saved plan's digest, registry, request and preparation provenance before use.
3. Show the actual pinned repo/base, goal, paths, criteria, actor, CI and
   allowed publication effects. Ask once for a simple START; no pasted hashes.
   A declined start leaves a reusable ungranted plan, no GitHub writes.
4. Submit through existing Admission; use deterministic session root to
   recognize an already registered exact session, never recreate it. A partial
   unregistered root is fenced for inspection. Check profile, scope and kind
   before any use. Arm using the exact session digest; never re-arm a previously
   admitted/revoked grant or an interrupted arm.
5. Drive only that Work using PersistentHost.tick, stop at yielded, blocked,
   no-progress, completed, Attention or existing bounded slice limit. On
   repeated invocation observe terminal state or continue an already admitted
   exact Work, no new confirmation or model bootstraps. Pending slices stay
   fenced. No new scheduler.
6. Focused tests: decline, one confirmation, no replay on repeated invocation,
   known existing plan, invalid profile, lost bootstrap, actual canonical
   Work completion using existing external doubles, old CLI regression.

Research evaluation: collect owner interventions and active time separately
from runtime duration; compare to old five-command workflow and direct coding
assistant on comparable real tasks before making time-savings claims.
Security review focus: request/plan/session identity, authority crossing,
interrupted arm, unknown effects, unintended duplicate Work and output privacy.
UX principles: single primary action, progress messages, readable result and
state-specific recovery guidance; no technical hashes required from user.

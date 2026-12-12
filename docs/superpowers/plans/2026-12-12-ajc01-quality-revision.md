# AJC-01 implementation plan

Goal: autonomously revise an inadequate green-CI draft, then verify completion of the same Work, without additional human steering.

Spec: docs/superpowers/specs/2026-12-12-autonomous-judgment-continuity-design.md

1. Write integration tests against real Gen2 and existing deterministic GitHub/cognition fixtures. Run focused CI on this feature branch. No live effects.
2. Introduce an explicitly selected adaptive quality-revision contract (2.1.0), retaining exact 2.0.0 profile/role/pack identities. Keep capability bindings and external ports unchanged. Add a pinned review basis and validated structured judgment. Require real editable candidate excerpt, original criterion, nonempty reason and correction for autonomous revision.
3. Replay green-CI findings into the existing next-round plan. Preserve prior evidence, distinct publication slots and no-replay recovery. Treat a justified material owner decision as Attention; exhausted revision budget or identical candidate as an operational stop without false completion. Never automatically renew authority.
4. Expose the contract through installed admission; retain old plan semantics when opt-in is absent. No new runtime or new permission prompt between rounds.
5. Verify new cases and existing adaptive regressions, then inspect diff and report actual evidence. Full historical Windows regression and real installed acceptance remain separate.

Ruling: use a versioned opt-in in this first slice to preserve historical reconstruction and unexpired old plans. It is not a future UX requirement. The focused CI workflow is branch-only, with read-only repository permissions and no real model/GitHub effects.

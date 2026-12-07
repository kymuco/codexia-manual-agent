# DW8.6.2 — Split Research Deployment (runtime policy)

The prior Unified Pack coupled the development base branch/SHA to the trusted workflow dispatch ref/HEAD. Stacked Adaptive Reservoir research branches and main-hosted infrastructure require distinct identities. This is a host policy increment, not a new executor.

## Version and scope

- Existing `codexia.dw853.config.v1` and `codexia.dw861.config.v2` remain unchanged in semantics and identity. Unified Pack 1.0.0 and 1.1.0 remain reconstructible.
- New `codexia.dw862.config.v3` adds `deployment_mode: split-main-v1` with `role_format: single-escape-json-v1`. Unified Pack/workflow version 1.2.0; unchanged role instructions/bindings from 1.1.0.
- Development scope must select a non-main branch and exact base SHA. All experiment candidates must share one separate main HEAD, repo, actor, workflow ID, path and workflow SHA-256. Both scopes must be within the same repository. The two pinned base commits must differ.
- Every candidate contains literal `source_sha: $verified_ci_head` before admission. The existing bound-probe logic substitutes the exact observed CI-passed development HEAD, including the repaired HEAD where applicable. No other field changes. Both scopes are included in the Pack digest and the existing GoalGrant's Pack pin. No implicit migration, regrant, or additional mutation authority.
- Publication/repair, CI observation, dispatch, run observation, artifact and report ports are unchanged. Dispatch preflight continues to verify actor, repository, active workflow ID/path, exact workflow bytes and main HEAD before the existing durable POST fence. Receipt recovery reconstructs the same child grant from the canonical Need.
- A moving main or changed workflow fails closed; there is no automatic ref refresh. A failed preflight may leave a reserved, handed-off request; do not replay it.

## Deployment prerequisites still outstanding

This increment does NOT deploy a workflow. The existing TDNR-01 frozen workflow cannot execute new TDNR-02A source. A separately reviewed trusted workflow must actually read/execute the intended source commit and report run/source identity. PR CI on the stacked research base must be verified separately (existing CI observation does not prove required checks). Source path allowlisting alone is not a sandbox; no privileged or secret-bearing runner should execute model-proposed code. A scientific protocol and evidence contract remain necessary. No research PR merges, no experiment dispatch, no new live Work or Grant are performed by this installer.

## Verification

Tests use real local WorkStore and policy/port machinery with simulated GitHub and model transports. Separate base branch (including slash), distinct infrastructure HEAD and final source HEAD; normal and repaired execution paths; immutable catalog, old-format refusal, drift before POST, and receipt-only dispatch recovery. Native regression required on Windows.

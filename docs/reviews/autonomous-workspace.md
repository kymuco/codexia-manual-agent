# Autonomous Workspace — focused differential review

Baseline 1eed83b301382be20ff758155c6b473644b1fc46. Manual focused review
of virtual overlay, shared autonomous loop, semantic schema, project settlement
and public CLI. No independent review or complete security audit.

The previous read-only route is preserved as v7. v8 uses the same exact
durable attachment/receipt and project ownership contracts; the schema
separates prompts and outcomes. The workspace route cannot enter Gen2
publication; it produces a candidate, not a Work completion. Replay
reconstructs pure edits from saved model turns against verified immutable
Git data. A known result returns without new sends. Ambiguous uploads/sends
remain fenced by the existing host. Main drift remains a blocker.

Logical paths are validated against the actual full tree and overlay.
Creation rejects collisions including case aliases and non-directory
ancestors. Existing edit requires a matching content digest and unique
replacement; restoration discards only candidate state. The candidate
manifest binds repository identity, commit, before and after blob/hash
and exact UTF-8 text. Resource rejection leaves the previous candidate
unchanged. No filesystem path resolution or execution of supplied code.
Python syntax check is AST parsing only. Existing tests may be changed in
the candidate, which is not an independent behavioral test result.
Native provider tools are not enforced by a local sandbox.

Added checks for more than four paths, resource rollback, real CLI export,
case alias, and no host code execution. Exact-head CI must be observed
before accepting. Full historical regression, installed CWA, isolated
behavioral runner, publication and owner responsibility remain outstanding.
The 160KB serialized candidate envelope is a resource limit, not a
preselected file-count scope. A resource slice still needs repeat invocation.
No HSP changes or PR merge.

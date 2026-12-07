# DW6.4.1 Ruff CI diagnostics rebase v2

This hotfix is rebuilt from the **exact installed DW6.3.1 pytest-aware source**
`d78cf120c5319302abac8e247110c4b6ef3bd3fc82d350e8d06430a5ece5bf5f`.
The earlier Ruff package incorrectly required the old `c52a1dbb…` source and
would have erased support for pytest diagnostic collection. Do not use it.

Changes confined to `_lint_diagnostics`: accepts Ruff families like F401, I001,
RUF100 as well as SIM codes, but *only with adjacent `.py:line[:column]` evidence*;
retains pytest summary and fallback handling, max two failed runs, max four
findings, 190-character output and all fixed `gh run view --log-failed` checks.

The installer stops unless the target source SHA matches exactly. It adds one
regression test and this documentation, then atomically replaces only the known
CI-repair module; any failed test rolls back the source and added files.
It never sends model messages, invokes GitHub mutations, alters grant or journals,
or runs DW6.4.1 drive. The appended live-log inspection is read-only.

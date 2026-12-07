# DW9.2D.1 — CWA Unified compatibility candidate

Exact v0.4.2 release commit: `a99e6df6317651649e6b3cad601c6ea4ec8604f6`.
This patch is staged only. It does not alter Gen2 core, persistent Host, admission,
registry, packs, grants, stored work, or the external Supervisor. The previous
accepted source snapshot is preserved. No transport operation is performed by
installation or preflight.

Changes: update dependency and old revision assertions; call confirmed_answer
with the saved conversation, user and parent identities; fail closed when the
current branch is unconfirmed; enable canonical final text in the existing
opt-in durable CWA provider, and stalled-stream reconciliation only for its
existing persistent conversation case. Keep the original journal, verification,
and no-replay rules. Ordinary HTTP provider defaults are unchanged.

The actual DW9.2C live path uses DW87D / DW83A / DW6 and an external Supervisor
v164 plus its sibling http_probe.py. It does not use the opt-in durable provider
above. Its compatibility is NOT yet verified. Inspect both exact source files
before any live migration, including child process import paths and CWA send
callbacks. No automatic removal of Supervisor or activation of an alternate
transport. Static preflight reports syntactic references only, not compatibility.

Run in an isolated venv with exact VCS CWA installation and no old CWA checkout
in PYTHONPATH. Existing WorkStore and historical sessions need no migration.
Do not start or resume work from the staged source. Keep existing operational
venv untouched until review, dependency tests, and live acceptance are complete.

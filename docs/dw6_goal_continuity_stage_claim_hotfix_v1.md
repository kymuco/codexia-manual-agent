# DW6.4.1 — Stage 4A structured-claim parser and exact incident recovery

## Incident (2026-11-21)

A verified Worker stage-completion reply for PR #63 had a long `reason` and a JSON-object `next_stage` containing a proposed Stage 4A. The original DW6.4.1 expected a `reason` of at most 500 characters and a string `next_stage` of at most 120 characters, so it persisted terminal `INVALID_STAGE_COMPLETION_CLAIM`, despite an independently verified CI PASS. No new PR was created.

## Patch

* Accept an exact stage completion claim with `reason` up to 1200 characters and either a short `next_stage` string or a size/depth-bounded metadata object with `id` and `title`.
* Metadata is **not** a command; only a validated `id: title` hint is used in the next Worker prompt. Execution authority remains gated by existing Controller/GitHub policies.
* Future Worker prompts request a short `next_stage` text to minimize schema ambiguity.
* Existing `program_complete`, tool execution, PR scope, budget, CI and reviewer gates remain unchanged.

## Recovery

`tools.dw6_goal_continuity_stage_recover_v1 inspect` verifies all of: exact sealed blocked journal SHA, exact grant, specific Worker and Controller IDs and response hashes, latest live chat frontier and GitHub CI PR #63 HEAD, and structured Stage 4A intent. It is read-only, sends no model messages, and writes nothing to GitHub.

`recover` asks the human to type a proof-specific `RECOVER …` confirmation and repeats all live checks afterward. On success it performs one atomic *local state* transition from the terminal `blocked` journal to `worker_resume`, with `stage_nudges=1`, pinned advanced Worker frontier, bounded Stage 4A hint and auditable recovery proof. It DOES NOT send Worker or Controller messages or modify the PR. Subsequent `drive` is a separate potentially mutating action within the existing grant; do not rerun it blindly after errors. This recovery cannot be used for other blocked states, other Worker replies or repeated recovery.

## Installation

Read-only preflight: `python -B install_dw641_stage_hotfix.py --codexia W:\dev\codexia-daily --state-dir "$env:LOCALAPPDATA\Codexia\pilots\adaptive-reservoir\github_pr_gate"`

Installation: same command with `--apply`. It modifies only `tools/dw6_goal_continuity_v1.py`, adds one recovery module, one test and this document, keeps a local backup of the original module, and runs 161 offline regression tests. Does not modify grants or state journals.

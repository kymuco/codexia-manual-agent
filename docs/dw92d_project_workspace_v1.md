# DW9.2D.3A — project-scoped development admission

This is an additive project convenience layer over the existing Admission,
Registry, Persistent Host and Native Transport. No new semantic Work owner,
no WorkStore migrations, no external Supervisor for new project sessions.

## Policy and backward compatibility

The new development request schema is
`codexia.dw92d.project-development-request.v2`. It pins repository numeric ID,
visibility, and the project's SHA-256; the latter is also in the immutable
GitProfile in the session and thus covered by the Pack and grant. Historical
public GitProfile manifests remain byte-identical. Legacy requests retain
public-only, one-file admission. New project requests require native CWA and
allow multiple editable text source files. Selection is limited by the actual
32,000-byte serialized snapshot/candidate capacity, not the legacy twelve-path
or 16,000-byte per-file cap. An individual file can use up to that shared
capacity. The established proposal format still permits eight exact
replacement operations, each matching a unique original location. Budgets
are derived from the number of files that can actually be changed. No
new-file, deletion, rename, arbitrary command or merge functionality is
introduced in this increment. The normal two-round policy remains unchanged.

Private repository access uses the existing authenticated local `gh` CLI.
Private visibility must be declared and is checked against the numeric ID on
admission and before GitHub publication/CI checks. A visibility change is a
scope change, not permission to continue. Private source can be sent to the
configured ChatGPT conversations and is persisted in local Work/evidence
files. Filename filters are not a DLP boundary. Project creation explicitly
requires `allow_model_source` and `allow_candidate_ci`; the user must review
these permissions and CI credentials. Candidate code may execute in all
triggered workflows, not just the pinned observation workflow. Draft branches
are not an execution sandbox. No public fork, merge, deletion, force push or
credential discovery. Keep private evidence archives private.

## Project workflow

`python -m tools.dw92d_project_v1 discover --repository OWNER/REPO` reads
repository identity, exact main commit/tree, workflow inventory and eligible
file metadata. It fetches no source blobs, sends no model requests, writes
nothing to GitHub. It does not certify general CI applicability.

A project spec is created once as a local JSON file. Example (replace paths,
workflow IDs/job/step names and auth file with actual values):

```json
{
  "schema": "codexia.dw92d.project-spec.v1",
  "project": "my-project",
  "repository": "owner/repository",
  "repository_private": true,
  "allow_model_source": true,
  "allow_candidate_ci": true,
  "source_paths": ["src/a.py", "src/b.py", "tests/test_a.py"],
  "edit_paths": ["src/a.py", "src/b.py"],
  "default_paths": ["src/a.py", "src/b.py", "tests/test_a.py"],
  "default_edit_paths": ["src/a.py", "src/b.py"],
  "execution": {"workflow_id": 17, "actor": "owner", "jobs": [["test", ["Tests"]]], "criteria": ["Preserve existing independent tests and complete the requested objective."], "base_ref": "main", "polls": 40},
  "repair_steps": [["test", "Tests"]],
  "auth_file": "W:\\dev\\chatgpt-web-adapter\\auth_data.json",
  "max_rounds": 2
}
```

`create --registry REG --spec SPEC` verifies identity and saves the immutable
project policy in `REG/projects-v1/NAME.json`. It does not grant execution.
`new --registry REG --project NAME --purpose OBJECTIVE --worker CHAT --controller CHAT`
creates an ungranted Work, saves the exact reviewed admission plan under
`projects-v1/plans`, rechecks pinned source and anchors, and registers the Work.
`launch` performs the same local admission and prompts for one exact
`START <session_sha256>` to arm and execute that Work only. It takes the
existing service owner lock before execution. It never replays ambiguous
operations. Optional repeated `--read PATH`, `--edit PATH`, `--criterion TEXT`
select subsets of project policy and acceptance criteria for this Work.
If the operator declines START, the registered ungranted Work remains;
inspect/start that exact Work through existing Host commands rather than
recreating it. `status --registry REG --project NAME` projects matching
canonical Work records by repository identity, including historical sessions.

## Actual boundaries and remaining work

Project policies are immutable in this increment; no dynamic model-driven
retrieval, no automatic chat creation, no web write controls or parallel
execution. Existing underlying JSON, model context and Git tree proof
capacities remain; a selected snapshot that does not fit fails before START.
The next generalization must provide dynamic context and local/remote test
execution as verified capabilities, rather than forcing every project to
have an identical GitHub CI workflow. Do not interpret a successful specialized
CI workflow as a general test suite. This package does not change PI or run
any live model/GitHub effects. Tests emulate private GitHub, CWA and CI.

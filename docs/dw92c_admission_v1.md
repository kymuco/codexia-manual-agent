# DW9.2C.2 — Unified local Work admission v1

Additive local operator interface for the already live-accepted reviewed-draft v1 Pack. No new Work ontology, semantic state machine, external effect authority or transport. The existing Registry v1 remains unchanged. No daemon, HTTP listener, agent-facing submission endpoint, grant renewal, automatic START, or activation of the offline-only adaptive/research Hosts.

## Plan, submit, start

1. The trusted operator supplies one explicit JSON request. Select an existing isolated **public** GitHub repository with `main`, an active pinned CI workflow, named jobs/steps, explicit acceptance criteria, one existing editable Python file and up to eleven other explicitly selected context files. No file discovery by a model, no automatic repository creation, no branch/tag selection, no creation of new files. The operator must review the repository (including all other executable workflows and CI settings) for safety and data disclosure. Path/size checks are not a secret detector or sandbox.
2. `plan` uses the existing `GhApi` only via GET to discover the current main commit/tree, exact selected blobs, and workflow ID/path/blob. It reuses `read_profile` and additionally reads the exact workflow bytes, verifying Git blob identity. It checks fresh distinct Worker/Controller ready markers and the pinned Supervisor binary. The generated plan JSON contains the full source snapshot, workflow, chat anchors, configuration paths, and a digest; inspect locally and do not upload if sensitive. It does **not** contain auth-file contents. It expires after 30 minutes. No Work, journal, grant, model send or publication is created by plan. The operator's approval binds the exact plan bytes via the canonical digest, not a model's interpretation of the goal.
3. `submit` needs that exact digest. It re-reads repository and chat state and refuses drift, expiry or chat reuse. A deterministic root name (`dw92c-admission-<plan_id>`) prevents silently creating a second Work from the same plan. It creates a new existing-format reviewed-draft Work, with the existing bounded two-hour session config (12 sends, up to 2 rounds, 4 dispatches, 4 steps, 4 format repairs and one publication, up to five POSTs). It enrolls the exact session using Registry v1. No authority journal or grant is admitted. The two-hour interval starts at submit, not START; an expired session cannot be activated by renewing the original plan.
4. `start` through the existing registry still requires the exact **session** digest and the original interactive START challenge, and checks live preconditions. Only then can effects be admitted. No implicit START by submit. Execution is still the one-publication v1 Pack (not DW9.2B.5 adaptive), and is limited to a reviewed draft, never a merge. The CI can execute candidate code. Separate operator authorization and safe CI setup remain essential.

These are two explicit operator approvals of different objects, plan and session, not separate runtime state machines. Plan files are local request artifacts, not Work authority. Canonical Work identity and lifecycle are still owned by the existing Gen2 store. No existing source or historical session is migrated. `plan`/`submit` share the same profile validation logic, and the old registry start route and exact session schema are reused unchanged.

## Commands

Set `PYTHONPATH` to repository root + `src` + existing CWA `src` for live GET reads. The following are module arguments, not shell scripts to execute arbitrary user input:

- `python -B -m tools.dw92c_admission_v1 catalog`
- `python -B -m tools.dw92c_admission_v1 plan --registry <registry> --request <request.json> --plan <new-plan.json>`
- Inspect the exact plan, source and workflow. Copy `plan_sha256` from the preview only after review.
- `python -B -m tools.dw92c_admission_v1 submit --registry <registry> --plan <plan.json> --plan-sha256 <exact-plan-digest>`
- `python -B -m tools.dw92c_registry_v1 status --registry <registry> --work <work-id>`
- Separately, if authorized: `python -B -m tools.dw92c_registry_v1 start --registry <registry> --work <work-id> --session-sha256 <exact-session-digest>` followed by the existing exact START challenge.

Request shape (illustrative; replace all values with operator-selected real ones):

```json
{
  "schema": "codexia.dw92c.development-request.v1",
  "pack": "reviewed-draft",
  "purpose": "Correct the selected module against the pinned independent tests.",
  "repository": "example/project",
  "paths": ["src/module.py", "tests/test_module.py"],
  "edit_paths": ["src/module.py"],
  "execution": {
    "workflow_id": 17,
    "actor": "owner",
    "jobs": [["verify", ["Checkout exact source", "Run tests"]]],
    "criteria": ["Implement the specified behavior; independent tests unchanged and successful."],
    "base_ref": "main",
    "polls": 40
  },
  "max_rounds": 2,
  "chats": {
    "worker": "00000000-0000-4000-8000-000000000001",
    "controller": "00000000-0000-4000-8000-000000000002"
  },
  "transport": {
    "supervisor_file": "W:\\dev\\codexia-supervisor-lab-v164\\chat_turn_supervisor.py",
    "auth_file": "W:\\dev\\chatgpt-web-adapter\\auth_data.json"
  }
}
```

Fresh chats must have the exact latest assistant marker `CODEXIA_DW92B_DEVELOPMENT_WORKER_READY` and `CODEXIA_DW92B_DEVELOPMENT_CONTROLLER_READY` respectively. A previously registered chat cannot be reused, even for a completed Work. The program never sends the ready-marker prompt itself. `workflow_id`, actor, exact job/step names and criteria remain operator-supplied; workflow selection and safety review are not automated. Only reviewed-draft is admitted here. `native-smoke` remains accessible via existing session registration. Adaptive and research are excluded.

## Recovery and limitations

Existing registry owner lock serializes the check and local creation; registry registration takes the same lock separately. There is deliberately no transaction across the WorkStore/session/registry. A crash or registration collision in the gap can leave a local **ungranted** root; do not repeat submit. Inspect the existing root and use the original exact-session `register` if appropriate. An incomplete root must be inspected manually, not erased or silently recreated. Direct CLIs and other privileged local processes are outside this registry's lock. A concurrent external base change after revalidation cannot be excluded; existing START/Host checks remain decisive. The digest is a local integrity binding, not an identity signature or an ACL against a privileged local attacker. No protection against all malicious candidate code or all secrets. No live calls were made in development; the actual user-controlled live admission will need its own acceptance. Plan is a local JSON document and is not a durable request queue. No unattended progress, attention answer, multi-Work concurrent execution or federation.

## Evidence

21 new tests pass on Linux using real registry and Gen2; all external adapters are simulated. Includes CLI plan/submit/registry start routing, hash and expiry checks including expiry during revalidation, changed head/workflow/blob/anchor, bad markers and Supervisor, schema/path rejection, chat collisions, ungranted interrupted registration, tamper detection and registry binding. The end-to-end test uses the actual GhApi class with a simulated subprocess, fake cognition and real canonical executor, reaching Completion without altering the accepted v1 Host. Initially the test tried to inject the wrong API class into a live-mode session and was blocked correctly; test adjusted rather than relaxing Host. Full Windows targeted acceptance pending. No model sends, remote writes, remote dispatches in implementation/tests.

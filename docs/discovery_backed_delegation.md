# Discovery-backed delegation (P1b)

For a configured installed runtime, the new entry point accepts a repository and goal:

    codexia runtime delegate --registry <registry> --repository owner/repo --auth-file <auth.json> "Correct src/math.py"

No project JSON or chat IDs are needed in the supported case. Discovery reads
the current public main tree and chooses an exact named Python target and its
conventionally named independent test files. It reads current workflow
metadata and a successful same-repository first-attempt pull-request run with
the same workflow blob. All selected jobs/steps are observed, not invented.
It selects adaptive development 2.1.0 and pins the exact basis with existing
Admission. It never writes to GitHub during discovery. The existing single
START covers the existing bounded Work. Repeat uses saved discovery and Work.

This is a narrow deterministic convenience feature, not semantic understanding
of a project. It does not infer arbitrary intent, evaluate test quality, prove
a workflow will run again, or guarantee future CI success. An ambiguous source,
unrecognized tests, conflicting workflows, unsupported repo or changed basis
stops before candidate execution. Existing explicit profiles remain available.
Filename filtering is not a confidentiality boundary. Only use repositories
whose contents you are allowed to send to the configured model provider and
whose CI code is trusted to run. No tests/CI edits are authorized.

Future work: durable model-assisted repository exploration, generalized
development scope, project continuity and standing delegation. Household Supply
Planner has not been delegated or modified.

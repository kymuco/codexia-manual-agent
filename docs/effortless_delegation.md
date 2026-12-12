# P1a — delegate a bounded development Work

The new high-level command uses an existing configured installation and a
reusable project profile. Take an existing native development request,
remove `purpose` and `chats`, and save it once as project.json. The profile
still specifies the selected files, independent CI, acceptance criteria and
CWA auth-file path. This is a transitional configuration surface, not the
final natural-language discovery experience.

    codexia runtime delegate --registry <registry> --profile project.json "Correct the validation logic"

The command prepares chats, shows the actual Work scope, accepts a single
START (no digest copying), creates and arms the existing Gen2 Work, then
drives only that Work until it reaches a meaningful stop. It does not run a
permanent service or continue unrelated Work. Use the same exact request to
observe or continue an already registered Work; no automatic new Work on
repeat. Use --attempt <label> only when intentionally requesting distinct work
with the same goal and scope. A changed profile or goal constitutes a new
request. Do not use this to bypass a pending unknown outcome.

An interrupted bootstrap, incomplete registration, interrupted arm, changed
basis, or expired plan remains fenced; the existing low-level inspection and
reconciliation operations are retained. P1a does not automatically recover
every failure, reuse chats between Work, generalize edit scope, or discover
the project. It does not authorize Household Supply Planner modifications.

A saved canonical completion is not proof of a settled final host slice. The
summary preserves the real Work state and exposes `stop_reason` when host
history needs reconciliation. It performs no replay or recovery write.

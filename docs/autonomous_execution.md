# Autonomous Execution

The experimental workspace can now use a model-selected test command between
any editing steps. The operator optionally supplies a trusted, already local
Linux Python container image by its immutable ID. No pull or installation is
performed. The ordinary v8 workspace remains non-executing and old v1-v8
records retain their original contracts.

    codexia runtime workspace --registry REG --repository owner/repo --auth-file AUTH --runner-image sha256:IMAGE_ID "goal"

The image must have Python, the requested test runner and any dependencies
already available. Docker must be installed and its current daemon/context
trusted by the operator. Use only an image without embedded secrets or
declared volumes. The adapter uses a Linux non-root user, network none,
read-only root, dropped capabilities, no-new-privileges, memory/CPU/PID
limits, bounded tmpfs, no host mounts, no shell and no auto-pull. These are
configured isolation controls, not proof of a hardened sandbox. A separate
Runplane sandbox provider could later implement the same execution boundary;
the existing Runplane process contract is not a sandbox.

The model chooses unittest or pytest, target directory/file, and baseline
or candidate. The adapter constructs a bounded read projection of the
pinned repository and exact overlay (8MiB raw); excluded paths and unreadable
files are reported with count, sample and digest. This is not necessarily
a complete project checkout. No model-selected executable, image, network,
dependencies, arbitrary arguments or host path. The host captures a bounded
output prefix and actual process exit, and records the snapshot identity.
An exit of zero is not proof that meaningful tests were collected or that
the objective is met. Candidate-authored tests and stdout remain untrusted.
Independent baseline comparison, review and CI are still needed.

Each test action has a sealed intent, exclusive claim before container
launch and exact outcome. Replay of a saved outcome does not run the
container again. Interrupted/unknown runs stay fenced even after attempted
cleanup. Results report the latest test observation associated with the
exact final candidate, never a stale pass after a later edit. The candidate
manifest retains its non-authorizing semantics; test_process_completed
indicates that a process returned, not that independent tests passed.
No GitHub publication, merge, Work completion or native test claim.
The installed Windows/Docker/CWA combination needs live acceptance.

CI includes an opt-in real Docker smoke with a trusted synthetic unittest:
baseline must fail and the changed candidate must pass under UID 65534.
The CI job explicitly pulls an official Python fixture image and records its
local ID. This is separate from the installed product's no-pull contract.

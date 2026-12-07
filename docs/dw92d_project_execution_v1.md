# General Project Execution v1 (DW9.2D.3b)

New local-project-live Work Pack: same canonical WorkStore, Persistent Cognition,
Native CWA transport, registry, authority and Host. No GitHub publication, no
mutation of original checkout, no automatic execution of model-proposed commands.

## Operator flow

1. `python -B -m tools.dw92d_project_execution_v1 discover --repository-path W:\dev\player-intelligence`
   inspects a local Git checkout's HEAD. No model sends or containers.
2. Register a reviewed JSON project specification once with `register --registry
   <registry> --spec <file>`; pin a trusted existing local Docker Linux image by
   its exact `sha256:<64 hex>` ID, with all dependencies already installed.
3. `preflight --registry <registry> --project <name>` checks the repository and
   local image without executing candidate code. No pull, build or install.
4. `launch --registry <registry> --project <name> --purpose <goal> --worker
   <fresh chat URL> --controller <fresh chat URL>` prepares the immutable Work
   and asks for a single exact START. A declined START creates no execution grant.
   A pre-existing approval-required Work can be armed through the common Host
   with the session hash and explicit operator approval; do not recreate it.
5. `status --registry <registry> --project <name>` returns matching Work history.
   Use common Host status, tick, reconcile and Workspace for work observation.
   Never rerun an unknown execution outcome. Original repository is unchanged.

## Specification

Schema `codexia.dw92d.local-project-spec.v1`. Fields: project (name),
repository_path and auth_file (absolute, auth outside repository), source_patterns
and edit_patterns (case-sensitive tracked-path glob lists), allow_model_source=true,
allow_candidate_execution=true, budget (existing sends/dispatches/steps/cycles/repairs;
steps=dispatches), lifetime_seconds, recipe (image, argv, timeout_seconds,
memory_mb, cpus, max_tree_bytes). Recipe is operator supplied; argv[0] is entrypoint.
Example recipe for an already prepared compatible Python image: argv =
`["python", "-B", "-m", "pytest", "-p", "no:cacheprovider", "tests"]`.
This is an example, not a claim that such an image exists or that PI passes it.
For PI use Python >=3.12 and its declared installed dependencies, plus a suitable
PYTHONPATH/package installation arrangement inside the image.

## Semantics and limitations

List/search/read pages refer only to immutable Git blobs. Model may propose exact
replacement fragments in existing files, using prior read evidence. All tests
run from a fresh candidate based on the pinned original commit, so each new
proposal must include all desired edits. Candidate and receipt remain under the
Work root in `project-attempt-<need_id>`. Failed tests allow repair; unknown
execution is not a failed test and never authorizes replay. Completion verifies
exact candidate bytes and recipe receipt, not correctness beyond that recipe.
No automatic publication, creation/deletion/rename of files, or multi-work
semantic memory yet. Project profile and history persist. Context projection is
bounded; older observations remain in canonical history. Budgets are finite.

Docker is an optional additional local backend; other Packs remain unchanged.
Candidate execution requires local Linux Docker, existing pinned trusted image,
no network, read-only root and source, nonroot UID, dropped capabilities, bounded
CPU/memory/PIDs, scratch /tmp, and no host home/credential mount. This is defense
in depth, not a security proof. The whole committed Git tree is mounted inside
the container; test output may disclose any tracked content to the model.
Direct reads exclude known credential filenames but do not guarantee DLP. Inspect
committed secrets and approve the whole tree for execution and logs for model use.
Untracked/dirty files are excluded. No host sandbox fallback. Symlinks, submodules,
unsafe paths, archive transformations are rejected. Output retains last 16 KB,
full byte count and full-stream digest; full raw logs may not be retained.
Timeout cleanup is best effort; remote effects are not assumed absent.

Tests: fixture-only native transport and local real Git; trusted synthetic unittest
runs outside Docker in the fixture port. Docker CLI argument contract tested;
real Docker and CWA live integration for this Pack are not yet accepted.

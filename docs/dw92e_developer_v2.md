# DW9.2E.1 — Universal Developer preview

Gen2, historical session v1, profile records, and the CWA transport remain unchanged. A versioned v2 policy and host compose the existing WorkStore, registry, common host, transport and pinned Docker runner. The v2 policy/session/host are initially versioned copies rather than a common abstraction; future consolidation should preserve exact old binding identities. Registry and host select the session schema. No live model send, GitHub mutation, or Docker run is performed by installation.

## Operator workflow (Windows)

From the primary installation, use `./codexia.ps1` or `python -B -m tools.dw92e_developer_v1` with the established environment and PYTHONPATH. The CLI actions are:

- `init --path W:\dev\hackathon-app --title "Hackathon app"`: creates a fresh local Git repo with one README and initial commit. Refuses existing paths. No remote.
- `configure --project hackathon --path W:\dev\hackathon-app --recipe <local image-recipe.json> --allow-source-and-execution`: registers an explicit one-time project policy. Alternatively `--image sha256:<local pinned image id> --test python -B -m pytest -q -p no:cacheprovider tests` (test must be last). The default recipe is pytest against tests. Use a suitable approved image, not an arbitrary downloaded image. Default auth file is W:\dev\chatgpt-web-adapter\auth_data.json; use --auth-file for another local file. A recipe describes one fixed verification command; it is not arbitrary model-controlled shell access.
- `projects`: show registered local project names; `status [--work <UUID>]`: inspect registry.
- `run --project hackathon --purpose "..." --worker <fresh chat URL> --controller <fresh chat URL> --output W:\dev\hackathon-result`: prepares work on HEAD unless --commit supplied, requires one exact START confirmation, runs common host slices, exports on completion. If output omitted use `deliver --work <UUID> --path W:\dev\hackathon-result` later. A fresh worker chat must answer only CODEXIA_DW92B_DEVELOPMENT_WORKER_READY and controller CODEXIA_DW92B_DEVELOPMENT_CONTROLLER_READY. If stopped with unknown effect, do not repeat work or launch another blindly; inspect registry and common host recovery.

Configuration permits all eligible tracked text paths; the existing source-path exclusions still apply, and whole committed tree enters the isolated container. Test output can disclose private tracked content to the configured model. Review full tree for secrets. Existing project registrations can be used without re-registering; explicit START still required per Work. New project has no tests initially; ask for implementation and tests, so pytest exit 5 is not accepted as success. Network is disabled during candidate test execution. The Docker image and dependencies must be set up by the operator beforehand. Do not use the PI image for a stack whose dependencies are absent.

## Candidate operations

- Replace: `{path,before,after}`; exact unique substring, observed source required.
- Create: `{op:"create",path,text}`; no overwrite, UTF-8. Parents created implicitly.
- Delete: `{op:"delete",path,blob}`; pinned existing blob observed by model.
- Rename: `{op:"rename",path,to,blob}`; pinned observed blob, destination absent. No case-only renames, path aliasing, overwrite, path escape, symlinks or submodules. Changes are a complete proposal against the original base, not incremental edits to the previous attempt.

A shared deterministic compiler constructs the expected blob manifest and supplies host replay verification. It checks scopes, collisions, size and source identity. Delivery accepts only the TEST bound to canonical SEAL of completed revoked Work; verifies disk receipt, checkpoints, candidate tree, and independently applies a full-index Git patch in a temporary bare Git repository. Original object store is used as an alternate for reads only. Result is a new directory with `source/`, `changes.patch`, and `receipt.json` written last. A patch can be inspected with `git apply --stat`, checked with `git apply --check`, and applied by a human to an appropriate clean checkout of the pinned base. No auto commit/push/PR/merge. Receipt binds exact source, tree, patch hash and successful test. On Windows byte identity is checked, but filesystem executable bits are not meaningful; Git patch still preserves pinned Git modes. An interrupted export leaves an incomplete new folder without final receipt; use a fresh destination after checking evidence. Do not treat a partial directory as delivered.

## Boundaries and status

The underlying 32 KB proposal limit and Work budget (max 20 cycles, including reads, and 20 dispatches) remain. Images are pinned, no network and no host-home mount; Docker isolation is not a complete security guarantee. Automatic fresh chat creation, persistent OS service, remote mobile writes, multiple concurrent Works, automatic application to branch/commit/PR and multi-work project continuation remain open. This preview is not the final hackathon-ready product. Existing v1 sessions remain readable and executable through their original policy. New local tests use real Git, real synthetic unittest, fake model and runner; Windows and live CWA plus v2 Docker path require live acceptance.

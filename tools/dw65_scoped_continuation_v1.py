"""DW6.5: new exact-file continuation grant from a blocked DW6.4.1 stage.

First increment: a new, sealed epoch under goal_continuity/dw65_scoped.
It retains the terminal parent state untouched, reuses the already verified
Worker/Controller message identities and CI receipt, and permits exactly one
new documentation file in docs/reports/. No model send or GitHub mutation
occurs during inspect/authorize; drive is a separate explicit action.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Callable

from tools import dw6_goal_continuity_v1 as parent
from tools import dw65_scoped_runtime_v1 as runtime

EXPECTED_SOURCE_PR = 65
EXPECTED_SOURCE_STATE_SHA = "fb483eabdec863ca1e9cd1139ffbe836fef020fe3396b1b64a40156a7a37cb08"
EXPECTED_SOURCE_HEAD = "fc4823b96e3c8c065952485a5765a01a67ce3001"
EXPECTED_SOURCE_WORKER = "dfeaad04-cf65-4edd-b646-50eef6ac0639"
EXPECTED_SOURCE_CONTROLLER = "33bee043-8eff-4ca7-a088-4fab42690e18"
EXPECTED_SOURCE_GRANT = "f5df4368463129bf5f6afd8b956f9f3c7b34db05ffea5875eb335a746b77f234"
TARGET_PATH = "docs/reports/tdnr01_stage4c_execution_review.md"

class ScopeStop(RuntimeError):
    """Denial without any authority to retry or mutate."""


def _parent_state(directory: Path) -> dict:
    s = parent._read(directory)
    if (s.get("state_sha256") != EXPECTED_SOURCE_STATE_SHA
            or s.get("grant_sha256") != EXPECTED_SOURCE_GRANT
            or s.get("phase") != "blocked"
            or s.get("mode") != "stage"
            or s.get("reason") != "NEXT_STAGE_FILE_POLICY:PATH_OUTSIDE_ALLOWLIST"
            or s.get("active_pr_number") != EXPECTED_SOURCE_PR
            or s.get("active_head_sha") != EXPECTED_SOURCE_HEAD
            or s.get("last_worker_id") != EXPECTED_SOURCE_WORKER
            or s.get("expected_controller_id") != EXPECTED_SOURCE_CONTROLLER
            or s.get("ci_evidence", {}).get("status") != "CI_PASSED"
            or s.get("ci_evidence", {}).get("head_sha") != EXPECTED_SOURCE_HEAD
            or s.get("pending_plan_sha256") is not None
            or s.get("drafts_created") != 2 or s.get("repairs_on_pr") != 1
            or s.get("worker_turns") != 8
            or not s.get("history")
            or s["history"][-1].get("kind") != "stage_declared_complete"
            or s["history"][-1].get("pr_number") != EXPECTED_SOURCE_PR
            or s["history"][-1].get("head_sha") != EXPECTED_SOURCE_HEAD):
        raise ScopeStop("EXPECTED_TERMINAL_STAGE4C_FRONTIER_CHANGED_NO_EFFECT")
    return s


def _proof(*, directory: Path, registry_path: Path, store_path: Path,
           auth_file: Path, api=None, runtime_factory=None) -> tuple[dict, str, dict]:
    if runtime._path(directory).exists():
        raise ScopeStop("SCOPED_CONTINUATION_ALREADY_EXISTS_NO_REPLACE")
    s = _parent_state(directory)
    if api is None:
        api = parent.gate.GhApi()
    ci = parent._ci(s, directory, api)
    if (ci.get("status") != "CI_PASSED"
            or parent.a._canonical(ci) != parent.a._canonical(s["ci_evidence"])):
        raise ScopeStop("CURRENT_SOURCE_CI_CHANGED_NO_EFFECT")
    if runtime_factory is None:
        runtime_factory = parent._runtime
    registry, client, probe = runtime_factory(registry_path, auth_file)
    binding = registry.require_ready(s["grant"]["project"])
    if (binding.repo != s["grant"]["repo"]
            or binding.worker_conversation != s["grant"]["worker_conversation"]):
        raise ScopeStop("SOURCE_PROJECT_BINDING_CHANGED")
    observed = probe(project=binding.project, registry=registry, client=client,
                     store_path=str(store_path))
    if (observed.get("next_action") != "idle"
            or observed.get("work_id") is not None
            or observed.get("controller_phase") != "ready"
            or observed.get("worker_message_id") != s["last_worker_id"]
            or observed.get("controller_message_id") != s["expected_controller_id"]):
        raise ScopeStop("LIVE_CHAT_NOT_IDLE_AFTER_VERIFIED_CONTROLLER")
    from tools.dw_codexia_controller_command_v1 import _latest
    worker = _latest(client, binding.worker_conversation)
    controller = _latest(client, binding.controller_conversation)
    if (worker.message_id != s["last_worker_id"]
            or controller.message_id != s["expected_controller_id"]):
        raise ScopeStop("SOURCE_CANONICAL_CHAT_IDS_CHANGED")
    if worker.role != "assistant" or controller.role != "assistant":
        raise ScopeStop("SOURCE_REPLY_ROLE_UNVERIFIED")
    try:
        proposal = parent.gate._message_json(worker.text)
        files = parent.gate._bounded_files(proposal, None, ("docs/reports/",))
    except parent.gate.GateStop as exc:
        raise ScopeStop("STAGE4C_PROPOSAL_UNSAFE_OR_UNREADABLE") from exc
    if (proposal.get("base_sha") != s["active_head_sha"]
            or proposal.get("title") != "TDNR-01 Stage 4C: Frozen Execution and Independent Review Protocol"
            or len(files) != 1 or files[0]["path"] != TARGET_PATH
            or any(entry["path"].startswith(tuple(s["grant"]["allowed_prefixes"]))
                   for entry in files)):
        raise ScopeStop("STAGE4C_EXACT_PROPOSAL_OR_SCOPE_CHANGED")
    facts = {"schema": "codexia.dw65.scoped-continuation.proof.v1",
             "source_state_sha256": s["state_sha256"],
             "source_grant_sha256": s["grant_sha256"],
             "source_head_sha": s["active_head_sha"],
             "source_pr_number": s["active_pr_number"],
             "source_worker_id": worker.message_id,
             "source_worker_text_sha256": parent.a._sha(worker.text),
             "source_controller_id": controller.message_id,
             "source_controller_text_sha256": parent.a._sha(controller.text),
             "file_sha256": files[0]["sha256"],
             "allowed_paths": [TARGET_PATH],
             "ci_evidence_sha256": parent.a._sha(parent.a._canonical(ci))}
    digest = parent.a._sha(parent.a._canonical(facts))
    return s, digest, facts


def inspect(*, directory: Path, registry_path: Path, store_path: Path,
            auth_file: Path, api=None, runtime_factory=None) -> dict:
    s, digest, _ = _proof(directory=directory, registry_path=registry_path,
                          store_path=store_path, auth_file=auth_file,
                          api=api, runtime_factory=runtime_factory)
    return {"status": "STAGE4C_SCOPED_CONTINUATION_READY_NO_SEND",
            "proof_sha256": digest, "from_state_sha256": s["state_sha256"],
            "pr_number": s["active_pr_number"], "head_sha": s["active_head_sha"],
            "allowed_paths": [TARGET_PATH], "new_epoch_state": str(runtime._path(directory)),
            "model_sends": 0, "github_writes": 0, "state_writes": 0}


def authorize(*, directory: Path, registry_path: Path, store_path: Path,
              auth_file: Path, hours: int = 24, api=None, runtime_factory=None,
              confirm: Callable[[str], str] = input) -> dict:
    if type(hours) is not int or not 1 <= hours <= 48:
        raise ScopeStop("EXPIRY_HOURS_INVALID")
    with parent.a._lock(directory):
        s, digest, facts = _proof(directory=directory, registry_path=registry_path,
                                  store_path=store_path, auth_file=auth_file,
                                  api=api, runtime_factory=runtime_factory)
        now = int(time.time())
        grant = {"project": s["grant"]["project"], "repo": s["grant"]["repo"],
                 "worker_conversation": s["grant"]["worker_conversation"],
                 "program_goal": s["grant"]["program_goal"],
                 "source_parent_state_sha256": s["state_sha256"],
                 "source_parent_grant_sha256": s["grant_sha256"],
                 "source_worker_message_id": facts["source_worker_id"],
                 "source_worker_text_sha256": facts["source_worker_text_sha256"],
                 "source_controller_message_id": facts["source_controller_id"],
                 "source_controller_text_sha256": facts["source_controller_text_sha256"],
                 "source_proof_sha256": digest,
                 "allowed_prefixes": ["docs/reports/"],
                 "allowed_paths": [TARGET_PATH],
                 "max_drafts": 1, "max_repairs_per_pr": 1, "max_worker_turns": 2,
                 "created_unix": now, "expires_unix": now + hours*3600,
                 "policy": "exact-file-only;no-merge;no-shell;new-epoch;ci-gated"}
        grant_sha = parent.a._sha(parent.a._canonical(grant))
        print(parent.a._canonical({"action": "AUTHORIZE_SCOPED_STAGE4C_EPOCH",
                                   "proof_sha256": digest, "grant_sha256": grant_sha,
                                   "new_grant": grant,
                                   "model_sends": 0, "github_writes": 0,
                                   "local_state_writes": 1}), flush=True)
        if confirm(f"Type SCOPE {digest[:12]}: ").strip() != f"SCOPE {digest[:12]}":
            raise ScopeStop("SCOPED_AUTHORIZATION_DECLINED_NO_WRITE")
        s2, digest2, facts2 = _proof(directory=directory, registry_path=registry_path,
                                     store_path=store_path, auth_file=auth_file,
                                     api=api, runtime_factory=runtime_factory)
        if (digest2 != digest or facts2 != facts or s2["state_sha256"] != s["state_sha256"]):
            raise ScopeStop("SCOPED_AUTHORIZATION_PROOF_CHANGED_NO_WRITE")
        state = {"schema": runtime.SCHEMA, "grant": grant,
                 "grant_sha256": grant_sha,
                 "phase": "prepare", "reason": None,
                 "active_plan_sha256": s["active_plan_sha256"],
                 "active_pr_number": s["active_pr_number"],
                 "active_head_sha": s["active_head_sha"],
                 "active_branch": s["active_branch"],
                 "base_branch": s["base_branch"],
                 "expected_worker_id": s["last_worker_id"],
                 "last_worker_id": s["last_worker_id"],
                 "expected_controller_id": s["expected_controller_id"],
                 "worker_turns": 0, "drafts_created": 0, "repairs_on_pr": 0,
                 "stage_nudges": 0, "next_stage_hint": None,
                 "history": [{"kind": "scoped_epoch_origin",
                              "source_parent_state_sha256": s["state_sha256"],
                              "source_pr_number": s["active_pr_number"],
                              "source_head_sha": s["active_head_sha"],
                              "proof_sha256": digest}],
                 "ci_evidence": s["ci_evidence"],
                 "mode": "stage", "pending_plan_sha256": None}
        parent.a._atomic_new(runtime._path(directory), runtime._seal(state))
        return {"status": "STAGE4C_SCOPED_EPOCH_AUTHORIZED_NOT_RUNNING",
                "grant_sha256": grant_sha, "proof_sha256": digest,
                "next_phase": "prepare", "allowed_paths": [TARGET_PATH],
                "model_sends": 0, "github_writes": 0, "state_writes": 1}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("inspect", "authorize", "status"))
    p.add_argument("--state-dir", type=Path, required=True)
    p.add_argument("--registry", type=Path)
    p.add_argument("--store", type=Path)
    p.add_argument("--auth-file", type=Path)
    p.add_argument("--expires-hours", type=int, default=24)
    args = p.parse_args(argv)
    try:
        if args.action == "status":
            value = runtime._read(args.state_dir)
        else:
            if not all((args.registry, args.store, args.auth_file)):
                p.error("inspect/authorize need --registry, --store, --auth-file")
            params = {"directory": args.state_dir, "registry_path": args.registry,
                      "store_path": args.store, "auth_file": args.auth_file}
            value = inspect(**params) if args.action == "inspect" else authorize(
                **params, hours=args.expires_hours)
        print(json.dumps(value, ensure_ascii=False, indent=2), flush=True)
        return 0
    except (KeyboardInterrupt, EOFError):
        print("SCOPED_CONTINUATION_INTERRUPTED; INSPECT_BEFORE_RETRY", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"DW6.5 SCOPED STOPPED ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

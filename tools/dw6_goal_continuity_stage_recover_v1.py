"""Exact one-time recovery of the DW6.4.1 Stage 4A structured-claim incident.

Only the specific terminal INVALID_STAGE_COMPLETION_CLAIM frontier may be
reconciled. No CWA sends, Github writes, grant reset or journal deletion.
The user must explicitly authorize the single local state transition.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from tools import dw6_goal_continuity_v1 as u

GRANT = "f5df4368463129bf5f6afd8b956f9f3c7b34db05ffea5875eb335a746b77f234"
STATE = "1da6e9990257017222c2402e019ee724115f574dcb454248af8e74c5718729ac"
WORKER_ID = "00a5e967-0f2d-46d7-8eb6-e6834a27d7f1"
WORKER_SHA = "dd04027c728e924468c63a953b224bde43560718480b6fa43597092cf783d112"
CONTROLLER_ID = "8cbc51f2-b168-4999-90d4-549ec63f4320"
CONTROLLER_SHA = "3385d69584f13b8558951b4c20d92f0aefa5c3343c9b91037a6c6d84a8bd5107"
HEAD = "48aa695b4f4cb68f080727fc2c02db2314a932a3"
BRANCH = "codexia/adaptive-reservoir-3f48a5bd5215"
PLAN = "3f48a5bd5215ef7ff2d2bf510273737f22aef65628f9aabace99712019150009"
STAGE_ID = "TDNR-01 Stage 4A"
STAGE_TITLE = "Reproducible Experiment Runner and Evidence Manifest"


def _proof(*, directory: Path, registry_path: Path, store_path: Path,
           auth_file: Path, api=None, runtime_factory=None) -> tuple[dict, str, dict]:
    s = u._read(directory)
    g = s["grant"]
    if (s["state_sha256"] != STATE or s["grant_sha256"] != GRANT
            or s["phase"] != "blocked"
            or s.get("reason") != "INVALID_STAGE_COMPLETION_CLAIM"
            or s["mode"] != "stage" or s.get("worker_turns") != 1
            or s.get("drafts_created") != 0 or s.get("repairs_on_pr") != 0
            or s.get("stage_nudges") != 0 or s.get("next_stage_hint") is not None
            or s.get("pending_plan_sha256") is not None or s.get("history") != []
            or s["active_pr_number"] != 63 or s["active_head_sha"] != HEAD
            or s["active_branch"] != BRANCH or s["active_plan_sha256"] != PLAN
            or s.get("last_worker_id") != WORKER_ID
            or s.get("expected_worker_id") != g["initial_worker_message_id"]
            or s.get("expected_controller_id") != CONTROLLER_ID
            or g["initial_pr_number"] != 63 or g["initial_head_sha"] != HEAD
            or g["initial_controller_message_id"] != "c2d2db2c-f53d-4e9f-ad0e-e0eb567922e6"
            or g["repo"] != "kymuco/adaptive-reservoir"
            or g["project"] != "adaptive-reservoir"):
        raise u.UnifiedStop("EXACT_BLOCKED_FRONTIER_CHANGED_NO_RECOVERY")
    if time.time() >= g["expires_unix"]:
        raise u.UnifiedStop("CONTINUITY_GRANT_EXPIRED_NO_RECOVERY")
    if s["ci_evidence"]["status"] != "CI_PASSED":
        raise u.UnifiedStop("SOURCE_CI_NOT_PASSED")
    if api is None:
        api = u.gate.GhApi()
    ci = u._ci(s, directory, api)
    if u.a._canonical(ci) != u.a._canonical(s["ci_evidence"]):
        raise u.UnifiedStop("CI_RECEIPT_CHANGED_NO_RECOVERY")
    if runtime_factory is None:
        runtime_factory = u._runtime
    registry, client, probe = runtime_factory(registry_path, auth_file)
    observed = probe(project=g["project"], registry=registry, client=client,
                     store_path=str(store_path))
    if (observed.get("next_action") != "idle" or observed.get("work_id") is not None
            or observed.get("controller_phase") != "ready"
            or observed.get("worker_message_id") != WORKER_ID
            or observed.get("controller_message_id") != CONTROLLER_ID):
        raise u.UnifiedStop("CHAT_FRONTIER_CHANGED_NO_RECOVERY")
    binding = registry.require_ready(g["project"])
    if (binding.repo != g["repo"] or
            binding.worker_conversation != g["worker_conversation"]):
        raise u.UnifiedStop("PROJECT_BINDING_CHANGED_NO_RECOVERY")
    from tools.dw_codexia_controller_command_v1 import _latest
    worker = _latest(client, binding.worker_conversation)
    controller = _latest(client, binding.controller_conversation)
    if (worker.message_id != WORKER_ID or controller.message_id != CONTROLLER_ID
            or u.a._sha(worker.text) != WORKER_SHA
            or u.a._sha(controller.text) != CONTROLLER_SHA):
        raise u.UnifiedStop("CANONICAL_MESSAGES_CHANGED_NO_RECOVERY")
    try:
        proposal = u.gate._message_json(worker.text)
        claim = u._stage_completion_claim(proposal)
    except (u.gate.GateStop, u.UnifiedStop) as exc:
        raise u.UnifiedStop("STAGE_CLAIM_NOT_VALIDATED_NO_RECOVERY") from exc
    raw = proposal.get("next_stage")
    if (claim["kind"] != "stage_complete" or type(raw) is not dict or
            raw.get("id") != STAGE_ID or raw.get("title") != STAGE_TITLE or
            claim["hint"] != f"{STAGE_ID}: {STAGE_TITLE}"):
        raise u.UnifiedStop("EXACT_STAGE_4A_CLAIM_CHANGED_NO_RECOVERY")
    proof = u.a._sha(u.a._canonical({
        "schema": "codexia.dw6.goal-continuity.stage-claim-recovery.v1",
        "state_sha256": s["state_sha256"], "grant_sha256": s["grant_sha256"],
        "worker_id": WORKER_ID, "worker_sha256": WORKER_SHA,
        "controller_id": CONTROLLER_ID, "controller_sha256": CONTROLLER_SHA,
        "ci_sha256": u.a._sha(u.a._canonical(ci)),
        "stage_claim_sha256": claim["claim_sha256"],
        "next_stage_hint": claim["hint"]}))
    return s, proof, claim


def inspect(*, directory: Path, registry_path: Path, store_path: Path,
            auth_file: Path, api=None, runtime_factory=None) -> dict:
    _, proof, claim = _proof(directory=directory, registry_path=registry_path,
                             store_path=store_path, auth_file=auth_file, api=api,
                             runtime_factory=runtime_factory)
    return {"status": "EXACT_STAGE_4A_RECOVERABLE_NO_SEND",
            "proof_sha256": proof, "stage": claim["hint"],
            "worker_sends": 0, "github_writes": 0, "state_writes": 0}


def recover(*, directory: Path, registry_path: Path, store_path: Path,
            auth_file: Path, api=None, runtime_factory=None, confirm=input) -> dict:
    # Share DW6.3/3.1/4/4.1 project-level driver lock.
    with u.a._lock(directory):
        s, proof, claim = _proof(directory=directory, registry_path=registry_path,
                                 store_path=store_path, auth_file=auth_file, api=api,
                                 runtime_factory=runtime_factory)
        print(u.a._canonical({"action": "RECOVER_EXACT_STAGE_4A_CLAIM",
              "scope": {"from_state_sha256": STATE, "grant_sha256": GRANT,
                        "worker_message_id": WORKER_ID, "controller_message_id": CONTROLLER_ID,
                        "to_phase": "worker_resume", "stage": claim["hint"],
                        "worker_sends": 0, "github_writes": 0},
              "proof_sha256": proof}), flush=True)
        if confirm(f"Type RECOVER {proof[:12]}: ").strip() != f"RECOVER {proof[:12]}":
            raise u.UnifiedStop("STAGE_RECOVERY_DECLINED_NO_WRITE")
        # Important: repeat all live checks after human input, before local mutation.
        s2, proof2, claim2 = _proof(directory=directory, registry_path=registry_path,
                                    store_path=store_path, auth_file=auth_file, api=api,
                                    runtime_factory=runtime_factory)
        if proof2 != proof or s2["state_sha256"] != s["state_sha256"]:
            raise u.UnifiedStop("RECOVERY_PROOF_CHANGED_NO_WRITE")
        history = s["history"] + [{
            "kind": "stage_declared_complete", "pr_number": 63,
            "head_sha": HEAD, "worker_message_id": WORKER_ID,
            "reason_sha256": u.a._sha(claim2["reason"]),
            "claim_sha256": claim2["claim_sha256"],
            "recovered_from_state_sha256": STATE,
            "recovery_proof_sha256": proof}]
        u._set(directory, s, "worker_resume", history=history,
               stage_nudges=1, next_stage_hint=claim2["hint"],
               expected_worker_id=WORKER_ID, reason=None)
        return {"status": "STAGE_4A_RECOVERED_NO_SEND",
                "next_goal_continuity_phase": "worker_resume",
                "proof_sha256": proof, "worker_sends": 0, "github_writes": 0}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("inspect", "recover"))
    p.add_argument("--state-dir", required=True, type=Path)
    p.add_argument("--registry", required=True, type=Path)
    p.add_argument("--store", required=True, type=Path)
    p.add_argument("--auth-file", required=True, type=Path)
    args = p.parse_args(argv)
    try:
        kw = dict(directory=args.state_dir, registry_path=args.registry,
                  store_path=args.store, auth_file=args.auth_file)
        result = inspect(**kw) if args.action == "inspect" else recover(**kw)
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        return 0
    except (KeyboardInterrupt, EOFError):
        print("DW6.4.1 STAGE RECOVERY INTERRUPTED; INSPECT STATE BEFORE RETRY", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"DW6.4.1 STAGE RECOVERY STOPPED ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

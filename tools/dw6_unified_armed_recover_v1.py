"""DW6.4 exact-frontier one-time repair for the 2026-11-21 armed-only stop.

This is NOT a generic send retry. It admits at most one send only when the
previous DW6.4 code is known to have stopped BEFORE calling DW6 advance,
and the existing DW6.1 grant is still EXACTLY ``armed``. A new durable claim
is created before invoking the pre-existing guarded DW6 continuation path.
Never delete or edit the durable claim to retry a failed/ambiguous effect.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable

from tools import dw6_unified_work_v1 as u

EXPECTED_GRANT = "408fbc9a65ddeb853329db7acc1facdbc063160c3cd3a575542b3af2e452c6d4"
EXPECTED_HEAD = "2640db6e5ce6e1bd5b5d6d2d925db4d9e5ccc206"
EXPECTED_WORKER = "c71bd3b9-6c95-4d4a-b0ca-68ca92f42f0e"
EXPECTED_CONTROLLER = "8b38969d-dc14-4430-8990-53f273b7910e"
EXPECTED_PR = 62
EXPECTED_PLAN = "de6ee4abdcc183b7d2c96716eef63e355d33151d61262b0ed23caf4577968be3"
CLAIM_SCHEMA = "codexia.dw6.unified-armed-incident-recovery.v1"


class ArmedRecoveryStop(RuntimeError):
    """Cannot safely prove an admissible armed-only continuation."""


def _claim_path(directory: Path) -> Path:
    return directory / "unified_work" / "armed_incident_recovery_claim.json"


def _validate_state(directory: Path) -> dict:
    state = u._read(directory)
    g = state["grant"]
    if (state["phase"] != "worker_send_admitted"
            or state["grant_sha256"] != EXPECTED_GRANT
            or g.get("project") != "adaptive-reservoir"
            or g.get("repo") != "kymuco/adaptive-reservoir"
            or g.get("worker_conversation") != "6b0011be-d220-83ed-8394-e802d22cc395"
            or state.get("active_pr_number") != EXPECTED_PR
            or state.get("active_head_sha") != EXPECTED_HEAD
            or state.get("expected_worker_id") != EXPECTED_WORKER
            or state.get("expected_controller_id") != EXPECTED_CONTROLLER
            or state.get("active_plan_sha256") != EXPECTED_PLAN
            or state.get("mode") != "stage"
            or state.get("worker_turns") != 0
            or state.get("drafts_created") != 0
            or state.get("repairs_on_pr") != 0
            or state.get("history") != []
            or state.get("pending_plan_sha256") is not None
            or not isinstance(state.get("ci_evidence"), dict)
            or state["ci_evidence"].get("status") != "CI_PASSED"):
        raise ArmedRecoveryStop("EXACT_ONE_TIME_INCIDENT_FRONTIER_NOT_MATCHED")
    if time.time() >= g["expires_unix"]:
        raise ArmedRecoveryStop("ORIGINAL_UNIFIED_GRANT_EXPIRED")
    if _claim_path(directory).exists():
        raise ArmedRecoveryStop("RECOVERY_ALREADY_CLAIMED_NO_RETRY")
    return state


def inspect(*, directory: Path, registry_path: Path, store_path: Path,
            auth_file: Path, api=None, runtime_factory=None,
            latest_fn=None, continuation_store_factory=None,
            goal_fn=None) -> dict:
    """Read-only proof. Verifies CI, the Worker+Controller messages, and DW6 arm.

    Dependency injection parameters are for isolated tests only.
    """
    state = _validate_state(directory)
    if api is None:
        api = u.gate.GhApi()
    actual_ci = u._ci(state, directory, api)
    if (actual_ci.get("status") != "CI_PASSED" or
            u.a._canonical(actual_ci) != u.a._canonical(state["ci_evidence"])):
        raise ArmedRecoveryStop("CI_EVIDENCE_CHANGED_NO_RECOVERY")

    if runtime_factory is None:
        runtime_factory = u._runtime
    registry, client, raw_probe = runtime_factory(registry_path, auth_file)
    g = state["grant"]
    observed = raw_probe(project=g["project"], registry=registry,
                         client=client, store_path=str(store_path))
    if (observed.get("next_action") != "continue_worker"
            or observed.get("worker_continuation_phase") != "armed"
            or observed.get("work_id") is not None
            or observed.get("controller_phase") != "ready"
            or observed.get("worker_advanced") is not False
            or observed.get("worker_message_id") != EXPECTED_WORKER
            or observed.get("controller_message_id") != EXPECTED_CONTROLLER):
        raise ArmedRecoveryStop("DW6_CONTINUATION_NOT_EXACTLY_ARMED")

    if latest_fn is None:
        from tools.dw_codexia_controller_command_v1 import _latest as latest_fn
    binding = registry.require_ready(g["project"])
    if (binding.project != g["project"] or binding.repo != g["repo"]
            or binding.worker_conversation != g["worker_conversation"]):
        raise ArmedRecoveryStop("PROJECT_BINDING_CHANGED")
    worker = latest_fn(client, binding.worker_conversation)
    controller = latest_fn(client, binding.controller_conversation)
    if worker.message_id != EXPECTED_WORKER or controller.message_id != EXPECTED_CONTROLLER:
        raise ArmedRecoveryStop("LIVE_WORKER_OR_CONTROLLER_ADVANCED")

    if continuation_store_factory is None:
        from tools.dw6_worker_continuation_v1 import WorkerContinuationStore
        continuation_store_factory = WorkerContinuationStore
    if goal_fn is None:
        from tools.dw6_worker_continuation_v1 import _goal as goal_fn
    record = continuation_store_factory(registry).latest(g["project"])
    if record is None:
        raise ArmedRecoveryStop("DURABLE_DW6_GRANT_MISSING")
    goal = goal_fn(u._task(state, directory))
    task_sha = u.a._sha(goal)
    if (record["project"] != g["project"]
            or record["phase"] != "armed"
            or record["controller_message_id"] != EXPECTED_CONTROLLER
            or record["worker_message_id"] != EXPECTED_WORKER
            or record["controller_sha256"] != u.a._sha(controller.text)
            or record["worker_sha256"] != u.a._sha(worker.text)
            or record["task"] != goal
            or record["task_sha256"] != task_sha
            or record["result_worker_message_id"] is not None
            or observed.get("worker_task_sha256") != task_sha):
        raise ArmedRecoveryStop("DW6_ARMED_GRANT_CONTENT_MISMATCH")

    payload = {
        "schema": CLAIM_SCHEMA,
        "grant_sha256": state["grant_sha256"],
        "unified_state_sha256": state["state_sha256"],
        "ci_sha256": u.a._sha(u.a._canonical(actual_ci)),
        "task_sha256": task_sha,
        "worker_message_id": EXPECTED_WORKER,
        "controller_message_id": EXPECTED_CONTROLLER,
        "dw6_phase": "armed",
        "recovery_precondition": "EXACT_CODE_PATH_ABORT_BEFORE_ADVANCE",
    }
    digest = u.a._sha(u.a._canonical(payload))
    return {
        "status": "EXACT_ARMED_FRONTIER_RECOVERABLE_NO_SEND",
        "proof_sha256": digest, "proof": payload,
        "worker_sends": 0, "github_writes": 0,
    }


def recover(*, directory: Path, registry_path: Path, store_path: Path,
            auth_file: Path, supervisor_file: Path, model: str, effort: str,
            confirm: Callable[[str], str] = input, api=None,
            runtime_factory=None, latest_fn=None,
            continuation_store_factory=None, goal_fn=None,
            advance_fn=None) -> dict:
    """One admitted continuation, never a generic replay or a second ARM."""
    if advance_fn is None:
        from tools.dw6_governed_work_loop_v1 import advance as advance_fn
    with u.a._lock(directory):
        def recheck():
            return inspect(directory=directory, registry_path=registry_path,
                           store_path=store_path, auth_file=auth_file, api=api,
                           runtime_factory=runtime_factory, latest_fn=latest_fn,
                           continuation_store_factory=continuation_store_factory,
                           goal_fn=goal_fn)
        result = recheck()
        digest = result["proof_sha256"]
        print(u.a._canonical({"action": "RECOVER_EXACT_DW64_ARMED_ONLY",
                              "scope": result["proof"],
                              "proof_sha256": digest}), flush=True)
        if confirm(f"Type RECOVER {digest[:12]}: ").strip() != f"RECOVER {digest[:12]}":
            raise ArmedRecoveryStop("RECOVERY_NOT_CONFIRMED_NO_SEND")
        fresh = recheck()
        if fresh["proof_sha256"] != digest:
            raise ArmedRecoveryStop("RECOVERY_PROOF_CHANGED_NO_SEND")
        # Verify the exact live advance() Python signature BEFORE claiming the
        # one-shot recovery. A TypeError after claim would otherwise permanently
        # block this incident even though no model send happened.
        try:
            u._governed_advance_kwargs(
                advance_fn, state={}, registry=None, client=None,
                store_path=str(store_path), requested="continue_worker",
                model=model, reasoning_effort=effort, reason=None,
                supervisor_file=str(supervisor_file), auth_file=str(auth_file),
            )
        except (TypeError, ValueError) as exc:
            raise ArmedRecoveryStop(
                "DW6_ADVANCE_SIGNATURE_INCOMPATIBLE_NO_SEND"
            ) from exc
        # Write-once attempt fence BEFORE the lower-level DW6 admitted send.
        # If the process dies or times out, this file forbids a second attempt.
        u.a._atomic_new(_claim_path(directory), {
            **fresh["proof"], "proof_sha256": digest,
            "recovery_phase": "send_recovery_claimed_no_replay",
        })
        if runtime_factory is None:
            runtime_factory = u._runtime
        registry, client, raw_probe = runtime_factory(registry_path, auth_file)
        observed = raw_probe(project="adaptive-reservoir", registry=registry,
                             client=client, store_path=str(store_path))
        if observed.get("next_action") != "continue_worker":
            raise ArmedRecoveryStop("CLAIMED_BUT_ARMED_FRONTIER_MOVED_NO_RETRY")
        outcome = advance_fn(**u._governed_advance_kwargs(
            advance_fn, state=observed, registry=registry, client=client,
            store_path=str(store_path), requested="continue_worker",
            model=model, reasoning_effort=effort, reason=None,
            supervisor_file=str(supervisor_file), auth_file=str(auth_file),
        ))
        if (outcome.get("status") != "WORKER_CONTINUED_READBACK_VERIFIED"
                or not isinstance(outcome.get("worker_message_id"), str)
                or not outcome["worker_message_id"]):
            raise ArmedRecoveryStop("RECOVERY_SEND_UNVERIFIED_NO_RETRY")
        state = u._read(directory)
        if (state["phase"] != "worker_send_admitted" or
                state["state_sha256"] != fresh["proof"]["unified_state_sha256"]):
            raise ArmedRecoveryStop("RECOVERY_STATE_CHANGED_AFTER_SEND_NO_RETRY")
        u._set(directory, state, "interpret", worker_turns=1,
               last_worker_id=outcome["worker_message_id"])
        return {"status": "WORKER_CONTINUED_READBACK_VERIFIED",
                "next_unified_phase": "interpret",
                "worker_message_id": outcome["worker_message_id"],
                "proof_sha256": digest, "github_writes": 0}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("inspect", "recover"))
    for option in ("state-dir", "registry", "store", "auth-file"):
        p.add_argument("--" + option, type=Path, required=True)
    p.add_argument("--supervisor-file", type=Path)
    p.add_argument("--model", default="gpt-6")
    p.add_argument("--reasoning-effort", default="high")
    args = p.parse_args(argv)
    try:
        opts = {"directory": args.state_dir, "registry_path": args.registry,
                "store_path": args.store, "auth_file": args.auth_file}
        if args.action == "inspect":
            value = inspect(**opts)
            value.pop("proof", None)
        else:
            if args.supervisor_file is None:
                p.error("recover requires --supervisor-file")
            value = recover(**opts, supervisor_file=args.supervisor_file,
                            model=args.model, effort=args.reasoning_effort)
        print(json.dumps(value, ensure_ascii=False, indent=2), flush=True)
        return 0
    except (KeyboardInterrupt, EOFError) as exc:
        print(f"DW6.4 RECOVERY INTERRUPTED ({type(exc).__name__}); NO RETRY", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"DW6.4 RECOVERY STOPPED ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""DW6.3 pilot: bounded, CI-first continuation of an existing Codexia Worker.

A single explicit human delegation covers a fixed GitHub repo/project, exact
initial DW6.2 published plan, allowed new-file directories, time/turn/PR budgets.
No local project checkout or pytest is required. GitHub Actions is the oracle.

This additive pilot deliberately stops (rather than replaying) after any
possibly-started Worker/Controller send, prepare, or GitHub publication whose
receipt is not confirmed. No merge, push to main, local shell, or file edits.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from tools import dw6_github_pr_gate_v1 as gate

VERSION = "codexia.dw6.autochat.v1"
TERMINAL_CI = frozenset(("CI_PASSED", "CI_FAILED"))
PENDING_CI = frozenset(("CI_PENDING", "CI_NOT_OBSERVED"))
STOP_PHASES = frozenset(("complete", "blocked"))
IN_FLIGHT_PHASES = frozenset((
    "worker_send_admitted", "controller_send_admitted", "prepare_admitted",
    "publish_admitted",
))


class AutochatStop(RuntimeError):
    """Operator review is required; never blind-retry an admitted effect."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _atomic_new(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(_canonical(obj))
        f.flush()
        os.fsync(f.fileno())


def _atomic_update(path: Path, obj: dict) -> None:
    tmp = path.with_name(path.name + "." + uuid4().hex + ".pending")
    try:
        _atomic_new(tmp, obj)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _state_path(directory: Path) -> Path:
    return directory / "autochat" / "state.json"


def _read_state(directory: Path) -> dict:
    try:
        state = json.loads(_state_path(directory).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AutochatStop("AUTONOMY_GRANT_MISSING_OR_INVALID") from exc
    if type(state) is not dict or state.get("schema") != VERSION:
        raise AutochatStop("AUTONOMY_STATE_SCHEMA_MISMATCH")
    grant = state.get("grant")
    if type(grant) is not dict or state.get("grant_sha256") != _sha(_canonical(grant)):
        raise AutochatStop("AUTONOMY_GRANT_TAMPERED")
    if type(state.get("history")) is not list:
        raise AutochatStop("AUTONOMY_HISTORY_INVALID")
    if state.get("phase") not in {
        "check_ci", "worker_resume", "worker_send_admitted", "interpret",
        "controller_send_admitted", "prepare", "prepare_admitted",
        "publish", "publish_admitted", "complete", "blocked",
    }:
        raise AutochatStop("AUTONOMY_PHASE_INVALID")
    return state


def _save(directory: Path, state: dict) -> None:
    _atomic_update(_state_path(directory), state)


def _advance(directory: Path, state: dict, phase: str, **fields: Any) -> dict:
    result = {**state, **fields, "phase": phase}
    _save(directory, result)
    return result


def _lock(directory: Path):
    class Lock:
        def __enter__(self):
            self.file = directory / "autochat" / "driver.lock"
            self.file.parent.mkdir(parents=True, exist_ok=True)
            try:
                with self.file.open("x", encoding="utf-8") as fp:
                    fp.write(str(os.getpid()))
                    fp.flush()
                    os.fsync(fp.fileno())
            except FileExistsError as exc:
                raise AutochatStop("DRIVER_LOCK_EXISTS_REVIEW_BEFORE_RESTART") from exc
            return self

        def __exit__(self, *_):
            self.file.unlink(missing_ok=True)
    return Lock()


def _require_active(state: dict) -> None:
    if time.time() >= state["grant"]["expires_unix"]:
        raise AutochatStop("DELEGATION_EXPIRED")
    if state["phase"] in IN_FLIGHT_PHASES:
        raise AutochatStop("IN_FLIGHT_EFFECT_REQUIRES_RECONCILIATION_DO_NOT_RETRY")


def _load_runtime(registry_path: Path, auth_file: Path):
    from tools.dw_codexia_controller_command_v1 import _client
    from tools.dw_codexia_project_bootstrap_v1 import DW5ProjectRegistry
    from tools.dw6_governed_work_loop_v1 import probe
    registry = DW5ProjectRegistry(str(registry_path))
    client = _client(str(auth_file))
    return registry, client, probe


def _probe(state: dict, registry, client, store_path: Path) -> dict:
    from tools.dw6_governed_work_loop_v1 import probe
    current = probe(project=state["grant"]["project"], registry=registry,
                    client=client, store_path=str(store_path))
    if current.get("controller_phase") != "ready":
        raise AutochatStop("CONTROLLER_FRONTIER_NOT_READY")
    if current.get("next_action") not in ("idle", "interpret"):
        raise AutochatStop("UNEXPECTED_DW6_FRONTIER_" + str(current.get("next_action")))
    return current


def _validate_gate_plan(state: dict, state_dir: Path) -> dict:
    plan = gate._read_plan(state_dir, state["active_plan_sha256"])
    grant = state["grant"]
    if (plan["project"] != grant["project"] or plan["repo"] != grant["repo"]
            or plan["worker_conversation"] != grant["worker_conversation"]):
        raise AutochatStop("GATE_PLAN_SCOPE_CHANGED")
    if state["active_plan_sha256"] != grant["initial_plan_sha256"]:
        if plan["base_branch"] != state["previous_branch"]:
            raise AutochatStop("STACKED_PR_BASE_BRANCH_CHANGED")
    return plan


def _ci_observation(*, state: dict, directory: Path, api) -> dict:
    _validate_gate_plan(state, directory)
    observed = gate.check(state_dir=directory,
                          plan_sha256=state["active_plan_sha256"], api=api)
    if observed.get("status") not in TERMINAL_CI | PENDING_CI:
        raise AutochatStop("CI_STATUS_REQUIRES_REVIEW_" + str(observed.get("status")))
    runs = observed.get("workflow_runs")
    if type(runs) is not list:
        raise AutochatStop("CI_RUNS_MISSING")
    if observed["status"] in TERMINAL_CI:
        if not runs or any(type(r.get("id")) is not int or
                           r.get("status") != "completed" or
                           r.get("conclusion") is None for r in runs):
            raise AutochatStop("CI_TERMINAL_EVIDENCE_INCOMPLETE")
    if observed.get("head_sha") != state["active_head_sha"]:
        raise AutochatStop("PR_HEAD_CHANGED_SINCE_PUBLICATION")
    if observed.get("pr_number") != state["active_pr_number"]:
        raise AutochatStop("PR_NUMBER_CHANGED")
    expected_url = (
        f"https://github.com/{state['grant']['repo']}/pull/{state['active_pr_number']}"
    )
    if observed.get("url") != expected_url:
        raise AutochatStop("PR_URL_CHANGED")
    return observed


def _short_ci_task(state: dict) -> str:
    ci = state["ci_evidence"]
    status = ci["status"]
    run_ids = ",".join(str(r["id"]) for r in ci["workflow_runs"][:3])
    failed = "; ".join(f"{s.get('job')}: {s.get('step')}" for s in ci.get("failed_steps", [])[:3])
    if len(failed) > 90:
        failed = failed[:90]
    output = (
        f"Codexia DW6.3 CI receipt: PR #{state['active_pr_number']}, "
        f"commit {state['active_head_sha']}, {status}; CI runs {run_ids}. "
        + (f"Failed: {failed}. " if failed else "")
        + "Continue the approved plan in this chat; choose the next step. "
          "For new bounded source/test files reply one JSON object with "
          "base_sha,files:[{path,content}],summary, optional title. "
          'If goal complete, reply JSON {"kind":"complete","reason":"..."}. '
          "No shell, merge or GitHub writes."
    )
    from tools.dw6_worker_continuation_v1 import _goal
    return _goal(output)


def authorize(*, directory: Path, registry_path: Path, store_path: Path,
              auth_file: Path, project: str, initial_plan_sha256: str,
              prefixes: tuple[str, ...], max_drafts: int, max_worker_turns: int,
              hours: int, api=None, confirm: Callable[[str], str] = input) -> dict:
    if _state_path(directory).exists():
        raise AutochatStop("DELEGATION_ALREADY_EXISTS")
    if not (type(max_drafts) is int and 0 <= max_drafts <= 3
            and type(max_worker_turns) is int and 1 <= max_worker_turns <= 12
            and type(hours) is int and 1 <= hours <= 48):
        raise AutochatStop("DELEGATION_BUDGET_OUT_OF_RANGE")
    prefixes = tuple(sorted({gate._prefix(p) for p in prefixes}))
    if not prefixes:
        raise AutochatStop("EMPTY_PATH_ALLOWLIST")
    if api is None:
        api = gate.GhApi()
    plan = gate._read_plan(directory, initial_plan_sha256)
    if plan.get("project") != project:
        raise AutochatStop("WRONG_PROJECT")
    current_ci = gate.check(state_dir=directory,
                            plan_sha256=initial_plan_sha256, api=api)
    if current_ci["status"] not in TERMINAL_CI | PENDING_CI:
        raise AutochatStop("INITIAL_CI_CANNOT_BE_WATCHED")
    registry, client, probe = _load_runtime(registry_path, auth_file)
    current = probe(project=project, registry=registry, client=client,
                    store_path=str(store_path))
    if current.get("next_action") != "idle" or current.get("work_id") is not None:
        raise AutochatStop("AUTONOMY_REQUIRES_IDLE_FRONTIER")
    if (current.get("worker_message_id") != plan["proposal_message_id"]
            or current.get("controller_phase") != "ready"):
        raise AutochatStop("INITIAL_WORKER_FRONTIER_CHANGED")
    binding = registry.require_ready(project)
    if (binding.repo != plan["repo"] or
            binding.worker_conversation != plan["worker_conversation"]):
        raise AutochatStop("REGISTRY_SCOPE_MISMATCH")
    now = time.time()
    grant = {
        "project": project,
        "repo": plan["repo"],
        "worker_conversation": plan["worker_conversation"],
        "initial_plan_sha256": initial_plan_sha256,
        "initial_worker_message_id": current["worker_message_id"],
        "initial_controller_message_id": current["controller_message_id"],
        "allowed_prefixes": list(prefixes),
        "max_drafts": max_drafts,
        "max_worker_turns": max_worker_turns,
        "created_unix": int(now),
        "expires_unix": int(now + hours * 3600),
        "policy": "new-files-only;draft-pr-only;ci-only;no-merge;no-local-shell",
    }
    digest = _sha(_canonical(grant))
    print(_canonical({"action": "DELEGATE_AUTONOMOUS_CHAT", "sha256": digest,
                      "scope": grant}), flush=True)
    if confirm(f"Type DELEGATE {digest[:12]}: ").strip() != f"DELEGATE {digest[:12]}":
        raise AutochatStop("HUMAN_DELEGATION_DECLINED")
    state = {
        "schema": VERSION, "grant": grant, "grant_sha256": digest,
        "phase": "check_ci", "active_plan_sha256": initial_plan_sha256,
        "active_head_sha": current_ci["head_sha"],
        "active_pr_number": current_ci["pr_number"],
        "worker_turns": 0, "drafts_created": 0,
        "expected_worker_message_id": current["worker_message_id"],
        "expected_controller_message_id": current["controller_message_id"],
        "previous_branch": plan["base_branch"],
        "history": [],
    }
    _atomic_new(_state_path(directory), state)
    return {"status": "AUTONOMY_DELEGATED_NOT_RUNNING", "grant_sha256": digest,
            "active_pr": state["active_pr_number"], "github_writes": 0,
            "worker_sends": 0}


def step(*, directory: Path, registry_path: Path, store_path: Path,
         auth_file: Path, supervisor_file: Path, model: str = "gpt-6",
         effort: str = "high", api=None, runtime_factory=None) -> dict:
    state = _read_state(directory)
    _require_active(state)
    phase = state["phase"]
    if phase in STOP_PHASES:
        return {"status": phase.upper(), "reason": state.get("reason")}
    if api is None:
        api = gate.GhApi()
    _validate_gate_plan(state, directory)
    if phase == "check_ci":
        observation = _ci_observation(state=state, directory=directory, api=api)
        if observation["status"] in PENDING_CI:
            return {"status": observation["status"], "pr_number": state["active_pr_number"]}
        state = _advance(directory, state, "worker_resume", ci_evidence=observation)
        return {"status": "CI_TERMINAL_VERIFIED", "ci": observation["status"]}

    if phase == "worker_resume":
        # CI can be re-run or the PR may move after a terminal observation.
        # Revalidate before even touching the Worker/Controller transport.
        fresh_ci = _ci_observation(state=state, directory=directory, api=api)
        if _canonical(fresh_ci) != _canonical(state.get("ci_evidence")):
            return _stop(directory, state, "CI_EVIDENCE_CHANGED_BEFORE_HANDOFF")

    if runtime_factory is None:
        runtime_factory = _load_runtime
    registry, client, probe = runtime_factory(registry_path, auth_file)
    observed = probe(project=state["grant"]["project"], registry=registry,
                     client=client, store_path=str(store_path))

    if phase == "worker_resume":
        if state["worker_turns"] >= state["grant"]["max_worker_turns"]:
            return _stop(directory, state, "WORKER_TURN_BUDGET_EXHAUSTED")
        if (observed["next_action"] != "idle" or observed.get("work_id") is not None
                or observed["worker_message_id"] != state["expected_worker_message_id"]
                or observed["controller_message_id"] != state["expected_controller_message_id"]):
            return _stop(directory, state, "WORKER_OR_CONTROLLER_ADVANCED_EXTERNALLY")
        from tools.dw_codexia_controller_command_v1 import _latest
        from tools.dw6_governed_work_loop_v1 import advance
        from tools.dw6_worker_continuation_v1 import WorkerContinuationStore
        binding = registry.require_ready(state["grant"]["project"])
        worker = _latest(client, binding.worker_conversation)
        controller = _latest(client, binding.controller_conversation)
        if (worker.message_id != observed["worker_message_id"] or
                controller.message_id != observed["controller_message_id"]):
            return _stop(directory, state, "LIVE_FRONTIER_CHANGED")
        task = _short_ci_task(state)
        # The signed one-time human delegation substitutes for per-turn ARM,
        # NOT for the existing Worker no-replay admission and frontier checks.
        from tools.dw6_worker_continuation_v1 import _frontier
        _frontier(state=observed, registry=registry, client=client,
                  store_path=str(store_path))
        WorkerContinuationStore(registry).arm(
            project=binding.project,
            controller_message_id=controller.message_id,
            controller_sha256=_sha(controller.text),
            worker_message_id=worker.message_id,
            worker_sha256=_sha(worker.text), task=task,
        )
        state = _advance(directory, state, "worker_send_admitted")
        # Single attempt. Existing DW6 durable send_admitted fence owns recovery.
        from tools.dw6_governed_work_loop_v1 import probe as live_probe
        armed = live_probe(project=binding.project, registry=registry, client=client,
                           store_path=str(store_path))
        if armed["next_action"] != "continue_worker":
            raise AutochatStop("WORKER_ARM_NOT_VISIBLE_DO_NOT_RETRY")
        result = advance(state=armed, registry=registry, client=client,
                         store_path=str(store_path), requested="continue_worker",
                         model=model, reasoning_effort=effort, reason=None,
                         supervisor_file=str(supervisor_file),
                         auth_file=str(auth_file))
        if result.get("status") != "WORKER_CONTINUED_READBACK_VERIFIED":
            raise AutochatStop("WORKER_RESPONSE_UNVERIFIED_DO_NOT_RETRY")
        state = _advance(directory, state, "interpret",
                         worker_turns=state["worker_turns"] + 1,
                         last_worker_id=result["worker_message_id"])
        return {"status": "WORKER_VERIFIED", "worker_message_id": result["worker_message_id"]}

    if phase == "interpret":
        if (observed.get("next_action") != "interpret" or
                observed.get("worker_message_id") != state.get("last_worker_id")):
            return _stop(directory, state, "CONTROLLER_INTERPRET_FRONTIER_CHANGED")
        from tools.dw6_governed_work_loop_v1 import advance
        state = _advance(directory, state, "controller_send_admitted")
        result = advance(state=observed, registry=registry, client=client,
                         store_path=str(store_path), requested="interpret",
                         model=model, reasoning_effort=effort,
                         reason=("DW6.3 delegated cognition-only review of "
                                 "current Worker output; no execution."),
                         supervisor_file=str(supervisor_file),
                         auth_file=str(auth_file))
        if result.get("decision") != "no_commands" or result.get("steps") != 0:
            raise AutochatStop("CONTROLLER_REQUESTED_COMMANDS_REQUIRES_HUMAN")
        state = _advance(directory, state, "prepare",
                         expected_controller_message_id=result["controller_message_id"])
        return {"status": "CONTROLLER_VERIFIED_NO_COMMANDS"}

    if phase == "prepare":
        if (observed["next_action"] != "idle" or
                observed["worker_message_id"] != state.get("last_worker_id") or
                observed["controller_message_id"] != state["expected_controller_message_id"]):
            return _stop(directory, state, "PREPARE_FRONTIER_CHANGED")
        from tools.dw_codexia_controller_command_v1 import _latest
        binding = registry.require_ready(state["grant"]["project"])
        worker = _latest(client, binding.worker_conversation)
        if worker.message_id != state["last_worker_id"]:
            return _stop(directory, state, "PREPARE_WORKER_MOVED")
        try:
            proposal = gate._message_json(worker.text)
        except gate.GateStop:
            return _stop(directory, state, "WORKER_DID_NOT_RETURN_STRUCTURED_PROPOSAL")
        if proposal.get("kind") == "complete":
            return _stop(directory, state, "GOAL_COMPLETED", phase="complete")
        if state["drafts_created"] >= state["grant"]["max_drafts"]:
            return _stop(directory, state, "DRAFT_PR_BUDGET_EXHAUSTED")
        if proposal.get("base_sha") != state["active_head_sha"]:
            return _stop(directory, state, "WORKER_BASE_SHA_DOES_NOT_MATCH_PR_HEAD")
        try:
            gate._bounded_files(proposal, None, tuple(state["grant"]["allowed_prefixes"]))
        except gate.GateStop as exc:
            return _stop(directory, state, f"WORKER_FILE_POLICY_VIOLATION:{exc}")
        title = proposal.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 120:
            title = f"Codexia next TDNR research increment {state['drafts_created'] + 1}"
        state = _advance(directory, state, "prepare_admitted")
        # Gate prepare checks real ready Controller frontier, canonical Worker SHA,
        # exact base commit, branch absence, new-file-only & path allowlist.
        prepared = gate.prepare(
            state_dir=directory, registry=registry_path, api=api,
            reader=gate._read_verified_worker,
            auth_file=str(auth_file),
            worker_conversation=binding.worker_conversation,
            proposal_id=worker.message_id, proposal_sha256=_sha(worker.text),
            correction_id=None, correction_sha256=None,
            project=binding.project, repo=binding.repo,
            base_branch=gate._read_plan(directory, state["active_plan_sha256"])["branch"],
            title=title,
            allowed_prefixes=tuple(state["grant"]["allowed_prefixes"]),
        )
        if prepared.get("status") != "REVIEW_REQUIRED_NO_GITHUB_WRITES":
            raise AutochatStop("GATE_PREPARE_RESULT_UNEXPECTED")
        state = _advance(directory, state, "publish", pending_plan_sha256=prepared["plan_sha256"])
        return {"status": "NEXT_PLAN_PREPARED", "plan_sha256": prepared["plan_sha256"]}

    if phase == "publish":
        if (observed["next_action"] != "idle" or
                observed["worker_message_id"] != state["last_worker_id"]):
            return _stop(directory, state, "PUBLISH_FRONTIER_CHANGED")
        sha = state["pending_plan_sha256"]
        plan = gate._read_plan(directory, sha)
        if (plan["base_sha"] != state["active_head_sha"] or
                plan["base_branch"] != gate._read_plan(
                    directory, state["active_plan_sha256"]
                )["branch"] or
                plan["repo"] != state["grant"]["repo"] or
                plan["project"] != state["grant"]["project"]):
            return _stop(directory, state, "PUBLISH_PLAN_SCOPE_CHANGED")
        state = _advance(directory, state, "publish_admitted")
        # One-time scoped human grant is checked above; Gate itself retains
        # its own persistent locks before each first remote GitHub mutation.
        published = gate.publish(state_dir=directory, plan_sha256=sha,
                                 api=api, authorization="PUBLISH " + sha[:12])
        if published.get("status") != "DRAFT_PR_CREATED":
            raise AutochatStop("DRAFT_PR_NOT_VERIFIED_DO_NOT_RETRY")
        head_sha = gate._get_head(api, state["grant"]["repo"], plan["branch"])
        previous_branch = gate._read_plan(directory, state["active_plan_sha256"])["branch"]
        history = state["history"] + [{
            "plan_sha256": sha, "pr_number": published["pr_number"],
            "head_sha": head_sha, "worker_message_id": state["last_worker_id"],
        }]
        state = _advance(directory, state, "check_ci",
                         active_plan_sha256=sha,
                         active_pr_number=published["pr_number"],
                         active_head_sha=head_sha,
                         previous_branch=previous_branch,
                         expected_worker_message_id=state["last_worker_id"],
                         drafts_created=state["drafts_created"] + 1,
                         history=history, ci_evidence=None,
                         pending_plan_sha256=None)
        return {"status": "DRAFT_PR_CREATED", "pr_number": published["pr_number"]}

    raise AutochatStop("UNSUPPORTED_PHASE_" + phase)


def _stop(directory: Path, state: dict, reason: str, phase: str = "blocked") -> dict:
    _advance(directory, state, phase, reason=reason)
    return {"status": phase.upper(), "reason": reason}


def drive(*, directory: Path, registry_path: Path, store_path: Path,
          auth_file: Path, supervisor_file: Path, max_steps: int, poll_s: int,
          model: str, effort: str, api=None, runtime_factory=None,
          sleep: Callable[[float], None] = time.sleep) -> dict:
    if type(max_steps) is not int or not 1 <= max_steps <= 128:
        raise AutochatStop("DRIVER_STEP_BUDGET_INVALID")
    if type(poll_s) is not int or not 0 <= poll_s <= 600:
        raise AutochatStop("POLL_INTERVAL_INVALID")
    results: list[dict] = []
    with _lock(directory):
        for index in range(max_steps):
            item = step(directory=directory, registry_path=registry_path,
                        store_path=store_path, auth_file=auth_file,
                        supervisor_file=supervisor_file, model=model,
                        effort=effort, api=api, runtime_factory=runtime_factory)
            results.append(item)
            if item["status"] in ("COMPLETE", "BLOCKED"):
                break
            if item["status"] in PENDING_CI:
                if poll_s == 0 or index + 1 == max_steps:
                    break
                sleep(poll_s)
        return {"status": "DRIVE_STOPPED_OR_BUDGETED",
                "last": results[-1], "steps": len(results),
                "phase": _read_state(directory)["phase"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("authorize", "status", "drive"))
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--store", type=Path)
    parser.add_argument("--auth-file", type=Path)
    parser.add_argument("--supervisor-file", type=Path)
    parser.add_argument("--project")
    parser.add_argument("--initial-plan-sha256")
    parser.add_argument("--allow-prefix", action="append", default=[])
    parser.add_argument("--max-drafts", type=int, default=2)
    parser.add_argument("--max-worker-turns", type=int, default=4)
    parser.add_argument("--expires-hours", type=int, default=12)
    parser.add_argument("--steps", type=int, default=24)
    parser.add_argument("--poll-seconds", type=int, default=30)
    parser.add_argument("--model", default="gpt-6")
    parser.add_argument("--reasoning-effort", default="high")
    args = parser.parse_args(argv)
    try:
        if args.action == "status":
            result = _read_state(args.state_dir)
            # No secret material lives in the state artifact.
        elif args.action == "authorize":
            if not all((args.registry, args.store, args.auth_file, args.project,
                        args.initial_plan_sha256)):
                parser.error(
                    "authorize requires registry, store, auth-file, "
                    "project, initial-plan-sha256"
                )
            result = authorize(
                directory=args.state_dir, registry_path=args.registry,
                store_path=args.store, auth_file=args.auth_file,
                project=args.project, initial_plan_sha256=args.initial_plan_sha256,
                prefixes=tuple(args.allow_prefix), max_drafts=args.max_drafts,
                max_worker_turns=args.max_worker_turns, hours=args.expires_hours)
        else:
            if not all((args.registry, args.store, args.auth_file, args.supervisor_file)):
                parser.error("drive requires registry, store, auth-file and supervisor-file")
            result = drive(directory=args.state_dir, registry_path=args.registry,
                           store_path=args.store, auth_file=args.auth_file,
                           supervisor_file=args.supervisor_file,
                           max_steps=args.steps, poll_s=args.poll_seconds,
                           model=args.model, effort=args.reasoning_effort)
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        return 0
    except (KeyboardInterrupt, EOFError) as exc:
        print(f"DW6.3 INTERRUPTED ({type(exc).__name__}): do not blindly replay", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"DW6.3 STOPPED ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""DW6.4.1: program-continuity gate over a *terminal* DW6.4 grant.

Additive orchestrator over the proven DW6.3 / DW6.3.1 / GitHub Gate code.
The Worker chooses the next scientific step; this host only routes verified CI
receipts and applies exact, pre-authorized GitHub operations.

One fresh, scope-bound grant covers both new-file draft PRs and bounded same-PR
unique-string repairs. No project checkout/shell, no merge, no main writes.
A durable admitted phase precedes EVERY remote send or mutation. Ambiguous
outcomes stop rather than retry. Previous grants and journals are never reset.
"""
from __future__ import annotations

import argparse
import inspect
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable

from tools import dw6_autochat_v1 as a
from tools import dw6_ci_repair_v1 as repair
from tools import dw6_github_pr_gate_v1 as gate
from tools import dw6_unified_work_v1 as previous

SCHEMA = "codexia.dw6.goal-continuity.v1"
IN_FLIGHT = frozenset({
    "worker_send_admitted", "controller_send_admitted", "prepare_admitted",
    "publish_admitted", "repair_prepare_admitted", "repair_publish_admitted",
})
PHASES = frozenset({"check_ci", "worker_resume", "interpret", "prepare", "publish",
                    "repair_publish", "complete", "blocked"}) | IN_FLIGHT
MAX_DRAFTS = 5
MAX_TURNS = 24
MAX_STEPS = 256


class UnifiedStop(RuntimeError):
    """Fail-closed frontier; do not attempt another effect blindly."""


def _path(directory: Path) -> Path:
    return directory / "goal_continuity" / "state.json"


def _seal(state: dict) -> dict:
    """Hash the entire persistent state, not only the delegated grant."""
    body = {key: value for key, value in state.items() if key != "state_sha256"}
    return {**body, "state_sha256": a._sha(a._canonical(body))}


def _read(directory: Path) -> dict:
    try:
        s = json.loads(_path(directory).read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise UnifiedStop("UNIFIED_GRANT_MISSING_OR_INVALID") from exc
    if (type(s) is not dict or s.get("schema") != SCHEMA
            or type(s.get("grant")) is not dict
            or s.get("grant_sha256") != a._sha(a._canonical(s["grant"]))
            or s.get("phase") not in PHASES
            or type(s.get("history")) is not list):
        raise UnifiedStop("UNIFIED_STATE_INVALID_OR_TAMPERED")
    if s.get("state_sha256") != _seal(s)["state_sha256"]:
        raise UnifiedStop("UNIFIED_STATE_DIGEST_MISMATCH")
    if type(s.get("stage_nudges")) is not int or not 0 <= s["stage_nudges"] <= 1:
        raise UnifiedStop("STAGE_CONTINUITY_COUNTER_INVALID")
    if s.get("next_stage_hint") is not None and (type(s["next_stage_hint"]) is not str
            or not 1 <= len(s["next_stage_hint"]) <= 120):
        raise UnifiedStop("STAGE_HINT_INVALID")
    for name, cap in (("drafts_created", s["grant"]["max_drafts"]),
                      ("repairs_on_pr", s["grant"]["max_repairs_per_pr"]),
                      ("worker_turns", s["grant"]["max_worker_turns"])):
        if type(s.get(name)) is not int or not 0 <= s[name] <= cap:
            raise UnifiedStop("UNIFIED_COUNTER_INVALID")
    return s


def _set(directory: Path, s: dict, phase: str, **changes: Any) -> dict:
    value = _seal({**s, **changes, "phase": phase})
    a._atomic_update(_path(directory), value)
    return value


def _stop(directory: Path, s: dict, reason: str, *, complete: bool = False) -> dict:
    _set(directory, s, "complete" if complete else "blocked", reason=reason)
    return {"status": "COMPLETE" if complete else "BLOCKED", "reason": reason}


def _source_plan(s: dict, directory: Path) -> dict:
    plan = gate._read_plan(directory, s["active_plan_sha256"])
    g = s["grant"]
    if (plan.get("repo") != g["repo"] or plan.get("project") != g["project"]
            or plan.get("worker_conversation") != g["worker_conversation"]
            or plan.get("branch") != s["active_branch"]
            or plan.get("base_branch") != s["base_branch"]):
        raise UnifiedStop("SOURCE_GATE_PLAN_IDENTITY_CHANGED")
    return plan


def _ci(s: dict, directory: Path, api) -> dict:
    g = s["grant"]
    _source_plan(s, directory)
    repair._pr(api, g["repo"], s["active_pr_number"], s["active_branch"],
               s["base_branch"], s["active_head_sha"])
    value = gate.check(state_dir=directory,
                       plan_sha256=s["active_plan_sha256"], api=api)
    if (value.get("head_sha") != s["active_head_sha"]
            or value.get("pr_number") != s["active_pr_number"]
            or value.get("url") != f"https://github.com/{g['repo']}/pull/{s['active_pr_number']}"):
        raise UnifiedStop("EXACT_CI_IDENTITY_CHANGED")
    runs = value.get("workflow_runs")
    if type(runs) is not list:
        raise UnifiedStop("CI_RUNS_NOT_REPORTED")
    if value.get("status") in a.TERMINAL_CI:
        if not runs or any(type(v.get("id")) is not int or
                           v.get("status") != "completed" or
                           not isinstance(v.get("conclusion"), str) for v in runs):
            raise UnifiedStop("CI_TERMINAL_UNVERIFIED")
    elif value.get("status") not in a.PENDING_CI:
        raise UnifiedStop("CI_UNRECOGNIZED_STATUS")
    return value


def _repair_view(s: dict, directory: Path) -> dict:
    plan = _source_plan(s, directory)
    paths = sorted({entry["path"] for entry in plan["files"]})
    if not paths or len(paths) != len(plan["files"]):
        raise UnifiedStop("INVALID_REPAIR_PATHS")
    if not all(any(p.startswith(prefix) for prefix in s["grant"]["allowed_prefixes"])
               for p in paths):
        raise UnifiedStop("REPAIR_PATH_OUTSIDE_DELEGATED_PREFIX")
    return {"grant": {"repo": s["grant"]["repo"],
                       "project": s["grant"]["project"],
                       "pr_number": s["active_pr_number"],
                       "branch": s["active_branch"],
                       "base_branch": s["base_branch"],
                       "allowed_paths": paths},
            "grant_sha256": s["grant_sha256"],
            "active_head_sha": s["active_head_sha"],
            "last_worker_id": s.get("last_worker_id"),
            "expected_controller_id": s["expected_controller_id"],
            "pending_plan_sha256": s.get("pending_plan_sha256")}


def _assert_repair_scope(s: dict, directory: Path, api) -> None:
    view = _repair_view(s, directory)
    g = view["grant"]
    repair._verify_exact_pr_file_set(api, g["repo"], g["pr_number"],
                                     g["branch"], g["base_branch"],
                                     set(g["allowed_paths"]))


def _task(s: dict, directory: Path, diagnostics: str | None = None) -> str:
    if s["mode"] == "repair":
        if not isinstance(diagnostics, str) or not diagnostics.strip():
            raise UnifiedStop("REPAIR_REQUIRES_SPECIFIC_DIAGNOSTICS")
        return repair._task(_repair_view(s, directory), diagnostics)
    from tools.dw6_worker_continuation_v1 import _goal
    ci = s["ci_evidence"]
    runs = ",".join(str(v["id"]) for v in ci["workflow_runs"][:2])
    hint = s.get("next_stage_hint")
    goal = s["grant"]["program_goal"]
    leading = (f"Program OPEN: {goal}. "
               f"CI PASS PR#{s['active_pr_number']} SHA {s['active_head_sha']}, runs {runs}. ")
    trailing = (
        "New files: JSON {base_sha,files:[{path,content}],summary,title}. "
        "Stage-only JSON: {kind:stage_complete,reason:<1200 chars,next_stage:<120 chars TEXT>} once/PR. "
        "Program done: {kind:program_complete,reason,evidence} needs independent review. "
        "No shell/merge."
    )
    if hint:
        spare = 500 - len(leading) - len(trailing) - len("Next hint: . ")
        if spare < 12:
            raise UnifiedStop("GOAL_PROMPT_BUDGET_EXHAUSTED")
        leading += f"Next hint: {hint[:min(spare, 80)]}. "
    message = leading + trailing
    return _goal(message)


def _runtime(registry_path: Path, auth_file: Path):
    return a._load_runtime(registry_path, auth_file)


def _governed_advance_kwargs(advance_fn: Callable[..., Any], **kwargs: Any) -> dict:
    """Pre-bind the actual DW6 API, preserving optional supervisor hooks if supported.

    The documented DW6 advance accepts seven parameters. Some Codexia builds
    also admit auth_file/supervisor_file; others do not. Only these two optional
    transport parameters may be omitted. Never silently omit a required
    governed-work argument, and never invoke the effect if binding fails.
    """
    signature = inspect.signature(advance_fn)
    has_var_keyword = any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in signature.parameters.values()
    )
    if not has_var_keyword:
        for optional in ("supervisor_file", "auth_file"):
            if optional not in signature.parameters:
                kwargs.pop(optional, None)
    signature.bind(**kwargs)
    return kwargs


def _worker_send(*, s: dict, directory: Path, registry, client, observed: dict,
                 store_path: Path, auth_file: Path, supervisor_file: Path,
                 model: str, effort: str, task: str) -> dict:
    from tools.dw_codexia_controller_command_v1 import _latest
    from tools.dw6_governed_work_loop_v1 import advance
    from tools.dw6_worker_continuation_v1 import WorkerContinuationStore, _frontier

    if (observed.get("next_action") != "idle" or observed.get("work_id") is not None
            or observed.get("worker_message_id") != s["expected_worker_id"]
            or observed.get("controller_message_id") != s["expected_controller_id"]
            or observed.get("controller_phase") != "ready"):
        return _stop(directory, s, "EXTERNAL_CHAT_FRONTIER_CHANGED")
    binding = registry.require_ready(s["grant"]["project"])
    if (binding.repo != s["grant"]["repo"] or
            binding.worker_conversation != s["grant"]["worker_conversation"]):
        return _stop(directory, s, "PROJECT_BINDING_CHANGED")
    worker = _latest(client, binding.worker_conversation)
    controller = _latest(client, binding.controller_conversation)
    if (worker.message_id != s["expected_worker_id"] or
            controller.message_id != s["expected_controller_id"]):
        return _stop(directory, s, "LIVE_CHAT_FRONTIER_CHANGED")
    _frontier(state=observed, registry=registry, client=client,
              store_path=str(store_path))
    WorkerContinuationStore(registry).arm(
        project=binding.project, controller_message_id=controller.message_id,
        controller_sha256=a._sha(controller.text), worker_message_id=worker.message_id,
        worker_sha256=a._sha(worker.text), task=task)
    _set(directory, s, "worker_send_admitted")
    # After arming, DW6 correctly reports ``continue_worker``.  DW6.3's
    # _probe intentionally rejects that state (it is only for ordinary
    # unarmed frontiers), so observe the raw governed Work frontier here.
    from tools.dw6_governed_work_loop_v1 import probe as live_probe
    armed = live_probe(project=binding.project, registry=registry,
                       client=client, store_path=str(store_path))
    if (armed.get("next_action") != "continue_worker" or
            armed.get("worker_continuation_phase") != "armed" or
            armed.get("worker_message_id") != s["expected_worker_id"] or
            armed.get("controller_message_id") != s["expected_controller_id"]):
        raise UnifiedStop("ARMED_WORKER_FRONTIER_MISSING_NO_RETRY")
    outcome = advance(**_governed_advance_kwargs(
                      advance, state=armed, registry=registry, client=client,
                      store_path=str(store_path), requested="continue_worker",
                      model=model, reasoning_effort=effort, reason=None,
                      supervisor_file=str(supervisor_file), auth_file=str(auth_file)))
    if outcome.get("status") != "WORKER_CONTINUED_READBACK_VERIFIED":
        raise UnifiedStop("WORKER_SEND_UNVERIFIED_NO_RETRY")
    _set(directory, s, "interpret", worker_turns=s["worker_turns"] + 1,
         last_worker_id=outcome["worker_message_id"])
    return {"status": "WORKER_VERIFIED", "mode": s["mode"]}


def _controller_send(*, s: dict, directory: Path, registry, client,
                     observed: dict, store_path: Path, auth_file: Path,
                     supervisor_file: Path, model: str, effort: str) -> dict:
    from tools.dw6_governed_work_loop_v1 import advance
    if (observed.get("next_action") != "interpret" or
            observed.get("worker_message_id") != s.get("last_worker_id") or
            observed.get("controller_message_id") != s["expected_controller_id"]):
        return _stop(directory, s, "CONTROLLER_FRONTIER_CHANGED")
    _set(directory, s, "controller_send_admitted")
    outcome = advance(**_governed_advance_kwargs(
                      advance, state=observed, registry=registry, client=client,
                      store_path=str(store_path), requested="interpret",
                      model=model, reasoning_effort=effort,
                      reason="DW6.4 delegated cognition-only review, no commands",
                      supervisor_file=str(supervisor_file), auth_file=str(auth_file)))
    if outcome.get("decision") != "no_commands" or outcome.get("steps") != 0:
        raise UnifiedStop("CONTROLLER_COMMANDS_REQUIRE_HUMAN_NO_RETRY")
    _set(directory, s, "prepare",
         expected_controller_id=outcome["controller_message_id"])
    return {"status": "CONTROLLER_VERIFIED_NO_COMMANDS"}


def _stage_completion_claim(proposal: dict) -> dict:
    """Accept bounded stage claims without treating them as program completion.

    Structured next_stage is an untrusted *proposal*, never an instruction to
    execute. Only its short id/title can enter the next Worker prompt. The
    complete payload is hashed for audit but does not gain execution authority.
    """
    if type(proposal) is not dict or proposal.get("kind") not in {
            "complete", "stage_complete"}:
        raise UnifiedStop("INVALID_STAGE_COMPLETION_CLAIM")
    kind = proposal["kind"]
    required = ({"kind", "reason"} if kind == "complete" else
                {"kind", "reason", "next_stage"})
    reason = proposal.get("reason")
    if (set(proposal) != required or type(reason) is not str or
            not 1 <= len(reason.strip()) <= 1200):
        raise UnifiedStop("INVALID_STAGE_COMPLETION_CLAIM")
    hint = None
    if kind == "stage_complete":
        raw = proposal["next_stage"]
        if type(raw) is str:
            hint = raw.strip()
        elif type(raw) is dict:
            # Bounded, JSON-only metadata. Unknown fields are never promoted
            # into delegated actions, paths, tools, or the prompt.
            if not 2 <= len(raw) <= 16:
                raise UnifiedStop("INVALID_NEXT_STAGE_HINT")
            if any(type(k) is not str or not 1 <= len(k) <= 48
                   for k in raw):
                raise UnifiedStop("INVALID_NEXT_STAGE_HINT")
            def bounded(value, depth=0):
                if depth > 4:
                    return False
                if type(value) is str:
                    return 1 <= len(value) <= 1200
                if type(value) is list:
                    return len(value) <= 24 and all(
                        bounded(v, depth + 1) for v in value)
                if type(value) is dict:
                    return len(value) <= 16 and all(
                        type(k) is str and 1 <= len(k) <= 48 and
                        bounded(v, depth + 1) for k, v in value.items())
                # Descriptive seed counts/flags are inert metadata, too.
                if value is None or type(value) is bool:
                    return True
                if type(value) is int:
                    return -1_000_000_000 <= value <= 1_000_000_000
                if type(value) is float:
                    return -1_000_000_000 <= value <= 1_000_000_000
                return False
            if not bounded(raw):
                raise UnifiedStop("INVALID_NEXT_STAGE_HINT")
            if len(a._canonical(raw)) > 8000:
                raise UnifiedStop("INVALID_NEXT_STAGE_HINT")
            stage_id, title = raw.get("id"), raw.get("title")
            if (type(stage_id) is not str or type(title) is not str or
                    not 1 <= len(stage_id.strip()) <= 72 or
                    not 1 <= len(title.strip()) <= 112):
                raise UnifiedStop("INVALID_NEXT_STAGE_HINT")
            hint = f"{stage_id.strip()}: {title.strip()}"
        else:
            raise UnifiedStop("INVALID_NEXT_STAGE_HINT")
        if not 1 <= len(hint) <= 120:
            raise UnifiedStop("INVALID_NEXT_STAGE_HINT")
    return {"kind": kind, "reason": reason, "hint": hint,
            "claim_sha256": a._sha(a._canonical(proposal))}


def _prepare(*, s: dict, directory: Path, registry, client, observed: dict,
             registry_path: Path, auth_file: Path, api) -> dict:
    from tools.dw_codexia_controller_command_v1 import _latest
    if (observed.get("next_action") != "idle" or observed.get("work_id") is not None
            or observed.get("worker_message_id") != s.get("last_worker_id")
            or observed.get("controller_message_id") != s["expected_controller_id"]):
        return _stop(directory, s, "PREPARE_FRONTIER_CHANGED")
    binding = registry.require_ready(s["grant"]["project"])
    # Worker answers may arrive after a CI rerun or a PR update. Revalidate
    # the exact captured evidence before preparing any publishable change.
    if (s.get("ci_evidence") is None or
            a._canonical(_ci(s, directory, api)) != a._canonical(s["ci_evidence"])):
        return _stop(directory, s, "CI_CHANGED_BEFORE_WORK_PREPARATION")
    worker = _latest(client, binding.worker_conversation)
    if worker.message_id != s.get("last_worker_id"):
        return _stop(directory, s, "PREPARE_WORKER_ID_CHANGED")
    try:
        proposal = gate._message_json(worker.text)
    except gate.GateStop:
        return _stop(directory, s, "WORKER_PROPOSAL_NOT_JSON")
    if s["mode"] == "stage":
        if proposal.get("kind") in {"complete", "stage_complete"}:
            # Legacy 'complete' is a STAGE claim, never a PROGRAM conclusion.
            try:
                claim = _stage_completion_claim(proposal)
            except UnifiedStop as exc:
                return _stop(directory, s, str(exc))
            hint = claim["hint"]
            if s["stage_nudges"] >= 1:
                return _stop(directory, s, "NO_NEW_STAGE_PROPOSAL_AFTER_CONTINUITY_NUDGE")
            history = s["history"] + [{"kind": "stage_declared_complete",
                                       "pr_number": s["active_pr_number"],
                                       "head_sha": s["active_head_sha"],
                                       "worker_message_id": worker.message_id,
                                       "reason_sha256": a._sha(proposal["reason"])}]
            # No PR publication occurs in this path. Unlike a normal publish,
            # there is no later update of expected_worker_id, so explicitly
            # advance the pinned frontier to this verified Worker reply.
            _set(directory, s, "worker_resume", history=history, stage_nudges=1,
                 next_stage_hint=hint, expected_worker_id=worker.message_id)
            return {"status": "STAGE_COMPLETE_CONTINUE_PROGRAM", "nudge": 1}
        if proposal.get("kind") == "program_complete":
            if (set(proposal) != {"kind", "reason", "evidence"}
                    or type(proposal.get("reason")) is not str
                    or not 1 <= len(proposal["reason"].strip()) <= 500
                    or type(proposal.get("evidence")) is not list
                    or not 1 <= len(proposal["evidence"]) <= 20
                    or any(type(v) is not str or not 1 <= len(v) <= 300
                           for v in proposal["evidence"])):
                return _stop(directory, s, "INVALID_PROGRAM_COMPLETION_CLAIM")
            # GitHub CI proves code validity, not the research hypothesis,
            # holdout integrity, or published evidence. Never self-certify.
            history = s["history"] + [{"kind": "program_completion_claim",
                                       "pr_number": s["active_pr_number"],
                                       "head_sha": s["active_head_sha"],
                                       "worker_message_id": worker.message_id,
                                       "claim_sha256": a._sha(a._canonical(proposal))}]
            _set(directory, s, "blocked", history=history,
                 reason="PROGRAM_COMPLETION_REQUIRES_INDEPENDENT_REVIEW")
            return {"status": "BLOCKED", "reason": "PROGRAM_COMPLETION_REQUIRES_INDEPENDENT_REVIEW"}
        if proposal.get("kind") == "blocked":
            if (set(proposal) != {"kind", "reason"}
                    or type(proposal.get("reason")) is not str
                    or not 1 <= len(proposal["reason"].strip()) <= 500):
                return _stop(directory, s, "INVALID_WORKER_BLOCKER")
            return _stop(directory, s, "WORKER_REQUIRES_HUMAN_DECISION")
        if proposal.get("base_sha") != s["active_head_sha"]:
            return _stop(directory, s, "NEXT_STAGE_BASE_SHA_MISMATCH")
        if s["drafts_created"] >= s["grant"]["max_drafts"]:
            return _stop(directory, s, "DRAFT_BUDGET_EXHAUSTED")
        try:
            gate._bounded_files(proposal, None, tuple(s["grant"]["allowed_prefixes"]))
        except gate.GateStop as exc:
            return _stop(directory, s, "NEXT_STAGE_FILE_POLICY:" + str(exc))
        title = proposal.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 120:
            title = "Codexia next approved research increment"
        _set(directory, s, "prepare_admitted")
        result = gate.prepare(
            state_dir=directory, registry=registry_path, api=api,
            reader=gate._read_verified_worker, auth_file=str(auth_file),
            worker_conversation=binding.worker_conversation,
            proposal_id=worker.message_id, proposal_sha256=a._sha(worker.text),
            correction_id=None, correction_sha256=None,
            project=binding.project, repo=binding.repo,
            base_branch=s["active_branch"], title=title,
            allowed_prefixes=tuple(s["grant"]["allowed_prefixes"]))
        if result.get("status") != "REVIEW_REQUIRED_NO_GITHUB_WRITES":
            raise UnifiedStop("GATE_PREPARE_UNVERIFIED_NO_RETRY")
        _set(directory, s, "publish", pending_plan_sha256=result["plan_sha256"])
        return {"status": "STAGE_PREPARED", "plan_sha256": result["plan_sha256"]}

    # Repair in-place; do not create a new PR or grant authority over other files.
    _assert_repair_scope(s, directory, api)
    view = _repair_view(s, directory)
    _set(directory, s, "repair_prepare_admitted")
    plan = repair._edit_plan(state=view, directory=directory,
                             worker_text=worker.text, worker_id=worker.message_id,
                             controller_id=s["expected_controller_id"], api=api)
    isolated = directory / "goal_continuity" / "effects"
    a._atomic_new(repair._plan_path(isolated, plan["plan_sha256"]), plan)
    _set(directory, s, "repair_publish", pending_plan_sha256=plan["plan_sha256"])
    return {"status": "REPAIR_PREPARED", "plan_sha256": plan["plan_sha256"]}


def _publish(*, s: dict, directory: Path, api) -> dict:
    sha = s.get("pending_plan_sha256")
    if not isinstance(sha, str):
        return _stop(directory, s, "MISSING_PENDING_PLAN")
    if s["mode"] == "stage":
        plan = gate._read_plan(directory, sha)
        if (plan.get("base_branch") != s["active_branch"] or
                plan.get("base_sha") != s["active_head_sha"] or
                plan.get("repo") != s["grant"]["repo"] or
                plan.get("project") != s["grant"]["project"] or
                plan.get("proposal_message_id") != s.get("last_worker_id")):
            return _stop(directory, s, "NEW_PR_PLAN_IDENTITY_CHANGED")
        _set(directory, s, "publish_admitted")
        result = gate.publish(state_dir=directory, plan_sha256=sha, api=api,
                              authorization="PUBLISH " + sha[:12])
        if result.get("status") != "DRAFT_PR_CREATED":
            raise UnifiedStop("NEW_PR_UNVERIFIED_NO_RETRY")
        new_head = gate._get_head(api, s["grant"]["repo"], plan["branch"])
        history = s["history"] + [{"kind": "new_draft", "plan_sha256": sha,
                                     "pr_number": result["pr_number"],
                                     "head_sha": new_head}]
        _set(directory, s, "check_ci", active_plan_sha256=sha,
             active_pr_number=result["pr_number"], active_branch=plan["branch"],
             base_branch=s["active_branch"], active_head_sha=new_head,
             expected_worker_id=s["last_worker_id"],
             drafts_created=s["drafts_created"] + 1, repairs_on_pr=0,
             history=history, pending_plan_sha256=None, ci_evidence=None, mode=None,
             stage_nudges=0, next_stage_hint=None)
        return {"status": "NEW_DRAFT_CREATED", "pr_number": result["pr_number"]}

    view = _repair_view(s, directory)
    _set(directory, s, "repair_publish_admitted")
    isolated = directory / "goal_continuity" / "effects"
    result = repair._publish(state=view, directory=isolated, api=api)
    history = s["history"] + [{"kind": "same_draft_repair",
                                 "plan_sha256": sha, "head_sha": result["head_sha"],
                                 "pr_number": s["active_pr_number"]}]
    _set(directory, s, "check_ci", active_head_sha=result["head_sha"],
         repairs_on_pr=s["repairs_on_pr"] + 1,
         expected_worker_id=s["last_worker_id"],
         history=history, pending_plan_sha256=None, ci_evidence=None, mode=None)
    return {"status": "SAME_DRAFT_REPAIRED", "head_sha": result["head_sha"]}


def authorize(*, directory: Path, registry_path: Path, store_path: Path,
              auth_file: Path, program_goal: str, max_drafts: int,
              max_repairs: int, max_worker_turns: int, hours: int,
              api=None, runtime_factory=None, confirm: Callable[[str], str] = input) -> dict:
    """New, separately approved grant from the exact terminal DW6.4 PR63 frontier.

    The completed DW6.4 journal is immutable. Remaining budget is NOT reused.
    """
    if _path(directory).exists():
        raise UnifiedStop("CONTINUITY_GRANT_ALREADY_EXISTS")
    if (type(max_drafts) is not int or not 1 <= max_drafts <= MAX_DRAFTS or
            type(max_repairs) is not int or not 1 <= max_repairs <= 3 or
            type(max_worker_turns) is not int or not 1 <= max_worker_turns <= MAX_TURNS or
            type(hours) is not int or not 1 <= hours <= 48):
        raise UnifiedStop("CONTINUITY_BUDGET_INVALID")
    if type(program_goal) is not str or not 16 <= len(program_goal.strip()) <= 120:
        raise UnifiedStop("PROGRAM_GOAL_REQUIRED_16_TO_120_CHARS")
    origin = previous._read(directory)
    if (origin.get("phase") != "complete" or
            origin.get("reason") != "WORKER_GOAL_DECLARED_COMPLETE" or
            origin.get("mode") != "stage" or
            origin.get("ci_evidence", {}).get("status") != "CI_PASSED" or
            not origin.get("history") or
            origin["history"][-1].get("kind") != "same_draft_repair" or
            origin["history"][-1].get("head_sha") != origin.get("active_head_sha") or
            origin["history"][-1].get("pr_number") != origin.get("active_pr_number")):
        raise UnifiedStop("SOURCE_UNIFIED_TERMINAL_STATE_NOT_EXACT")
    source_plan = gate._read_plan(directory, origin["active_plan_sha256"])
    repo = origin["grant"]["repo"]
    if (origin["grant"].get("project") != source_plan.get("project") or
            origin["grant"].get("worker_conversation") != source_plan.get("worker_conversation") or
            repo != source_plan.get("repo") or
            origin["active_branch"] != source_plan.get("branch") or
            origin["base_branch"] != source_plan.get("base_branch")):
        raise UnifiedStop("SOURCE_PROGRAM_IDENTITY_CHANGED")
    if api is None:
        api = gate.GhApi()
    verified = _ci(origin, directory, api)
    if (verified["status"] != "CI_PASSED" or
            a._canonical(verified) != a._canonical(origin["ci_evidence"])):
        raise UnifiedStop("SOURCE_CI_NOT_STILL_EXACT")
    if runtime_factory is None:
        runtime_factory = _runtime
    registry, client, probe = runtime_factory(registry_path, auth_file)
    current = probe(project=origin["grant"]["project"], registry=registry,
                    client=client, store_path=str(store_path))
    if (current.get("controller_phase") != "ready" or
            current.get("next_action") != "idle" or
            current.get("work_id") is not None or
            current.get("worker_message_id") != origin.get("last_worker_id") or
            current.get("controller_message_id") != origin.get("expected_controller_id")):
        raise UnifiedStop("SOURCE_CHAT_FRONTIER_CHANGED")
    binding = registry.require_ready(origin["grant"]["project"])
    if (binding.repo != repo or
            binding.worker_conversation != origin["grant"]["worker_conversation"]):
        raise UnifiedStop("PROJECT_BINDING_CHANGED")
    # Verify the exact final 'complete' message that previously stopped DW6.4.
    from tools.dw_codexia_controller_command_v1 import _latest
    worker = _latest(client, binding.worker_conversation)
    controller = _latest(client, binding.controller_conversation)
    if (worker.message_id != origin.get("last_worker_id") or
            controller.message_id != origin.get("expected_controller_id")):
        raise UnifiedStop("EXACT_COMPLETION_MESSAGE_MOVED")
    try:
        claim = gate._message_json(worker.text)
    except gate.GateStop as exc:
        raise UnifiedStop("ORIGINAL_WORKER_COMPLETION_UNREADABLE") from exc
    if (set(claim) != {"kind", "reason"} or claim.get("kind") != "complete" or
            type(claim.get("reason")) is not str):
        raise UnifiedStop("SOURCE_NOT_LEGACY_COMPLETE")
    now = int(time.time())
    grant = {
        "project": origin["grant"]["project"], "repo": repo,
        "worker_conversation": binding.worker_conversation,
        "source_unified_state_sha256": origin["state_sha256"],
        "source_unified_grant_sha256": origin["grant_sha256"],
        "source_plan_sha256": origin["active_plan_sha256"],
        "initial_pr_number": origin["active_pr_number"],
        "initial_head_sha": origin["active_head_sha"],
        "initial_worker_message_id": worker.message_id,
        "initial_controller_message_id": controller.message_id,
        "original_stage_claim_sha256": a._sha(a._canonical(claim)),
        "program_goal": program_goal.strip(),
        "allowed_prefixes": list(origin["grant"]["allowed_prefixes"]),
        "max_drafts": max_drafts, "max_repairs_per_pr": max_repairs,
        "max_worker_turns": max_worker_turns,
        "created_unix": now, "expires_unix": now + hours * 3600,
        "policy": "stage-vs-program;program-completion-independent-review;no-merge;ci-only;new-files-only",
    }
    digest = a._sha(a._canonical(grant))
    print(a._canonical({"action": "DELEGATE_GOAL_CONTINUITY", "sha256": digest,
                        "scope": grant}), flush=True)
    if confirm(f"Type CONTINUITY {digest[:12]}: ").strip() != f"CONTINUITY {digest[:12]}":
        raise UnifiedStop("GOAL_CONTINUITY_DELEGATION_DECLINED")
    state = {"schema": SCHEMA, "grant": grant, "grant_sha256": digest,
             "phase": "check_ci", "active_plan_sha256": origin["active_plan_sha256"],
             "active_pr_number": origin["active_pr_number"],
             "active_head_sha": origin["active_head_sha"],
             "active_branch": origin["active_branch"],
             "base_branch": origin["base_branch"],
             "expected_worker_id": worker.message_id,
             "expected_controller_id": controller.message_id,
             "worker_turns": 0, "drafts_created": 0, "repairs_on_pr": 0,
             "stage_nudges": 0, "next_stage_hint": None,
             "history": [], "ci_evidence": verified, "mode": None,
             "pending_plan_sha256": None}
    a._atomic_new(_path(directory), _seal(state))
    return {"status": "GOAL_CONTINUITY_DELEGATED_NOT_RUNNING",
            "grant_sha256": digest, "active_pr": state["active_pr_number"],
            "github_writes": 0, "model_sends": 0}


def step(*, directory: Path, registry_path: Path, store_path: Path,
         auth_file: Path, supervisor_file: Path,
         model: str = "gpt-6", effort: str = "high", api=None,
         runtime_factory=None, diagnostics: str | None = None) -> dict:
    s = _read(directory)
    if s["phase"] in {"complete", "blocked"}:
        return {"status": s["phase"].upper(), "reason": s.get("reason")}
    if time.time() >= s["grant"]["expires_unix"]:
        return _stop(directory, s, "UNIFIED_DELEGATION_EXPIRED")
    if s["phase"] in IN_FLIGHT:
        raise UnifiedStop("ADMITTED_EFFECT_NEEDS_RECONCILIATION_NO_RETRY")
    if api is None:
        api = gate.GhApi()
    if s["phase"] == "check_ci":
        ci = _ci(s, directory, api)
        if ci["status"] in a.PENDING_CI:
            return {"status": ci["status"], "pr_number": s["active_pr_number"]}
        # Only a CI verdict matching CURRENT HEAD can advance the next work.
        if ci["status"] == "CI_PASSED":
            if s["drafts_created"] >= s["grant"]["max_drafts"]:
                return _stop(directory, s, "DRAFT_BUDGET_REACHED_AFTER_CI_PASS")
            mode = "stage"
        else:
            if s["repairs_on_pr"] >= s["grant"]["max_repairs_per_pr"]:
                return _stop(directory, s, "SAME_DRAFT_REPAIR_BUDGET_EXHAUSTED")
            _assert_repair_scope(s, directory, api)
            mode = "repair"
        _set(directory, s, "worker_resume", ci_evidence=ci, mode=mode)
        return {"status": "CI_VERIFIED", "result": ci["status"], "mode": mode}

    if s["phase"] == "worker_resume":
        ci = _ci(s, directory, api)
        if a._canonical(ci) != a._canonical(s.get("ci_evidence")):
            return _stop(directory, s, "CI_EVIDENCE_CHANGED_BEFORE_WORKER_SEND")
        if s["worker_turns"] >= s["grant"]["max_worker_turns"]:
            return _stop(directory, s, "GLOBAL_WORKER_TURN_BUDGET_EXHAUSTED")
        if s["mode"] == "stage" and ci["status"] != "CI_PASSED":
            return _stop(directory, s, "WORKER_STAGE_NOT_BACKED_BY_CI_PASS")
        if s["mode"] == "repair" and ci["status"] != "CI_FAILED":
            return _stop(directory, s, "WORKER_REPAIR_NOT_BACKED_BY_CI_FAIL")
        found = diagnostics
        if s["mode"] == "repair":
            _assert_repair_scope(s, directory, api)
            if found is None:
                runs = [v["id"] for v in ci["workflow_runs"]
                        if v.get("conclusion") == "failure"]
                found = repair._lint_diagnostics(repo=s["grant"]["repo"], run_ids=runs)
        task = _task(s, directory, found)
        if runtime_factory is None:
            runtime_factory = _runtime
        registry, client, probe = runtime_factory(registry_path, auth_file)
        current = probe(project=s["grant"]["project"], registry=registry,
                        client=client, store_path=str(store_path))
        return _worker_send(s=s, directory=directory, registry=registry,
                            client=client, observed=current, store_path=store_path,
                            auth_file=auth_file, supervisor_file=supervisor_file,
                            model=model, effort=effort, task=task)

    if s["phase"] in ("interpret", "prepare"):
        if runtime_factory is None:
            runtime_factory = _runtime
        registry, client, probe = runtime_factory(registry_path, auth_file)
        current = probe(project=s["grant"]["project"], registry=registry,
                        client=client, store_path=str(store_path))
        if s["phase"] == "interpret":
            return _controller_send(s=s, directory=directory, registry=registry,
                                    client=client, observed=current,
                                    store_path=store_path, auth_file=auth_file,
                                    supervisor_file=supervisor_file, model=model,
                                    effort=effort)
        return _prepare(s=s, directory=directory, registry=registry, client=client,
                        observed=current, registry_path=registry_path,
                        auth_file=auth_file, api=api)

    if s["phase"] in ("publish", "repair_publish"):
        # Strictly re-verify the last Controller and Worker before mutation.
        if runtime_factory is None:
            runtime_factory = _runtime
        registry, client, probe = runtime_factory(registry_path, auth_file)
        current = probe(project=s["grant"]["project"], registry=registry,
                        client=client, store_path=str(store_path))
        if (current.get("next_action") != "idle" or current.get("work_id") is not None
                or current.get("worker_message_id") != s.get("last_worker_id")
                or current.get("controller_message_id") != s["expected_controller_id"]):
            return _stop(directory, s, "PUBLISH_CHAT_FRONTIER_CHANGED")
        if (s.get("ci_evidence") is None or
                a._canonical(_ci(s, directory, api)) != a._canonical(s["ci_evidence"])):
            return _stop(directory, s, "CI_CHANGED_BEFORE_GITHUB_PUBLICATION")
        return _publish(s=s, directory=directory, api=api)
    raise UnifiedStop("UNSUPPORTED_UNIFIED_PHASE")


def drive(*, directory: Path, registry_path: Path, store_path: Path,
          auth_file: Path, supervisor_file: Path, steps: int, poll_seconds: int,
          model: str, effort: str, api=None, runtime_factory=None,
          sleep: Callable[[float], None] = time.sleep) -> dict:
    if type(steps) is not int or not 1 <= steps <= MAX_STEPS:
        raise UnifiedStop("STEP_BUDGET_INVALID")
    if type(poll_seconds) is not int or not 0 <= poll_seconds <= 600:
        raise UnifiedStop("POLL_INTERVAL_INVALID")
    out = []
    # Share the existing per-project lock with DW6.3 and DW6.3.1.
    with a._lock(directory):
        for n in range(steps):
            v = step(directory=directory, registry_path=registry_path,
                     store_path=store_path, auth_file=auth_file,
                     supervisor_file=supervisor_file, model=model, effort=effort,
                     api=api, runtime_factory=runtime_factory)
            out.append(v)
            if v["status"] in {"COMPLETE", "BLOCKED"}:
                break
            if v["status"] in a.PENDING_CI:
                if poll_seconds == 0 or n + 1 == steps:
                    break
                sleep(poll_seconds)
    return {"status": "GOAL_CONTINUITY_DRIVE_STOPPED_OR_BUDGETED",
            "last": out[-1], "steps": len(out),
            "phase": _read(directory)["phase"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("authorize", "status", "drive"))
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--store", type=Path)
    parser.add_argument("--auth-file", type=Path)
    parser.add_argument("--supervisor-file", type=Path)
    parser.add_argument("--program-goal", type=str)
    parser.add_argument("--max-drafts", type=int, default=3)
    parser.add_argument("--max-repairs-per-pr", type=int, default=2)
    parser.add_argument("--max-worker-turns", type=int, default=12)
    parser.add_argument("--expires-hours", type=int, default=24)
    parser.add_argument("--steps", type=int, default=128)
    parser.add_argument("--poll-seconds", type=int, default=30)
    parser.add_argument("--model", default="gpt-6")
    parser.add_argument("--reasoning-effort", default="high")
    args = parser.parse_args(argv)
    try:
        if args.action == "status":
            value = _read(args.state_dir)
        elif args.action == "authorize":
            if not all((args.registry, args.store, args.auth_file, args.program_goal)):
                parser.error("authorize requires registry, store, auth-file and program-goal")
            value = authorize(directory=args.state_dir, registry_path=args.registry,
                              store_path=args.store, auth_file=args.auth_file, program_goal=args.program_goal,
                              max_drafts=args.max_drafts,
                              max_repairs=args.max_repairs_per_pr,
                              max_worker_turns=args.max_worker_turns,
                              hours=args.expires_hours)
        else:
            if not all((args.registry, args.store, args.auth_file, args.supervisor_file)):
                parser.error("drive requires registry, store, auth-file and supervisor-file")
            value = drive(directory=args.state_dir, registry_path=args.registry,
                          store_path=args.store, auth_file=args.auth_file,
                          supervisor_file=args.supervisor_file, steps=args.steps,
                          poll_seconds=args.poll_seconds,
                          model=args.model, effort=args.reasoning_effort)
        print(json.dumps(value, ensure_ascii=False, indent=2), flush=True)
        return 0
    except (KeyboardInterrupt, EOFError) as exc:
        print(f"DW6.4.1 INTERRUPTED ({type(exc).__name__}); NO BLIND RETRY", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"DW6.4.1 STOPPED ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

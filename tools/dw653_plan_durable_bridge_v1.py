"""DW6.5.3: reviewed controller-shell plan -> durable Gen2 process attempt.

Separate sidecar. Does not change existing Workflow, Gen2 host, or DW6 journals.
A bounded CLI action never authorizes unreviewed plans or redispatches a handoff.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

SCHEMA = "codexia.dw653.plan-bound-durable-bridge.v1"
PROVIDER_REF = "codexia:controller-shell-provider@0.1.0"
SMOKE_SOURCE = "DW6.5.3 local synthetic fixture; no real worker/controller messages."
SMOKE_COMMANDS = ("python -V", "python -c \"print(653)\"")
MAX_STEPS = 2


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def smoke_ids() -> tuple[str, str, str, str]:
    return tuple(str(uuid5(NAMESPACE_URL, "codexia.dw653.v1." + name)) for name in (
        "worker-conversation", "worker-message", "controller-conversation", "controller-message"
    ))


def make_smoke_decision(workspace: Path):
    from codexia_manual_agent.workflow_runtime.chat_command_plan_v1 import ChatCommandSource
    from codexia_manual_agent.workflow_runtime.controller_command_v1 import ControllerCommandDecision
    worker_chat, worker_msg, controller_chat, controller_msg = smoke_ids()
    source = ChatCommandSource(
        project="dw653-smoke", repo="kymuco/codexia-manual-agent",
        conversation_id=worker_chat, source_message_id=worker_msg,
        source_text=SMOKE_SOURCE,
        source_sha256=hashlib.sha256(SMOKE_SOURCE.encode("utf-8")).hexdigest(),
        workspace=str(workspace.resolve()),
    )
    plan = {
        "schema_version": 1,
        "source_sha256": source.source_sha256,
        "decision": "commands",
        "steps": [
            {"step": 1, "shell": "powershell", "command": SMOKE_COMMANDS[0],
             "cwd": ".", "purpose": "Check Python executable through durable host"},
            {"step": 2, "shell": "powershell", "command": SMOKE_COMMANDS[1],
             "cwd": ".", "purpose": "Verify distinct second durable process attempt"},
        ],
        "reason": "Synthetic local-only sequential capability regression fixture",
    }
    return ControllerCommandDecision.from_messages(
        source=source, controller_conversation_id=controller_chat,
        controller_message_id=controller_msg, controller_text=canonical(plan),
    )


def _plugins():
    from codexia_manual_agent.workflow_runtime.controller_shell_execution_v1 import (
        ControllerShellExecutionWorkflow, pack_binding, workflow_binding,
    )
    from codexia_manual_agent.workflow_runtime.standalone_process_v2 import (
        standalone_process_v2_capability_binding,
    )

    class Plugin:
        def codexia_pack_distribution(self):
            return {"schema_version": 1, "pack": pack_binding().to_dict(),
                    "workflows": [workflow_binding().to_dict()], "roles": [],
                    "capabilities": [standalone_process_v2_capability_binding().to_dict()]}

        def codexia_workflow_implementation(self, binding):
            if binding != workflow_binding().to_dict():
                raise ValueError("WORKFLOW_BINDING_CHANGED")
            return ControllerShellExecutionWorkflow()

        def codexia_completion_criterion(self, _binding):
            raise ValueError("SHELL_PLAN_DOES_NOT_CLAIM_COMPLETE_WORK")

    class Plugins:
        def get(self, plugin_id):
            if plugin_id != PROVIDER_REF:
                raise ValueError("PROVIDER_CHANGED")
            return Plugin()
    return Plugins()


def _selector():
    from codexia_manual_agent.standalone_work import StandaloneWorkSelector
    from codexia_manual_agent.workflow_runtime.controller_shell_execution_v1 import workflow_binding
    b = workflow_binding()
    return StandaloneWorkSelector(provider_ref=PROVIDER_REF, workflow_id=b.workflow_id, workflow_version=b.version)


def _store(journal: Path):
    from codexia_manual_agent.work_core import SqliteWorkStore
    return SqliteWorkStore(journal / "work.sqlite3")


def _attempt_store(journal: Path):
    from codexia_manual_agent.standalone_host import SqliteStandaloneProcessAttemptStore
    return SqliteStandaloneProcessAttemptStore(journal / "attempts.sqlite3")


def _host(port=None):
    from codexia_manual_agent.standalone_work import StandaloneWorkHost
    return StandaloneWorkHost(plugin_service=_plugins(), capability_port=port)


def _surface(store):
    from codexia_manual_agent.standalone_work import StandaloneWorkSurface
    return StandaloneWorkSurface(store)


def _caps_events(store, work_id: str):
    from codexia_manual_agent.capability_core import project_capability_needs, project_capability_handoffs
    ev = store.events(work_id)
    return project_capability_needs(ev), project_capability_handoffs(ev), ev


def _check_smoke_decision(store, work_id: str, workspace: Path):
    from codexia_manual_agent.workflow_runtime.controller_command_v1 import ControllerCommandDecision
    decision = ControllerCommandDecision.parse(store.snapshot(work_id).work.objective)
    expected = make_smoke_decision(workspace)
    if decision.to_json() != expected.to_json():
        raise ValueError("NOT_EXACT_SYNTHETIC_SMOKE_PLAN")
    return decision


def _validated_frontier(store, work_id: str, workspace: Path, *, reviewed: bool):
    from codexia_manual_agent.attention_core import project_attention_responses
    from codexia_manual_agent.capability_core import CapabilityNeedState
    from codexia_manual_agent.workflow_runtime.controller_shell_execution_v1 import parameters
    from codexia_manual_agent.workflow_runtime.standalone_process_v2 import standalone_process_v2_capability_binding
    from codexia_manual_agent.standalone_host import STANDALONE_PROCESS_HOST_ID
    decision = _check_smoke_decision(store, work_id, workspace)
    caps, handoffs, events = _caps_events(store, work_id)
    if len(caps) > MAX_STEPS or len(handoffs) > MAX_STEPS:
        raise ValueError("UNEXPECTED_CAPABILITY_CARDINALITY")
    if any(h.need_id not in {c.need.need_id for c in caps} for h in handoffs):
        raise ValueError("ORPHAN_CAPABILITY_HANDOFF")
    for h in handoffs:
        if h.host_id != STANDALONE_PROCESS_HOST_ID:
            raise ValueError("HANDOFF_WRONG_LOCAL_HOST")
    for index, c in enumerate(caps):
        if (c.need.binding != standalone_process_v2_capability_binding()
                or c.need.operation != "run"
                or c.need.to_dict()["parameters"] != parameters(decision.plan.steps[index])):
            raise ValueError("CAPABILITY_PLAN_DRIFT")
        related = [h for h in handoffs if h.need_id == c.need.need_id]
        if len(related) > 1:
            raise ValueError("DUPLICATE_CAPABILITY_HANDOFF")
        if index + 1 < len(caps) and c.state is not CapabilityNeedState.SUCCEEDED:
            raise ValueError("LATER_STEP_AFTER_NON_SUCCESS")
    if reviewed:
        answers = project_attention_responses(events)
        if len(answers) != 1 or answers[0].response_text != "APPROVE " + decision.plan.digest:
            raise ValueError("EXACT_PLAN_HUMAN_REVIEW_MISSING")
    return decision, caps, handoffs


def _status(journal: Path, workspace: Path, work_id: str) -> dict:
    if not (journal / "work.sqlite3").is_file():
        raise ValueError("WORK_JOURNAL_NOT_FOUND")
    store = _store(journal)
    decision, caps, handoffs = _validated_frontier(store, work_id, workspace, reviewed=False)
    attempts = []
    if (journal / "attempts.sqlite3").is_file():
        attempt_store = _attempt_store(journal)
        for handoff in handoffs:
            a = attempt_store.recover_for_handoff(handoff.handoff_id)
            attempts.append({"handoff": handoff.handoff_id,
                             "state": a.state.value if a else "MISSING",
                             "authority_consumed": a.authority_consumed if a else None,
                             "exit_code": a.observation.exit_code if a and a.observation else None})
    return {"status": "DW653_DURABLE_SMOKE_STATUS", "schema": SCHEMA,
            "work_id": work_id, "plan_sha256": decision.plan.digest,
            "steps": [c.state.value for c in caps], "handoffs": len(handoffs),
            "attempts": attempts, "work_events": len(store.events(work_id)),
            "source_is_synthetic": True, "external_sends": 0}


def _require_clean_journal(journal: Path):
    if journal.exists():
        raise ValueError("JOURNAL_ALREADY_EXISTS_NO_RESET_NO_RETRY")
    if not journal.parent.is_dir():
        raise ValueError("JOURNAL_PARENT_NOT_FOUND")


def prepare(journal: Path, workspace: Path) -> dict:
    _require_clean_journal(journal)
    if not workspace.is_dir():
        raise ValueError("WORKSPACE_NOT_FOUND")
    # Intentional single-use, isolated fixture: no GitHub, no model calls, no process execution.
    journal.mkdir()
    from codexia_manual_agent.standalone_work import StandaloneWorkSurface
    decision = make_smoke_decision(workspace)
    store = _store(journal)
    result = StandaloneWorkSurface(store).start(
        objective=decision.to_json(), selector=_selector(), host_factory=_host,
        source_id="dw653:v1:" + decision.plan.digest,
    )
    work_id = result["work"]["work_id"]
    _surface(store).advance(work_id, selector=_selector(), host_factory=_host, max_steps=1)
    return {"status": "DW653_SMOKE_PREPARED_NOT_APPROVED_NOT_EXECUTED",
            "work_id": work_id, "plan_sha256": decision.plan.digest,
            "steps": list(SMOKE_COMMANDS), "journal": str(journal),
            "source_is_synthetic": True, "process_launches": 0}


def authorize_review(journal: Path, workspace: Path, work_id: str) -> dict:
    store = _store(journal)
    decision, caps, handoffs = _validated_frontier(store, work_id, workspace, reviewed=False)
    if caps or handoffs:
        raise ValueError("REVIEW_AFTER_PROCESS_PHASE_FORBIDDEN")
    from codexia_manual_agent.attention_core import project_attention_responses
    if project_attention_responses(store.events(work_id)):
        raise ValueError("REVIEW_ALREADY_RECORDED")
    front = _surface(store).status(work_id)
    if front["yield"]["kind"] != "attention":
        raise ValueError("NOT_AT_HUMAN_REVIEW_FRONTIER")
    token = "REVIEW " + decision.plan.digest[:12]
    print("SYNTHETIC TWO-STEP PLAN, HUMAN REVIEW ONLY:", *SMOKE_COMMANDS, sep="\n",file=sys.stderr)
    if input(f"Type {token}: ").strip() != token:
        raise ValueError("REVIEW_DECLINED")
    _surface(store).answer(work_id, response_text="APPROVE " + decision.plan.digest)
    return {"status": "DW653_EXACT_SMOKE_PLAN_REVIEWED_NO_PROCESS_EFFECT",
            "work_id": work_id, "plan_sha256": decision.plan.digest}


def _port(workspace, journal, approved: bool, work_id: str, plan_sha: str, step: int):
    from codexia_manual_agent.standalone_host import DurableStandaloneProcessCapabilityPort
    from codexia_manual_agent.workflow_runtime.standalone_process_v2 import standalone_process_v2_capability_binding
    from codexia_manual_agent.workflow_runtime.controller_shell_execution_v1 import parameters
    decision = make_smoke_decision(workspace)
    if decision.plan.digest != plan_sha or not 1 <= step <= MAX_STEPS:
        raise ValueError("EXPLICIT_SHELL_SCOPE_PLAN_OR_STEP_MISMATCH")
    expected = parameters(decision.plan.steps[step - 1])
    return DurableStandaloneProcessCapabilityPort(
        workspace=workspace,
        binding=standalone_process_v2_capability_binding(),
        approved=approved,
        attempt_store=_attempt_store(journal),
        actor="local-human",
        reason=f"DW653 exact plan={plan_sha} work={work_id} step={step}",
        approved_shell_request=(work_id, expected) if approved else None,
    )


def drive_one(journal: Path, workspace: Path, work_id: str) -> dict:
    from codexia_manual_agent.capability_core import CapabilityNeedState
    store = _store(journal)
    decision, caps, handoffs = _validated_frontier(store, work_id, workspace, reviewed=True)
    if len(caps) == MAX_STEPS and all(c.state is CapabilityNeedState.SUCCEEDED for c in caps):
        return {"status": "ALL_STEPS_SUCCEEDED_NO_REPLAY", "work_id": work_id}
    if caps and caps[-1].state is not CapabilityNeedState.SUCCEEDED:
        if caps[-1].state is not CapabilityNeedState.PENDING:
            raise ValueError("LAST_STEP_NON_SUCCESS_STOP")
        if any(h.need_id == caps[-1].need.need_id for h in handoffs):
            raise ValueError("HANDOFF_PRESENT_RECONCILE_INSTEAD_OF_REDISPATCH")
    step = len(caps) if caps and caps[-1].state is CapabilityNeedState.PENDING else len(caps) + 1
    if not 1 <= step <= MAX_STEPS:
        raise ValueError("UNEXPECTED_STEP_INDEX")
    command = decision.plan.steps[step - 1].command
    token = f"EXECUTE {decision.plan.digest[:12]} STEP {step}"
    print(f"ONE DURABLE HOST ACTION. WORK={work_id}\nPLAN={decision.plan.digest}\nSTEP={step}\nCOMMAND={command}\n",file=sys.stderr)
    if input(f"Type {token}: ").strip() != token:
        raise ValueError("LOCAL_HOST_AUTHORIZATION_DECLINED")
    port = _port(workspace, journal, True, work_id, decision.plan.digest, step)
    surface = _surface(store)
    # At most one process effect per caller invocation: stop once current step has a handoff.
    for _ in range(3):
        caps_before, handoffs_before, _ = _caps_events(store, work_id)
        if len(handoffs_before) >= step:
            break
        surface.advance(work_id, selector=_selector(),
                        host_factory=lambda: _host(port), max_steps=1)
        caps_after, handoffs_after, _ = _caps_events(store, work_id)
        if len(caps_after) > step or len(handoffs_after) > step:
            raise ValueError("EXCESS_PROCESS_STEPS_ADMITTED")
        if len(handoffs_after) >= step:
            break
        if len(caps_before) == len(caps_after) and len(handoffs_before) == len(handoffs_after):
            break
    return _status(journal, workspace, work_id)


def reconcile(journal: Path, workspace: Path, work_id: str, *, resume_unconsumed: bool) -> dict:
    from codexia_manual_agent.capability_core import (
        CapabilityHostBridge, CapabilityHostRequest, CapabilityNeedState,
    )
    store = _store(journal)
    decision, caps, handoffs = _validated_frontier(store, work_id, workspace, reviewed=True)
    if not caps or not handoffs:
        raise ValueError("NO_DURABLE_HANDOFF_TO_RECONCILE")
    pending = [c for c in caps if c.state is CapabilityNeedState.PENDING]
    if len(pending) != 1:
        return _status(journal, workspace, work_id)
    cap = pending[0]
    related = [h for h in handoffs if h.need_id == cap.need.need_id]
    if len(related) != 1:
        raise ValueError("PENDING_HANDOFF_NOT_UNIQUE")
    handoff = related[0]
    if not (journal / "attempts.sqlite3").exists():
        raise ValueError("NO_ATTEMPT_DB_AFTER_HANDOFF_NO_REDISPATCH")
    attempts = _attempt_store(journal)
    attempt = attempts.recover_for_handoff(handoff.handoff_id)
    if attempt is None:
        raise ValueError("ATTEMPT_MISSING_AFTER_HANDOFF_NO_AUTO_CREATE")
    if resume_unconsumed:
        token = "RESUME " + decision.plan.digest[:12]
        if input(f"Type {token} to resume exact unconsumed attempt: ").strip() != token:
            raise ValueError("RESUME_DECLINED")
    port = _port(workspace, journal, True, work_id, decision.plan.digest, len(caps))
    outcome = port.reconcile(
        CapabilityHostRequest(handoff=handoff, need=cap),
        resume_unconsumed=resume_unconsumed,
    )
    if outcome is not None:
        CapabilityHostBridge(store).record_outcome(outcome, host_id=port.host_id)
    return _status(journal, workspace, work_id)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare-smoke", "review", "drive-one", "reconcile", "status"))
    parser.add_argument("--journal-dir", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--work-id")
    parser.add_argument("--resume-unconsumed", action="store_true")
    args = parser.parse_args(argv)
    journal = args.journal_dir.resolve()
    workspace = args.workspace.resolve()
    if args.action != "prepare-smoke" and not args.work_id:
        parser.error("--work-id is required unless preparing a fresh smoke")
    if args.action == "prepare-smoke":
        result = prepare(journal, workspace)
    elif args.action == "review":
        result = authorize_review(journal, workspace, args.work_id)
    elif args.action == "drive-one":
        result = drive_one(journal, workspace, args.work_id)
    elif args.action == "reconcile":
        result = reconcile(journal, workspace, args.work_id,
                           resume_unconsumed=args.resume_unconsumed)
    else:
        result = _status(journal, workspace, args.work_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"DW653_FAIL_CLOSED: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(2)

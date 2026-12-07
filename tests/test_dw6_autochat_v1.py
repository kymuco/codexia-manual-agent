"""No network / gh / CWA writes. Adversarial DW6.3 grant and stop cases."""
from __future__ import annotations

import json
import sys
import time
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import dw6_autochat_v1 as a

DIGEST = "1" * 64
NEXT_DIGEST = "2" * 64
HEAD = "a" * 40
NEXT_HEAD = "b" * 40
WORKER = "22222222-2222-4222-8222-222222222222"
NEW_WORKER = "33333333-3333-4333-8333-333333333333"
CONTROLLER = "44444444-4444-4444-8444-444444444444"
NEW_CONTROLLER = "55555555-5555-4555-8555-555555555555"
PR60 = 60
PREFIXES = ("src/adaptive_reservoir/benchmarks/", "tests/benchmarks/")


def plan(digest=DIGEST):
    return {"project": "adaptive-reservoir", "repo": "kymuco/adaptive-reservoir",
            "worker_conversation": "11111111-1111-4111-8111-111111111111",
            "proposal_message_id": WORKER, "plan_sha256": digest,
            "base_sha": "c" * 40 if digest == DIGEST else HEAD,
            "branch": "codexia/adaptive-reservoir-" + digest[:12],
            "base_branch": "codexia/adaptive-reservoir-prior" if digest == DIGEST
                           else "codexia/adaptive-reservoir-" + DIGEST[:12]}


def observation(status="CI_PASSED", sha=HEAD, pr=PR60):
    return {"status": status, "pr_number": pr,
            "url": f"https://github.com/kymuco/adaptive-reservoir/pull/{pr}",
            "head_sha": sha,
            "workflow_runs": [{"id": 54321, "status": "completed", "conclusion": "success"}]
                             if status in ("CI_PASSED", "CI_FAILED") else [],
            "failed_steps": []}


def runtime(next_action="idle", worker_id=WORKER, controller_id=CONTROLLER):
    binding = SimpleNamespace(repo="kymuco/adaptive-reservoir",
                              worker_conversation=plan()["worker_conversation"],
                              controller_conversation="99999999-9999-4999-8999-999999999999",
                              project="adaptive-reservoir")
    registry = SimpleNamespace(require_ready=lambda project: binding)
    client = object()
    def probe(**kw):
        return {"project": "adaptive-reservoir", "next_action": next_action,
                "work_id": None, "controller_phase": "ready",
                "worker_message_id": worker_id, "controller_message_id": controller_id,
                "worker_advanced": next_action == "interpret"}
    return registry, client, probe


def grant(directory: Path, *, phase="check_ci", expires=None,
          max_drafts=2, max_worker_turns=3):
    now = int(time.time())
    payload = {
        "project": "adaptive-reservoir", "repo": "kymuco/adaptive-reservoir",
        "worker_conversation": plan()["worker_conversation"],
        "initial_plan_sha256": DIGEST,
        "initial_worker_message_id": WORKER,
        "initial_controller_message_id": CONTROLLER,
        "allowed_prefixes": list(PREFIXES), "max_drafts": max_drafts,
        "max_worker_turns": max_worker_turns,
        "created_unix": now, "expires_unix": expires if expires is not None else now + 3600,
        "policy": "new-files-only;draft-pr-only;ci-only;no-merge;no-local-shell",
    }
    state = {
        "schema": a.VERSION, "grant": payload,
        "grant_sha256": a._sha(a._canonical(payload)),
        "phase": phase, "active_plan_sha256": DIGEST,
        "active_head_sha": HEAD, "active_pr_number": PR60,
        "expected_worker_message_id": WORKER,
        "expected_controller_message_id": CONTROLLER,
        "previous_branch": plan()["base_branch"],
        "worker_turns": 0, "drafts_created": 0, "history": [],
    }
    a._atomic_new(a._state_path(directory), state)
    return state


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(a.gate, "_read_plan", lambda directory, digest: plan(digest))
    monkeypatch.setattr(a.gate, "check", lambda **kw: observation("CI_PASSED"))
    return tmp_path


def invoke(directory, **kw):
    return a.step(directory=directory, registry_path=Path("unused.db"),
                  store_path=Path("unused-work.db"), auth_file=Path("unused-auth.json"),
                  supervisor_file=Path("supervisor.py"), **kw)


def test_initial_scope_confirmation_is_required(setup, monkeypatch):
    d = setup
    monkeypatch.setattr(a, "_load_runtime", lambda *args: runtime())
    with pytest.raises(a.AutochatStop, match="DECLINED"):
        a.authorize(directory=d, registry_path=Path("r"), store_path=Path("s"),
                    auth_file=Path("a"), project="adaptive-reservoir",
                    initial_plan_sha256=DIGEST, prefixes=PREFIXES, max_drafts=2,
                    max_worker_turns=3, hours=12,
                    confirm=lambda prompt: "NO")
    assert not a._state_path(d).exists()
    accepted = a.authorize(
        directory=d, registry_path=Path("r"), store_path=Path("s"),
        auth_file=Path("a"), project="adaptive-reservoir",
        initial_plan_sha256=DIGEST, prefixes=PREFIXES, max_drafts=2,
        max_worker_turns=3, hours=12,
        confirm=lambda prompt: prompt.replace("Type ", "").removesuffix(": "),
    )
    assert accepted["status"] == "AUTONOMY_DELEGATED_NOT_RUNNING"
    assert a._read_state(d)["phase"] == "check_ci"


def test_pending_ci_read_only_no_model_sends(setup, monkeypatch):
    d = setup
    grant(d)
    monkeypatch.setattr(a.gate, "check", lambda **kw: observation("CI_PENDING"))
    def no_cwa(*args):
        raise AssertionError("CWA used")
    monkeypatch.setattr(a, "_load_runtime", no_cwa)
    result = invoke(d)
    assert result["status"] == "CI_PENDING"
    assert a._read_state(d)["phase"] == "check_ci"


def test_successful_ci_becomes_one_durable_handoff(setup):
    d = setup
    grant(d)
    assert invoke(d)["status"] == "CI_TERMINAL_VERIFIED"
    state = a._read_state(d)
    assert state["phase"] == "worker_resume"
    assert state["ci_evidence"]["workflow_runs"][0]["id"] == 54321


def test_ci_head_drift_blocks_before_sends(setup, monkeypatch):
    d = setup
    grant(d)
    monkeypatch.setattr(a.gate, "check", lambda **kw: observation(sha=NEXT_HEAD))
    with pytest.raises(a.AutochatStop, match="PR_HEAD_CHANGED"):
        invoke(d)
    assert a._read_state(d)["phase"] == "check_ci"


def test_ci_terminal_without_completed_runs_is_not_admitted(setup, monkeypatch):
    d = setup
    grant(d)
    malformed = observation()
    malformed["workflow_runs"] = []
    monkeypatch.setattr(a.gate, "check", lambda **kw: malformed)
    with pytest.raises(a.AutochatStop, match="INCOMPLETE"):
        invoke(d)


def test_in_flight_phase_stops_without_retry(setup):
    d = setup
    grant(d, phase="worker_send_admitted")
    with pytest.raises(a.AutochatStop, match="IN_FLIGHT_EFFECT"):
        invoke(d)
    assert a._read_state(d)["phase"] == "worker_send_admitted"


def test_expired_delegation_stops_before_calls(setup):
    d = setup
    grant(d, expires=int(time.time()) - 1)
    with pytest.raises(a.AutochatStop, match="DELEGATION_EXPIRED"):
        invoke(d)


def test_grant_integrity_checked_before_gh_calls(setup):
    d = setup
    grant(d)
    path = a._state_path(d)
    obj = json.loads(path.read_text())
    obj["grant"]["max_drafts"] = 99
    path.write_text(json.dumps(obj))
    with pytest.raises(a.AutochatStop, match="GRANT_TAMPERED"):
        invoke(d)


def test_worker_moved_while_ci_pending_never_resends(setup, monkeypatch):
    d = setup
    grant(d, phase="worker_resume")
    a._save(d, {**a._read_state(d), "ci_evidence": observation()})
    result = invoke(d, runtime_factory=lambda *args: runtime(worker_id=NEW_WORKER))
    assert result == {"status": "BLOCKED", "reason": "WORKER_OR_CONTROLLER_ADVANCED_EXTERNALLY"}
    assert a._read_state(d)["phase"] == "blocked"


def test_autonomous_worker_controller_prepare_publish_loop(setup, monkeypatch):
    d = setup
    grant(d)
    calls = []
    fake = {"frontier": "idle", "worker": WORKER, "controller": CONTROLLER}
    binding = runtime()[0].require_ready("adaptive-reservoir")
    registry = SimpleNamespace(require_ready=lambda project: binding)
    client = object()
    def probe(**_):
        return {"project": "adaptive-reservoir", "next_action": fake["frontier"],
                "worker_message_id": fake["worker"],
                "controller_message_id": fake["controller"],
                "controller_phase": "ready", "work_id": None,
                "worker_advanced": fake["frontier"] == "interpret"}
    def current_latest(_, convo):
        if convo == binding.worker_conversation:
            if fake["worker"] == WORKER:
                return SimpleNamespace(message_id=WORKER, text="previous Worker output")
            return SimpleNamespace(
                message_id=NEW_WORKER, text=json.dumps({
                    "base_sha": HEAD,
                    "files": [{"path":"src/adaptive_reservoir/benchmarks/next_stage.py",
                               "content":"x = 42\n"}],
                    "summary":"next stage"}),
            )
        return SimpleNamespace(message_id=fake["controller"], text="no commands")

    class FakeStore:
        def __init__(self, _): pass
        def arm(self, **kw):
            calls.append("arm")
            fake["frontier"] = "continue_worker"

    def advance(**kw):
        if kw["requested"] == "continue_worker":
            calls.append("worker_send")
            fake["worker"] = NEW_WORKER
            fake["frontier"] = "interpret"
            return {"status": "WORKER_CONTINUED_READBACK_VERIFIED",
                    "worker_message_id": NEW_WORKER}
        calls.append("controller_send")
        fake["controller"] = NEW_CONTROLLER
        fake["frontier"] = "idle"
        return {"decision": "no_commands", "steps":0,
                "controller_message_id": NEW_CONTROLLER}

    modules = {
        "tools.dw_codexia_controller_command_v1": {"_latest": current_latest},
        "tools.dw6_governed_work_loop_v1": {"advance": advance, "probe": probe},
        "tools.dw6_worker_continuation_v1": {
            "_goal": lambda v: v if 5 <= len(v) <= 500 else (_ for _ in ()).throw(ValueError()),
            "_frontier": lambda **kw: None,
            "WorkerContinuationStore": FakeStore,
        },
    }
    for name, attrs in modules.items():
        module = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(module, key, value)
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(a, "_validate_gate_plan", lambda *args, **kw: plan())
    monkeypatch.setattr(a.gate, "_read_plan", lambda directory, digest: plan(digest))
    monkeypatch.setattr(a.gate, "prepare", lambda **kw: (
        calls.append("prepare") or {"status": "REVIEW_REQUIRED_NO_GITHUB_WRITES",
                                    "plan_sha256": NEXT_DIGEST}))
    monkeypatch.setattr(a.gate, "publish", lambda **kw: (
        calls.append("publish") or {"status": "DRAFT_PR_CREATED", "pr_number": 61}))
    monkeypatch.setattr(a.gate, "_get_head", lambda api, repo, branch: NEXT_HEAD)
    monkeypatch.setattr(a.gate, "check", lambda **kw: observation("CI_PASSED"))
    runtime_factory = lambda *args: (registry, client, probe)
    common = {"runtime_factory": runtime_factory}
    assert invoke(d, **common)["status"] == "CI_TERMINAL_VERIFIED"
    assert invoke(d, **common)["status"] == "WORKER_VERIFIED"
    assert invoke(d, **common)["status"] == "CONTROLLER_VERIFIED_NO_COMMANDS"
    assert invoke(d, **common)["status"] == "NEXT_PLAN_PREPARED"
    assert invoke(d, **common)["status"] == "DRAFT_PR_CREATED"
    final = a._read_state(d)
    assert final["active_plan_sha256"] == NEXT_DIGEST
    assert final["active_pr_number"] == 61
    assert final["drafts_created"] == 1
    assert final["worker_turns"] == 1
    assert final["phase"] == "check_ci"
    assert calls == ["arm", "worker_send", "controller_send", "prepare", "publish"]


def test_lock_conflict_stops_second_driver(setup):
    d = setup
    grant(d)
    with a._lock(d):
        with pytest.raises(a.AutochatStop, match="DRIVER_LOCK_EXISTS"):
            with a._lock(d):
                pass


def test_steps_cap_and_pending_returns(setup, monkeypatch):
    d = setup
    grant(d)
    monkeypatch.setattr(a.gate, "check", lambda **kw: observation("CI_PENDING"))
    slept = []
    result = a.drive(directory=d, registry_path=Path("x"), store_path=Path("y"),
                     auth_file=Path("z"), supervisor_file=Path("f"),
                     max_steps=3, poll_s=1, model="gpt-6", effort="high",
                     sleep=lambda seconds: slept.append(seconds))
    assert result["steps"] == 3
    assert slept == [1, 1]


def test_complete_json_after_verified_controller(setup, monkeypatch):
    d = setup
    state = grant(d, phase="prepare", max_drafts=2)
    state.update(last_worker_id=NEW_WORKER,
                 expected_controller_message_id=NEW_CONTROLLER)
    a._save(d,state)
    binding = runtime()[0].require_ready("adaptive-reservoir")
    registry = SimpleNamespace(require_ready=lambda project: binding)
    client = object()
    module = types.ModuleType("tools.dw_codexia_controller_command_v1")
    module._latest = lambda client, conversation: SimpleNamespace(
        message_id=NEW_WORKER, text='{"kind":"complete","reason":"done"}')
    monkeypatch.setitem(sys.modules, module.__name__, module)
    result = invoke(d, runtime_factory=lambda *args: (
        registry, client, lambda **kw: {
            "next_action":"idle", "worker_message_id":NEW_WORKER,
            "controller_message_id":NEW_CONTROLLER}))
    assert result["status"] == "COMPLETE"
    assert result["reason"] == "GOAL_COMPLETED"


def test_failed_ci_handoff_contains_run_id_without_overflow(setup):
    d = setup
    grant(d, phase="worker_resume")
    state = a._read_state(d)
    failures = [{"job": "Python 3.11" * 20, "step": "long error" * 20}]
    state["ci_evidence"] = {**observation("CI_FAILED"), "failed_steps": failures}
    text = a._short_ci_task(state)
    assert "CI_FAILED" in text and "54321" in text
    assert len(text) <= 500


def test_ci_recheck_after_terminal_snapshot_prevents_stale_send(setup, monkeypatch):
    d = setup
    grant(d, phase="worker_resume")
    a._save(d, {**a._read_state(d), "ci_evidence": observation("CI_PASSED")})
    monkeypatch.setattr(a.gate, "check", lambda **kw: observation("CI_PENDING"))
    def no_runtime(*args):
        raise AssertionError("Worker was sent despite changed CI")
    result = invoke(d, runtime_factory=no_runtime)
    assert result["reason"] == "CI_EVIDENCE_CHANGED_BEFORE_HANDOFF"
    assert a._read_state(d)["phase"] == "blocked"


def test_max_worker_turns_is_enforced_before_arm(setup):
    d = setup
    grant(d, phase="worker_resume", max_worker_turns=1)
    state = a._read_state(d)
    state.update(ci_evidence=observation(), worker_turns=1)
    a._save(d, state)
    result = invoke(d, runtime_factory=lambda *args: runtime())
    assert result["reason"] == "WORKER_TURN_BUDGET_EXHAUSTED"
    assert a._read_state(d)["phase"] == "blocked"


def test_draft_budget_blocks_worker_proposal_without_github_write(setup, monkeypatch):
    d = setup
    grant(d, phase="prepare", max_drafts=0)
    state = a._read_state(d)
    state.update(last_worker_id=NEW_WORKER,
                 expected_controller_message_id=NEW_CONTROLLER)
    a._save(d, state)
    binding = runtime()[0].require_ready("adaptive-reservoir")
    registry = SimpleNamespace(require_ready=lambda project: binding)
    fake_worker = types.ModuleType("tools.dw_codexia_controller_command_v1")
    fake_worker._latest = lambda client, cid: SimpleNamespace(
        message_id=NEW_WORKER,
        text=json.dumps({"base_sha":HEAD,"files":[{
            "path":"src/adaptive_reservoir/benchmarks/next_stage.py",
            "content":"x=1"}]}))
    monkeypatch.setitem(sys.modules, fake_worker.__name__, fake_worker)
    def forbid_prepare(**kw):
        raise AssertionError("unexpected GitHub prepare")
    monkeypatch.setattr(a.gate, "prepare", forbid_prepare)
    result = invoke(d, runtime_factory=lambda *args: (
        registry, object(), lambda **kw: {
            "next_action": "idle", "worker_message_id": NEW_WORKER,
            "controller_message_id": NEW_CONTROLLER}))
    assert result["reason"] == "DRAFT_PR_BUDGET_EXHAUSTED"
    assert a._read_state(d)["phase"] == "blocked"

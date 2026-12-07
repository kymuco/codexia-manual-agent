"""Exact one-time DW6.4 armed-only recovery; zero online sends/writes in tests."""
from __future__ import annotations

import time
import types
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import dw6_unified_armed_recover_v1 as r
from tools import dw6_unified_work_v1 as u

WORKER_TEXT = "existing worker answer"
CONTROLLER_TEXT = "controller no_commands"
TASK = "CI PASS: continue existing TDNR plan"
NEW_WORKER = "8" * 8 + "-1234-1234-1234-123456789012"


def ci():
    return {"status": "CI_PASSED", "pr_number": 62,
            "head_sha": r.EXPECTED_HEAD,
            "url": "https://github.com/kymuco/adaptive-reservoir/pull/62",
            "workflow_runs": [{"id": 44913954174, "status": "completed",
                               "conclusion": "success"}], "failed_steps": []}


def save(tmp_path, **changes):
    grant = {"project": "adaptive-reservoir", "repo": "kymuco/adaptive-reservoir",
             "worker_conversation": "6b0011be-d220-83ed-8394-e802d22cc395",
             "expires_unix": int(time.time()) + 3600,
             "max_drafts": 3, "max_worker_turns": 12,
             "max_repairs_per_pr": 2,
             "allowed_prefixes": ["src/adaptive_reservoir/benchmarks/",
                                   "tests/benchmarks/"]}
    state = {"schema": u.SCHEMA, "grant": grant,
             "grant_sha256": u.a._sha(u.a._canonical(grant)),
             "phase": "worker_send_admitted", "mode": "stage",
             "active_plan_sha256": r.EXPECTED_PLAN,
             "active_pr_number": 62,
             "active_head_sha": r.EXPECTED_HEAD,
             "active_branch": "codexia/adaptive-reservoir-de6ee4abdcc1",
             "base_branch": "codexia/adaptive-reservoir-a8807d84a183",
             "expected_worker_id": r.EXPECTED_WORKER,
             "expected_controller_id": r.EXPECTED_CONTROLLER,
             "worker_turns": 0, "drafts_created": 0, "repairs_on_pr": 0,
             "history": [], "ci_evidence": ci(),
             "pending_plan_sha256": None}
    state.update(changes)
    u.a._atomic_new(u._path(tmp_path), u._seal(state))
    return state


def fixture(tmp_path, monkeypatch):
    save(tmp_path)
    monkeypatch.setattr(r, "EXPECTED_GRANT", u._read(tmp_path)["grant_sha256"])
    monkeypatch.setattr(u, "_ci", lambda *args: ci())
    monkeypatch.setattr(u, "_task", lambda *args: TASK)
    worker = SimpleNamespace(message_id=r.EXPECTED_WORKER, text=WORKER_TEXT)
    controller = SimpleNamespace(message_id=r.EXPECTED_CONTROLLER,
                                 text=CONTROLLER_TEXT)
    binding = SimpleNamespace(project="adaptive-reservoir",
                              repo="kymuco/adaptive-reservoir",
                              worker_conversation="worker_conversation_id",
                              controller_conversation="controller_conversation_id")
    # Installed grant uses the long production conversation ID.
    binding.worker_conversation = "6b0011be-d220-83ed-8394-e802d22cc395"
    frontier = {"next_action": "continue_worker", "worker_continuation_phase": "armed",
                "worker_task_sha256": u.a._sha(TASK),
                "work_id": None, "controller_phase": "ready", "worker_advanced": False,
                "worker_message_id": r.EXPECTED_WORKER,
                "controller_message_id": r.EXPECTED_CONTROLLER}
    latest = lambda client, conversation: worker if conversation == binding.worker_conversation else controller
    registry = SimpleNamespace(require_ready=lambda _: binding)
    runtime = lambda *_: (registry, object(), lambda **kw: frontier)
    record = {"project": "adaptive-reservoir", "phase": "armed",
              "controller_message_id": r.EXPECTED_CONTROLLER,
              "worker_message_id": r.EXPECTED_WORKER,
              "controller_sha256": u.a._sha(CONTROLLER_TEXT),
              "worker_sha256": u.a._sha(WORKER_TEXT),
              "task": TASK, "task_sha256": u.a._sha(TASK),
              "result_worker_message_id": None}
    store = lambda registry: SimpleNamespace(latest=lambda _: record)
    opts = {"directory": tmp_path, "registry_path": Path("registry"),
            "store_path": Path("work"), "auth_file": Path("auth"),
            "api": object(), "runtime_factory": runtime, "latest_fn": latest,
            "continuation_store_factory": store, "goal_fn": lambda s: s}
    return opts, record, frontier


def test_inspect_exact_live_armed_frontier_is_read_only(tmp_path, monkeypatch):
    kw, _, _ = fixture(tmp_path, monkeypatch)
    before = u._path(tmp_path).read_bytes()
    result = r.inspect(**kw)
    assert result["status"] == "EXACT_ARMED_FRONTIER_RECOVERABLE_NO_SEND"
    assert len(result["proof_sha256"]) == 64
    assert result["worker_sends"] == 0
    assert before == u._path(tmp_path).read_bytes()
    assert not r._claim_path(tmp_path).exists()


@pytest.mark.parametrize("change", [
    {"phase": "check_ci"}, {"phase": "interpret"},
    {"worker_turns": 1}, {"drafts_created": 1},
    {"repairs_on_pr": 1}, {"history": [{"kind": "new_draft"}]},
    {"active_head_sha": "bad"}, {"expected_worker_id": "bad"},
    {"mode": "repair"}, {"pending_plan_sha256": "z" * 64},
])
def test_unexpected_incident_state_denied(tmp_path, monkeypatch, change):
    kw, _, _ = fixture(tmp_path, monkeypatch)
    s = u._read(tmp_path)
    u.a._atomic_update(u._path(tmp_path), u._seal({**s, **change}))
    with pytest.raises(r.ArmedRecoveryStop, match="EXACT_ONE_TIME"):
        r.inspect(**kw)


def test_expired_grant_denied(tmp_path, monkeypatch):
    kw, _, _ = fixture(tmp_path, monkeypatch)
    s = u._read(tmp_path)
    g = {**s["grant"], "expires_unix": int(time.time()) - 1}
    # Still a consistent audit digest for this fixture.
    monkeypatch.setattr(r, "EXPECTED_GRANT", u.a._sha(u.a._canonical(g)))
    u.a._atomic_update(u._path(tmp_path), u._seal({**s, "grant": g,
                                                     "grant_sha256": r.EXPECTED_GRANT}))
    with pytest.raises(r.ArmedRecoveryStop, match="EXPIRED"):
        r.inspect(**kw)


@pytest.mark.parametrize("field,value", [
    ("phase", "send_admitted"),
    ("phase", "verified"),
    ("task", "DIFFERENT TASK"),
    ("controller_message_id", "CHANGED"),
    ("result_worker_message_id", "result-id"),
])
def test_missing_or_changed_durable_armed_grant_denied(tmp_path, monkeypatch, field, value):
    kw, record, _ = fixture(tmp_path, monkeypatch)
    record[field] = value
    with pytest.raises(r.ArmedRecoveryStop, match="DW6_ARMED_GRANT_CONTENT_MISMATCH"):
        r.inspect(**kw)


@pytest.mark.parametrize("change", [
    {"next_action": "idle"},
    {"worker_continuation_phase": "send_admitted"},
    {"worker_message_id": "changed"},
    {"worker_advanced": True},
])
def test_changed_chat_frontier_denied(tmp_path, monkeypatch, change):
    kw, _, frontier = fixture(tmp_path, monkeypatch)
    frontier.update(change)
    with pytest.raises(r.ArmedRecoveryStop, match="NOT_EXACTLY_ARMED"):
        r.inspect(**kw)


def test_ci_changed_denied(tmp_path, monkeypatch):
    kw, _, _ = fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(u, "_ci", lambda *args: {**ci(), "status": "CI_FAILED"})
    with pytest.raises(r.ArmedRecoveryStop, match="CI_EVIDENCE_CHANGED"):
        r.inspect(**kw)


def test_no_confirmation_does_not_claim_or_send(tmp_path, monkeypatch):
    kw, _, _ = fixture(tmp_path, monkeypatch)
    sent = []
    result = {**kw, "supervisor_file": Path("supervisor"),
              "model": "gpt-6", "effort": "high",
              "confirm": lambda _: "NO",
              "advance_fn": lambda **kw: sent.append(kw)}
    with pytest.raises(r.ArmedRecoveryStop, match="NOT_CONFIRMED"):
        r.recover(**result)
    assert sent == []
    assert not r._claim_path(tmp_path).exists()


def test_once_verified_forward_to_interpret_and_never_replays(tmp_path, monkeypatch):
    kw, _, _ = fixture(tmp_path, monkeypatch)
    called = []
    def advance_fn(**args):
        assert r._claim_path(tmp_path).is_file()  # fence precedes send
        assert args["requested"] == "continue_worker"
        called.append(1)
        return {"status": "WORKER_CONTINUED_READBACK_VERIFIED",
                "worker_message_id": NEW_WORKER}
    args = {**kw, "supervisor_file": Path("supervisor"),
            "model": "gpt-6", "effort": "high",
            "confirm": lambda prompt: prompt.replace("Type ", "").rstrip(": "),
            "advance_fn": advance_fn}
    response = r.recover(**args)
    assert response["next_unified_phase"] == "interpret"
    assert response["worker_message_id"] == NEW_WORKER
    assert called == [1]
    state = u._read(tmp_path)
    assert state["phase"] == "interpret" and state["worker_turns"] == 1
    assert state["last_worker_id"] == NEW_WORKER
    assert r._claim_path(tmp_path).is_file()
    with pytest.raises(r.ArmedRecoveryStop):
        r.recover(**args)
    assert called == [1]


def test_model_error_after_claim_cannot_be_replayed(tmp_path, monkeypatch):
    kw, _, _ = fixture(tmp_path, monkeypatch)
    called = []
    def advance_fn(**args):
        assert r._claim_path(tmp_path).exists()
        called.append(1)
        raise RuntimeError("ambiguous transport")
    args = {**kw, "supervisor_file": Path("sup"),
            "model": "gpt-6", "effort": "high",
            "confirm": lambda prompt: prompt.replace("Type ", "").rstrip(": "),
            "advance_fn": advance_fn}
    with pytest.raises(RuntimeError, match="ambiguous transport"):
        r.recover(**args)
    assert u._read(tmp_path)["phase"] == "worker_send_admitted"
    assert r._claim_path(tmp_path).is_file()
    with pytest.raises(r.ArmedRecoveryStop, match="ALREADY_CLAIMED"):
        r.recover(**args)
    assert called == [1]


def test_changed_proof_during_confirmation_denied(tmp_path, monkeypatch):
    kw, _, _ = fixture(tmp_path, monkeypatch)
    def confirm(prompt):
        s = u._read(tmp_path)
        u.a._atomic_update(u._path(tmp_path), u._seal({**s, "ci_evidence": {**ci(), "created": "NEW"}}))
        return prompt.replace("Type ", "").rstrip(": ")
    args = {**kw, "supervisor_file": Path("sup"),
            "model": "gpt-6", "effort": "high", "confirm": confirm,
            "advance_fn": lambda **args: pytest.fail("must not send")}
    with pytest.raises(r.ArmedRecoveryStop, match="CI_EVIDENCE_CHANGED"):
        r.recover(**args)
    assert not r._claim_path(tmp_path).exists()


def test_worker_send_regression_uses_raw_frontier_after_arming(tmp_path, monkeypatch):
    """Specifically catch the old DW6.3 _probe / continue_worker mismatch."""
    s = save(tmp_path)
    s = u._read(tmp_path)
    s["phase"] = "worker_resume"
    u.a._atomic_update(u._path(tmp_path), u._seal(s))
    binding = SimpleNamespace(project="adaptive-reservoir", repo="kymuco/adaptive-reservoir",
                              worker_conversation="6b0011be-d220-83ed-8394-e802d22cc395", controller_conversation="c")
    registry = SimpleNamespace(require_ready=lambda _: binding)
    worker = SimpleNamespace(message_id=r.EXPECTED_WORKER, text=WORKER_TEXT)
    controller = SimpleNamespace(message_id=r.EXPECTED_CONTROLLER, text=CONTROLLER_TEXT)
    module_latest = types.ModuleType("tools.dw_codexia_controller_command_v1")
    module_latest._latest = lambda client, conv: worker if conv == binding.worker_conversation else controller
    module_worker = types.ModuleType("tools.dw6_worker_continuation_v1")
    module_worker._frontier = lambda **kw: None
    class WorkerStore:
        def __init__(self, registry): pass
        def arm(self, **kwargs): calls.append("arm")
    module_worker.WorkerContinuationStore = WorkerStore
    module_governed = types.ModuleType("tools.dw6_governed_work_loop_v1")
    module_governed.probe = lambda **kw: {**observed, "next_action": "continue_worker",
                                        "worker_continuation_phase": "armed"}
    module_governed.advance = lambda **kw: {"status": "WORKER_CONTINUED_READBACK_VERIFIED",
                                          "worker_message_id": NEW_WORKER}
    monkeypatch.setitem(sys.modules, module_latest.__name__, module_latest)
    monkeypatch.setitem(sys.modules, module_worker.__name__, module_worker)
    monkeypatch.setitem(sys.modules, module_governed.__name__, module_governed)
    monkeypatch.setattr(u.a, "_probe", lambda *args: pytest.fail("old bad _probe invoked"))
    calls = []
    observed = {"next_action": "idle", "work_id": None,
                "worker_message_id": r.EXPECTED_WORKER,
                "controller_message_id": r.EXPECTED_CONTROLLER,
                "controller_phase": "ready"}
    result = u._worker_send(s=s, directory=tmp_path, registry=registry, client=object(),
                            observed=observed, store_path=Path("store"),
                            auth_file=Path("auth"), supervisor_file=Path("sup"),
                            model="gpt-6", effort="high", task=TASK)
    assert result["status"] == "WORKER_VERIFIED"
    assert calls == ["arm"]
    assert u._read(tmp_path)["phase"] == "interpret"

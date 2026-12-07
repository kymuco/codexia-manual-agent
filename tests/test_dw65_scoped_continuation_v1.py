"""Offline, network-free boundary tests for the first DW6.5 exact-file epoch."""
from __future__ import annotations

import contextlib
import json
import sys
import types
from copy import deepcopy
from pathlib import Path

import pytest

from tools import dw65_scoped_continuation_v1 as scope
from tools import dw65_scoped_runtime_v1 as runtime


@pytest.fixture
def fx(tmp_path, monkeypatch):
    ci = {"status": "CI_PASSED", "head_sha": scope.EXPECTED_SOURCE_HEAD,
          "pr_number": scope.EXPECTED_SOURCE_PR,
          "workflow_runs": [{"id": 45014675849, "status": "completed", "conclusion": "success"}],
          "url": "https://github.com/kymuco/adaptive-reservoir/pull/65"}
    source = {
        "state_sha256": scope.EXPECTED_SOURCE_STATE_SHA,
        "grant_sha256": scope.EXPECTED_SOURCE_GRANT,
        "phase": "blocked", "mode": "stage",
        "reason": "NEXT_STAGE_FILE_POLICY:PATH_OUTSIDE_ALLOWLIST",
        "active_pr_number": scope.EXPECTED_SOURCE_PR,
        "active_head_sha": scope.EXPECTED_SOURCE_HEAD,
        "active_plan_sha256": "1e4425741292d31bf6f46fa72ee67e6567d294a9c003bb51456c49da0cbfef99",
        "active_branch": "codexia/adaptive-reservoir-1e4425741292",
        "base_branch": "codexia/adaptive-reservoir-a293d0b332f5",
        "last_worker_id": scope.EXPECTED_SOURCE_WORKER,
        "expected_controller_id": scope.EXPECTED_SOURCE_CONTROLLER,
        "pending_plan_sha256": None, "drafts_created": 2,
        "repairs_on_pr": 1, "worker_turns": 8,
        "ci_evidence": ci,
        "history": [{"kind": "stage_declared_complete", "pr_number": 65,
                     "head_sha": scope.EXPECTED_SOURCE_HEAD}],
        "grant": {"project": "adaptive-reservoir",
                  "repo": "kymuco/adaptive-reservoir",
                  "worker_conversation": "worker-chat",
                  "program_goal": "TDNR-01: reproducible drift/noise study against paired baselines, with holdout and honest negative results",
                  "allowed_prefixes": ["src/adaptive_reservoir/benchmarks/", "tests/benchmarks/"]}
    }
    proposal = {"base_sha": scope.EXPECTED_SOURCE_HEAD,
                "title": "TDNR-01 Stage 4C: Frozen Execution and Independent Review Protocol",
                "summary": "Document frozen execution and independent review protocol",
                "files": [{"path": scope.TARGET_PATH, "content": "# Frozen execution\nReview protocol.\n"}]}
    worker = types.SimpleNamespace(message_id=scope.EXPECTED_SOURCE_WORKER,
                                   role="assistant", text=json.dumps(proposal))
    controller = types.SimpleNamespace(message_id=scope.EXPECTED_SOURCE_CONTROLLER,
                                       role="assistant", text="Controller: no_commands")
    binding = types.SimpleNamespace(project="adaptive-reservoir", repo="kymuco/adaptive-reservoir",
                                    worker_conversation="worker-chat", controller_conversation="controller-chat")
    registry = types.SimpleNamespace(require_ready=lambda project: binding)
    client = object()
    observed = {"next_action": "idle", "work_id": None,
                "controller_phase": "ready", "worker_message_id": worker.message_id,
                "controller_message_id": controller.message_id}
    def latest(_client, conv):
        return worker if conv == "worker-chat" else controller
    mod = types.ModuleType("tools.dw_codexia_controller_command_v1")
    mod._latest = latest
    monkeypatch.setitem(sys.modules, "tools.dw_codexia_controller_command_v1", mod)
    monkeypatch.setattr(scope.parent, "_read", lambda _: source)
    monkeypatch.setattr(scope.parent, "_ci", lambda *_args, **_kwargs: ci)
    monkeypatch.setattr(scope.parent.a, "_lock", lambda _: contextlib.nullcontext())
    probe = lambda **kw: observed
    factory = lambda r,a: (registry,client,probe)
    kw = {"directory": tmp_path, "registry_path": tmp_path/"registry.sqlite3",
          "store_path": tmp_path/"work.sqlite3", "auth_file": tmp_path/"auth.json",
          "runtime_factory": factory, "api": object()}
    return types.SimpleNamespace(kw=kw, s=source, ci=ci, worker=worker,
                                 controller=controller, observed=observed,
                                 proposal=proposal, binding=binding, directory=tmp_path)


def _set_worker(fx):
    fx.worker.text = json.dumps(fx.proposal)


def test_inspect_read_only_with_exact_pr65_proof(fx):
    out = scope.inspect(**fx.kw)
    assert out["status"] == "STAGE4C_SCOPED_CONTINUATION_READY_NO_SEND"
    assert len(out["proof_sha256"]) == 64
    assert out["allowed_paths"] == [scope.TARGET_PATH]
    assert out["model_sends"] == out["github_writes"] == out["state_writes"] == 0
    assert not runtime._path(fx.directory).exists()


def test_reject_wrong_source_frontier(fx):
    fx.s["phase"] = "worker_resume"
    with pytest.raises(scope.ScopeStop, match="EXPECTED_TERMINAL"):
        scope.inspect(**fx.kw)


def test_reject_source_digest_change(fx):
    fx.s["state_sha256"] = "0"*64
    with pytest.raises(scope.ScopeStop, match="EXPECTED_TERMINAL"):
        scope.inspect(**fx.kw)


def test_reject_ci_change(fx):
    fx.ci["status"] = "CI_FAILED"
    with pytest.raises(scope.ScopeStop):
        scope.inspect(**fx.kw)


def test_reject_wrong_path(fx):
    fx.proposal["files"][0]["path"] = "docs/reports/not_authorized.md"
    _set_worker(fx)
    with pytest.raises(scope.ScopeStop, match="EXACT_PROPOSAL"):
        scope.inspect(**fx.kw)


def test_reject_traversal(fx):
    fx.proposal["files"][0]["path"] = "docs/reports/../../SECRET.md"
    _set_worker(fx)
    with pytest.raises(scope.ScopeStop, match="UNSAFE"):
        scope.inspect(**fx.kw)


def test_reject_additional_file(fx):
    fx.proposal["files"].append({"path":"docs/reports/extra.md","content":"extra"})
    _set_worker(fx)
    with pytest.raises(scope.ScopeStop, match="EXACT_PROPOSAL"):
        scope.inspect(**fx.kw)


def test_reject_worker_base_change(fx):
    fx.proposal["base_sha"] = "a"*40
    _set_worker(fx)
    with pytest.raises(scope.ScopeStop, match="EXACT_PROPOSAL"):
        scope.inspect(**fx.kw)


def test_reject_chat_frontier_not_idle(fx):
    fx.observed["next_action"] = "interpret"
    with pytest.raises(scope.ScopeStop, match="LIVE_CHAT_NOT_IDLE"):
        scope.inspect(**fx.kw)


def test_reject_chat_wrong_worker_id(fx):
    fx.observed["worker_message_id"] = "different"
    with pytest.raises(scope.ScopeStop, match="LIVE_CHAT_NOT_IDLE"):
        scope.inspect(**fx.kw)


def test_reject_binding_change(fx):
    fx.binding.repo = "wrong/repo"
    with pytest.raises(scope.ScopeStop, match="SOURCE_PROJECT_BINDING_CHANGED"):
        scope.inspect(**fx.kw)


def test_reject_duplicate_grant(fx):
    runtime._path(fx.directory).parent.mkdir(parents=True)
    runtime._path(fx.directory).write_text("existing")
    with pytest.raises(scope.ScopeStop, match="ALREADY_EXISTS"):
        scope.inspect(**fx.kw)


def test_authorize_requires_explicit_confirmation_and_no_write_on_decline(fx):
    with pytest.raises(scope.ScopeStop, match="DECLINED"):
        scope.authorize(**fx.kw, confirm=lambda prompt: "NO")
    assert not runtime._path(fx.directory).exists()


def test_authorize_one_epoch_no_parent_mutation(fx):
    before = deepcopy(fx.s)
    def accept(prompt):
        assert prompt.startswith("Type SCOPE ")
        return "SCOPE " + prompt.split("SCOPE ",1)[1].split(":",1)[0]
    out = scope.authorize(**fx.kw, confirm=accept)
    assert out["status"] == "STAGE4C_SCOPED_EPOCH_AUTHORIZED_NOT_RUNNING"
    state = runtime._read(fx.directory)
    assert state["phase"] == "prepare" and state["mode"] == "stage"
    assert state["grant"]["allowed_paths"] == [scope.TARGET_PATH]
    assert state["grant"]["max_drafts"] == 1
    assert state["grant"]["source_parent_state_sha256"] == before["state_sha256"]
    assert fx.s == before
    assert out["model_sends"] == out["github_writes"] == 0
    with pytest.raises(scope.ScopeStop,match="ALREADY_EXISTS"):
        scope.authorize(**fx.kw,confirm=accept)


def test_authorize_detects_revalidation_change(fx):
    call_count = 0
    def confirm(prompt):
        fx.proposal["files"][0]["content"] = "changed after confirmation"
        _set_worker(fx)
        return "SCOPE " + prompt.split("SCOPE ",1)[1].split(":",1)[0]
    with pytest.raises(scope.ScopeStop,match="PROOF_CHANGED"):
        scope.authorize(**fx.kw,confirm=confirm)
    assert not runtime._path(fx.directory).exists()


def test_authorize_rejects_invalid_hours(fx):
    for hours in (0,49,-2,True):
        with pytest.raises(scope.ScopeStop,match="EXPIRY_HOURS"):
            scope.authorize(**fx.kw,hours=hours)


def test_epoch_path_separate_from_parent(fx):
    assert runtime._path(fx.directory) != scope.parent._path(fx.directory)
    assert runtime._path(fx.directory).parts[-3:] == ("goal_continuity", "dw65_scoped", "state.json")


def test_parent_drift_blocks_epoch_step_without_effect(fx):
    def accept(prompt):
        return "SCOPE " + prompt.split("SCOPE ",1)[1].split(":",1)[0]
    scope.authorize(**fx.kw, confirm=accept)
    fx.s["state_sha256"] = "0"*64
    with pytest.raises(runtime.UnifiedStop, match="PARENT_FRONTIER_CHANGED"):
        runtime.step(directory=fx.directory, registry_path=fx.kw["registry_path"],
                     store_path=fx.kw["store_path"], auth_file=fx.kw["auth_file"],
                     supervisor_file=fx.directory/"supervisor.py")


def test_runtime_rejects_unauthorized_legacy_authorize():
    with pytest.raises(runtime.UnifiedStop, match="ONLY_VIA_SCOPED"):
        runtime.authorize()


def _authorized_epoch(fx):
    def accept(prompt):
        return "SCOPE " + prompt.split("SCOPE ",1)[1].split(":",1)[0]
    scope.authorize(**fx.kw,confirm=accept)
    return runtime._read(fx.directory)


def test_runtime_prepare_rejects_replaced_document_path(fx, monkeypatch):
    state = _authorized_epoch(fx)
    fx.proposal["files"][0]["path"] = "docs/reports/unrelated.md"
    _set_worker(fx)
    monkeypatch.setattr(runtime,"_ci",lambda *_args,**_kwargs: state["ci_evidence"])
    monkeypatch.setattr(runtime,"_stop",lambda _dir,_state,reason:{"status":"BLOCKED","reason":reason})
    registry = types.SimpleNamespace(require_ready=lambda project: fx.binding)
    result = runtime._prepare(s=state, directory=fx.directory, registry=registry,
                              client=object(),observed=fx.observed,
                              registry_path=fx.kw["registry_path"],
                              auth_file=fx.kw["auth_file"],api=object())
    assert result["reason"] == "SCOPED_PROPOSAL_CHANGED_OR_PATH_NOT_EXACT"
    assert runtime._read(fx.directory)["phase"] == "prepare"


def test_runtime_prepare_rejects_changed_worker_bytes(fx, monkeypatch):
    state = _authorized_epoch(fx)
    fx.proposal["files"][0]["content"] += "mutated text"
    _set_worker(fx)
    monkeypatch.setattr(runtime,"_ci",lambda *_args,**_kwargs: state["ci_evidence"])
    monkeypatch.setattr(runtime,"_stop",lambda _dir,_state,reason:{"status":"BLOCKED","reason":reason})
    registry = types.SimpleNamespace(require_ready=lambda project: fx.binding)
    result = runtime._prepare(s=state, directory=fx.directory, registry=registry,
                              client=object(),observed=fx.observed,
                              registry_path=fx.kw["registry_path"],
                              auth_file=fx.kw["auth_file"],api=object())
    assert result["reason"] == "SCOPED_PROPOSAL_CHANGED_OR_PATH_NOT_EXACT"

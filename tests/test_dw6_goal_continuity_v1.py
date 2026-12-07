"""Offline-only DW6.4.1 Goal Continuity checks: no CWA/GitHub writes."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
import pytest

from tools import dw6_goal_continuity_v1 as u

REPO = "kymuco/adaptive-reservoir"
PROJECT = "adaptive-reservoir"
CONV = "6b0011be-d220-83ed-8394-e802d22cc395"
WORKER = "853c3cbe-301e-45c1-9679-03952203949d"
CONTROLLER = "c2d2db2c-f53d-4e9f-ad0e-e0eb567922e6"
HEAD = "48aa695b4f4cb68f080727fc2c02db2314a932a3"
BRANCH = "codexia/adaptive-reservoir-3f48a5bd5215"
BASE = "codexia/adaptive-reservoir-de6ee4abdcc1"
PLAN = "3f48a5bd5215ef7ff2d2bf510273737f22aef65628f9aabace99712019150009"
GOAL = "TDNR-01: conduct reproducible noise/drift comparisons against lag-buffer and frozen baselines"


def ci(status="CI_PASSED", head=HEAD):
    return {"status": status, "head_sha": head, "pr_number": 63,
            "url": f"https://github.com/{REPO}/pull/63",
            "workflow_runs": [{"id": 44923519514, "status": "completed",
                               "conclusion": "success" if status == "CI_PASSED" else "failure"}],
            "failed_steps": []}


def source():
    return {"phase": "complete", "reason": "WORKER_GOAL_DECLARED_COMPLETE",
            "schema": "codexia.dw6.unified-work.v1", "mode": "stage",
            "grant": {"repo": REPO, "project": PROJECT, "worker_conversation": CONV,
                      "allowed_prefixes": ["src/adaptive_reservoir/benchmarks/", "tests/benchmarks/"]},
            "grant_sha256": "1" * 64, "state_sha256": "2" * 64,
            "active_plan_sha256": PLAN, "active_pr_number": 63,
            "active_head_sha": HEAD, "active_branch": BRANCH, "base_branch": BASE,
            "ci_evidence": ci(), "last_worker_id": WORKER,
            "expected_controller_id": CONTROLLER,
            "history": [{"kind": "new_draft", "pr_number": 63, "head_sha": "e4" * 20},
                        {"kind": "same_draft_repair", "pr_number": 63, "head_sha": HEAD}]}


def plan():
    return {"repo": REPO, "project": PROJECT, "worker_conversation": CONV,
            "branch": BRANCH, "base_branch": BASE,
            "files": [{"path": "src/adaptive_reservoir/benchmarks/tdnr_contrasts.py"},
                      {"path": "tests/benchmarks/test_tdnr_contrasts.py"}]}


def seed(tmp_path, **overrides):
    grant = {"project": PROJECT, "repo": REPO,
             "worker_conversation": CONV, "program_goal": GOAL,
             "allowed_prefixes": ["src/adaptive_reservoir/benchmarks/", "tests/benchmarks/"],
             "expires_unix": int(time.time()) + 3600,
             "max_drafts": 3, "max_repairs_per_pr": 2, "max_worker_turns": 12}
    state = {"schema": u.SCHEMA, "grant": grant,
             "grant_sha256": u.a._sha(u.a._canonical(grant)),
             "phase": "check_ci", "mode": None,
             "active_plan_sha256": PLAN, "active_pr_number": 63,
             "active_head_sha": HEAD, "active_branch": BRANCH,
             "base_branch": BASE, "expected_worker_id": WORKER,
             "expected_controller_id": CONTROLLER,
             "worker_turns": 0, "drafts_created": 0, "repairs_on_pr": 0,
             "stage_nudges": 0, "next_stage_hint": None,
             "history": [], "ci_evidence": ci(), "pending_plan_sha256": None}
    state.update(overrides)
    u.a._atomic_new(u._path(tmp_path), u._seal(state))
    return state


def kw(tmp_path, **overrides):
    return {"directory": tmp_path, "registry_path": Path("reg"),
            "store_path": Path("work"), "auth_file": Path("auth"),
            "supervisor_file": Path("supervisor"), "api": object(), **overrides}


def stage_prepare(tmp_path, monkeypatch, proposal):
    # In the real loop expected_worker_id still points to the prior published PR,
    # while last_worker_id is the fresh reply being interpreted.
    seed(tmp_path, phase="prepare", mode="stage", last_worker_id=WORKER,
         expected_worker_id="prior-published-stage-worker")
    binding = SimpleNamespace(project=PROJECT, repo=REPO, worker_conversation=CONV)
    registry = SimpleNamespace(require_ready=lambda _: binding)
    worker = SimpleNamespace(message_id=WORKER, text=json.dumps(proposal))
    monkeypatch.setitem(sys.modules, "tools.dw_codexia_controller_command_v1",
                        SimpleNamespace(_latest=lambda *args: worker))
    monkeypatch.setattr(u, "_ci", lambda *args: ci())
    monkeypatch.setattr(u.gate, "_message_json", lambda text: json.loads(text))
    observed = {"next_action": "idle", "work_id": None,
                "worker_message_id": WORKER, "controller_message_id": CONTROLLER}
    return u._prepare(s=u._read(tmp_path), directory=tmp_path, registry=registry,
                      client=object(), observed=observed,
                      registry_path=Path("reg"), auth_file=Path("auth"), api=object())


def authorize_fixture(tmp_path, monkeypatch):
    monkeypatch.setattr(u.previous, "_read", lambda *_: source())
    monkeypatch.setattr(u.gate, "_read_plan", lambda *_: plan())
    monkeypatch.setattr(u, "_ci", lambda *_: ci())
    binding = SimpleNamespace(repo=REPO, project=PROJECT,
                              worker_conversation=CONV, controller_conversation="controller")
    current = {"next_action": "idle", "work_id": None, "controller_phase": "ready",
               "worker_message_id": WORKER, "controller_message_id": CONTROLLER}
    runtime = lambda *_: (SimpleNamespace(require_ready=lambda *_: binding),
                          object(), lambda **kw: current)
    def latest(client, conv):
        if conv == CONV:
            return SimpleNamespace(message_id=WORKER,
                text=json.dumps({"kind": "complete", "reason": "Stage 3C is done"}))
        return SimpleNamespace(message_id=CONTROLLER, text="no_commands")
    monkeypatch.setitem(sys.modules, "tools.dw_codexia_controller_command_v1",
                        SimpleNamespace(_latest=latest))
    return runtime


def auth(tmp_path, runtime, confirm, **overrides):
    args = dict(directory=tmp_path, registry_path=Path("reg"), store_path=Path("store"),
                auth_file=Path("auth"), program_goal=GOAL, max_drafts=3,
                max_repairs=2, max_worker_turns=12, hours=24,
                api=object(), runtime_factory=runtime, confirm=confirm)
    args.update(overrides)
    return u.authorize(**args)


def test_new_journal_does_not_overwrite_older_unified_journal(tmp_path):
    seed(tmp_path)
    assert u._path(tmp_path) == tmp_path / "goal_continuity" / "state.json"
    assert not (tmp_path / "unified_work" / "state.json").exists()


def test_authorize_refusal_produces_no_state(tmp_path, monkeypatch):
    runtime = authorize_fixture(tmp_path, monkeypatch)
    with pytest.raises(u.UnifiedStop, match="DECLINED"):
        auth(tmp_path, runtime, lambda _: "NO")
    assert not u._path(tmp_path).exists()


def test_authorize_anchors_exact_completed_pr63_state(tmp_path, monkeypatch):
    runtime = authorize_fixture(tmp_path, monkeypatch)
    grant = auth(tmp_path, runtime, lambda prompt: "CONTINUITY " + prompt.split("CONTINUITY ")[1][:12])
    assert grant["status"] == "GOAL_CONTINUITY_DELEGATED_NOT_RUNNING"
    state = u._read(tmp_path)
    assert state["grant"]["source_unified_state_sha256"] == "2" * 64
    assert state["grant"]["source_plan_sha256"] == PLAN
    assert state["expected_worker_id"] == WORKER
    assert state["stage_nudges"] == 0
    with pytest.raises(u.UnifiedStop, match="ALREADY_EXISTS"):
        auth(tmp_path, runtime, lambda _: "YES")


@pytest.mark.parametrize("field,value,reason", [
    ("phase", "blocked", "SOURCE_UNIFIED_TERMINAL_STATE_NOT_EXACT"),
    ("reason", "SOMETHING_ELSE", "SOURCE_UNIFIED_TERMINAL_STATE_NOT_EXACT"),
    ("mode", "repair", "SOURCE_UNIFIED_TERMINAL_STATE_NOT_EXACT"),
    ("active_branch", "wrong_branch", "SOURCE_PROGRAM_IDENTITY_CHANGED"),
])
def test_authorize_fails_closed_on_prior_state_drift(tmp_path, monkeypatch, field, value, reason):
    runtime = authorize_fixture(tmp_path, monkeypatch)
    changed = source()
    changed[field] = value
    monkeypatch.setattr(u.previous, "_read", lambda *_: changed)
    with pytest.raises(u.UnifiedStop, match=reason):
        auth(tmp_path, runtime, lambda _: "YES")
    assert not u._path(tmp_path).exists()


def test_authorize_rejects_changed_ci_without_new_grant(tmp_path, monkeypatch):
    runtime = authorize_fixture(tmp_path, monkeypatch)
    changed = ci(); changed["workflow_runs"][0]["id"] += 1
    monkeypatch.setattr(u, "_ci", lambda *_: changed)
    with pytest.raises(u.UnifiedStop, match="SOURCE_CI_NOT_STILL_EXACT"):
        auth(tmp_path, runtime, lambda _: "YES")
    assert not u._path(tmp_path).exists()


def test_authorize_rejects_worker_frontier_changed(tmp_path, monkeypatch):
    runtime = authorize_fixture(tmp_path, monkeypatch)
    def wrong_runtime(*_):
        registry, client, probe = runtime(*_)
        current = probe()
        return registry, client, lambda **_: {**current, "worker_message_id": "stale"}
    with pytest.raises(u.UnifiedStop, match="SOURCE_CHAT_FRONTIER_CHANGED"):
        auth(tmp_path, wrong_runtime, lambda _: "YES")


def test_legacy_complete_is_stage_only_and_continues(tmp_path, monkeypatch):
    result = stage_prepare(tmp_path, monkeypatch, {"kind": "complete", "reason": "Stage 3C complete"})
    assert result["status"] == "STAGE_COMPLETE_CONTINUE_PROGRAM"
    state = u._read(tmp_path)
    assert state["phase"] == "worker_resume" and state["stage_nudges"] == 1
    assert state["history"][-1]["kind"] == "stage_declared_complete"
    # Stage completion does not publish a PR; frontier still must advance.
    assert state["expected_worker_id"] == WORKER


def test_stage_complete_explicit_hint_is_bound(tmp_path, monkeypatch):
    out = stage_prepare(tmp_path, monkeypatch, {"kind": "stage_complete", "reason": "One stage complete", "next_stage": "Stage 3D"})
    assert out["status"] == "STAGE_COMPLETE_CONTINUE_PROGRAM"
    assert u._read(tmp_path)["next_stage_hint"] == "Stage 3D"


def test_second_stage_complete_without_pr_blocks(tmp_path, monkeypatch):
    result = stage_prepare(tmp_path, monkeypatch, {"kind": "complete", "reason": "Stage done"})
    assert result["status"] == "STAGE_COMPLETE_CONTINUE_PROGRAM"
    state = u._read(tmp_path)
    u._set(tmp_path, state, "prepare")
    out = u._prepare(s=u._read(tmp_path), directory=tmp_path,
                     registry=SimpleNamespace(require_ready=lambda *_: SimpleNamespace(worker_conversation=CONV)),
                     client=object(), observed={"next_action":"idle","work_id":None,
                                               "worker_message_id": WORKER,"controller_message_id":CONTROLLER},
                     registry_path=Path("reg"), auth_file=Path("auth"), api=object())
    assert out["reason"] == "NO_NEW_STAGE_PROPOSAL_AFTER_CONTINUITY_NUDGE"
    assert u._read(tmp_path)["phase"] == "blocked"


def test_program_completion_requires_independent_review(tmp_path, monkeypatch):
    out = stage_prepare(tmp_path, monkeypatch,
        {"kind": "program_complete", "reason": "All research claims proven",
         "evidence": ["CI and independent holdout results"]})
    assert out == {"status": "BLOCKED", "reason": "PROGRAM_COMPLETION_REQUIRES_INDEPENDENT_REVIEW"}
    s=u._read(tmp_path)
    assert s["phase"] == "blocked" and s["history"][-1]["kind"] == "program_completion_claim"


@pytest.mark.parametrize("proposal", [
    {"kind": "program_complete", "reason": "done"},
    {"kind": "program_complete", "reason": "done", "evidence": []},
    {"kind": "stage_complete", "reason": "done", "next_stage": ""},
    {"kind": "complete", "reason": "done", "approved": True},
    {"kind": "blocked", "reason": ""},
])
def test_invalid_claims_never_complete_program(tmp_path, monkeypatch, proposal):
    out = stage_prepare(tmp_path, monkeypatch, proposal)
    assert out["status"] == "BLOCKED"
    assert u._read(tmp_path)["phase"] == "blocked"


def test_explicit_blocked_worker_stops(tmp_path, monkeypatch):
    out = stage_prepare(tmp_path, monkeypatch, {"kind":"blocked", "reason":"Need acceptance criteria"})
    assert out["reason"] == "WORKER_REQUIRES_HUMAN_DECISION"


def test_new_draft_resets_no_progress_counter(tmp_path, monkeypatch):
    state=seed(tmp_path, phase="publish", mode="stage", stage_nudges=1, next_stage_hint="Stage 3D",
         pending_plan_sha256="a"*64, last_worker_id=WORKER)
    p={"base_branch": BRANCH, "base_sha": HEAD, "repo": REPO, "project": PROJECT,
       "proposal_message_id": WORKER, "branch": "nextbranch"}
    monkeypatch.setattr(u.gate, "_read_plan", lambda *_: p)
    monkeypatch.setattr(u.gate, "publish", lambda **_: {"status": "DRAFT_PR_CREATED", "pr_number":64})
    monkeypatch.setattr(u.gate, "_get_head", lambda *_: "f"*40)
    out=u._publish(s=u._read(tmp_path),directory=tmp_path,api=object())
    assert out["status"] == "NEW_DRAFT_CREATED"
    s=u._read(tmp_path)
    assert s["stage_nudges"] == 0 and s["next_stage_hint"] is None
    assert s["drafts_created"] == 1 and s["active_pr_number"] == 64


def test_prompt_stays_under_five_hundred_characters(tmp_path):
    seed(tmp_path)
    s=u._read(tmp_path)
    s["mode"]="stage"
    s["next_stage_hint"]="X"*120
    s["grant"]["program_goal"]="Y"*120
    prompt=u._task(s, tmp_path)
    assert len(prompt)<=500
    assert "program_complete" in prompt and "stage_complete" in prompt


@pytest.mark.parametrize("phase", sorted(u.IN_FLIGHT))
def test_no_replay_any_admitted_effect(tmp_path, phase):
    seed(tmp_path, phase=phase)
    with pytest.raises(u.UnifiedStop, match="NO_RETRY"):
        u.step(**kw(tmp_path))


def test_terminal_blocked_is_idempotent(tmp_path):
    seed(tmp_path, phase="blocked", reason="PROGRAM_COMPLETION_REQUIRES_INDEPENDENT_REVIEW")
    assert u.step(**kw(tmp_path))["status"] == "BLOCKED"


def test_seal_rejects_tampering(tmp_path):
    seed(tmp_path)
    path=u._path(tmp_path)
    s=json.loads(path.read_text());s["stage_nudges"] = 1
    path.write_text(json.dumps(s))
    with pytest.raises(u.UnifiedStop, match="DIGEST_MISMATCH"):
        u._read(tmp_path)


def test_no_new_worker_send_if_budget_exhausted(tmp_path, monkeypatch):
    seed(tmp_path, phase="worker_resume", mode="stage", worker_turns=12)
    monkeypatch.setattr(u, "_ci", lambda *_: ci())
    assert u.step(**kw(tmp_path))["reason"] == "GLOBAL_WORKER_TURN_BUDGET_EXHAUSTED"


def test_ci_pass_reenters_stage_mode(tmp_path, monkeypatch):
    seed(tmp_path, phase="check_ci")
    monkeypatch.setattr(u, "_ci", lambda *_: ci())
    out=u.step(**kw(tmp_path))
    assert out["status"]=="CI_VERIFIED" and out["mode"]=="stage"
    assert u._read(tmp_path)["phase"]=="worker_resume"


def test_stage_continuation_advances_expected_worker_without_publishing(tmp_path, monkeypatch):
    stage_prepare(tmp_path, monkeypatch, {"kind": "stage_complete", "reason": "3C complete", "next_stage": "3D"})
    state = u._read(tmp_path)
    assert state["expected_worker_id"] == state["last_worker_id"] == WORKER
    assert state["active_head_sha"] == HEAD and state["drafts_created"] == 0
    assert state["phase"] == "worker_resume"


def test_program_goal_must_be_human_bounded(tmp_path):
    with pytest.raises(u.UnifiedStop, match="16_TO_120"):
        u.authorize(directory=tmp_path, registry_path=Path("x"),
                    store_path=Path("y"), auth_file=Path("z"),
                    program_goal="Y" * 121, max_drafts=1, max_repairs=1,
                    max_worker_turns=2, hours=1, api=object())

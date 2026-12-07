"""No-network, no-CWA-send regression tests for exact incident recovery."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import dw6_goal_continuity_v1 as u
from tools import dw6_goal_continuity_stage_recover_v1 as recovery


def stage():
    return {"kind": "stage_complete", "reason": "Detailed factual CI evidence. " * 18,
            "next_stage": {
                "id": recovery.STAGE_ID,
                "title": recovery.STAGE_TITLE,
                "objective": "Prepare reproducible experimental runner and manifest",
                "scope": ["Freeze seeds", "Store evidence", "Test holdout boundaries"],
                "criteria": {"CI": "pass", "holdout": "isolated"}}}


def test_realistic_stage_4a_claim_is_accepted_not_program_done():
    p = stage()
    assert len(p["reason"]) > 500
    parsed = u._stage_completion_claim(p)
    assert parsed["hint"] == f"{recovery.STAGE_ID}: {recovery.STAGE_TITLE}"
    assert parsed["kind"] == "stage_complete"


def test_structured_stage_accepts_bounded_seed_counts_without_tool_authority():
    proposed=stage()
    proposed["next_stage"]["seed_schedule"]={"development": [0,1,2],
                                                 "holdout": [3,4], "frozen": True}
    assert u._stage_completion_claim(proposed)["hint"].startswith("TDNR-01 Stage 4A:")


def test_legacy_stage_claim_unchanged():
    assert u._stage_completion_claim({"kind": "complete", "reason": "Done"})["hint"] is None
    assert u._stage_completion_claim({"kind": "stage_complete", "reason": "Done",
                                      "next_stage": "Stage 4A"})["hint"] == "Stage 4A"


@pytest.mark.parametrize("problem", [
    {"kind": "stage_complete", "reason": "good", "next_stage": {"id": "4A"}},
    {"kind": "stage_complete", "reason": "good", "next_stage": {"id": "4A", "title": "X", "tool": ["x" * 1201]}},
    {"kind": "stage_complete", "reason": "good", "next_stage": {"id": "4A", "title": "X" * 121}},
    {"kind": "stage_complete", "reason": "X" * 1201, "next_stage": "4A"},
    {"kind": "complete", "reason": "done", "approved": True},
    {"kind": "program_complete", "reason": "done", "evidence": ["x"]},
])
def test_invalid_or_program_claims_cannot_continue(problem):
    with pytest.raises(u.UnifiedStop):
        u._stage_completion_claim(problem)


def state_fixture(tmp_path, monkeypatch):
    p=stage()
    worker_text=json.dumps(p,ensure_ascii=False)
    ctrl_text='no_commands'
    grant = {
        "project": "adaptive-reservoir", "repo": "kymuco/adaptive-reservoir",
        "worker_conversation": "worker_chat", "initial_worker_message_id": "original-worker",
        "initial_controller_message_id": "c2d2db2c-f53d-4e9f-ad0e-e0eb567922e6",
        "initial_pr_number": 63, "initial_head_sha": recovery.HEAD,
        "expires_unix": 4102444800, "max_drafts": 3,
        "max_repairs_per_pr": 2, "max_worker_turns": 12,
    }
    state={
        "schema":u.SCHEMA,"grant":grant,"grant_sha256":u.a._sha(u.a._canonical(grant)),
        "phase":"blocked", "reason":"INVALID_STAGE_COMPLETION_CLAIM",
        "mode":"stage", "worker_turns":1,"drafts_created":0,"repairs_on_pr":0,
        "stage_nudges":0,"next_stage_hint":None,"pending_plan_sha256":None,
        "history":[], "active_pr_number":63, "active_head_sha":recovery.HEAD,
        "active_branch":recovery.BRANCH,"active_plan_sha256":recovery.PLAN,
        "base_branch":"codexia/adaptive-reservoir-de6ee4abdcc1",
        "last_worker_id":recovery.WORKER_ID,"expected_worker_id":"original-worker",
        "expected_controller_id":recovery.CONTROLLER_ID,
        "ci_evidence":{"status":"CI_PASSED","pr_number":63,
            "head_sha":recovery.HEAD,"url":"https://github.com/kymuco/adaptive-reservoir/pull/63",
            "workflow_runs":[{"id":44923519514,"status":"completed","conclusion":"success"}],
            "failed_steps":[]},
    }
    state=u._seal(state)
    u.a._atomic_new(u._path(tmp_path),state)
    monkeypatch.setattr(recovery, "STATE", state["state_sha256"])
    monkeypatch.setattr(recovery, "GRANT", state["grant_sha256"])
    monkeypatch.setattr(recovery, "WORKER_SHA", u.a._sha(worker_text))
    monkeypatch.setattr(recovery, "CONTROLLER_SHA", u.a._sha(ctrl_text))
    monkeypatch.setattr(u,"_ci",lambda *args, **kwargs: state["ci_evidence"])
    binding=SimpleNamespace(repo=grant["repo"],worker_conversation="worker_chat",
                            controller_conversation="controller_chat")
    registry=SimpleNamespace(require_ready=lambda *_: binding)
    observed={"next_action":"idle","work_id":None,"controller_phase":"ready",
              "worker_message_id":recovery.WORKER_ID,
              "controller_message_id":recovery.CONTROLLER_ID}
    runtime=lambda *_:(registry, object(), lambda **kwargs: observed)
    worker=SimpleNamespace(message_id=recovery.WORKER_ID,text=worker_text)
    controller=SimpleNamespace(message_id=recovery.CONTROLLER_ID,text=ctrl_text)
    monkeypatch.setitem(sys.modules,"tools.dw_codexia_controller_command_v1",
        SimpleNamespace(_latest=lambda client,conv: worker if conv == "worker_chat" else controller))
    kwargs={"directory":tmp_path,"registry_path":Path("reg"),"store_path":Path("store"),
            "auth_file":Path("auth"),"api":object(),"runtime_factory":runtime}
    return kwargs,state,observed


def test_exact_inspect_readonly_and_recovery(tmp_path,monkeypatch):
    kw,previous,observed=state_fixture(tmp_path,monkeypatch)
    prior=u._path(tmp_path).read_bytes()
    result=recovery.inspect(**kw)
    assert result["status"]=="EXACT_STAGE_4A_RECOVERABLE_NO_SEND"
    assert prior==u._path(tmp_path).read_bytes()
    prompted=[]
    out=recovery.recover(**kw,confirm=lambda prompt: prompted.append(prompt) or
                               "RECOVER " + prompt.split("RECOVER ")[1][:12])
    assert prompted and out["status"]=="STAGE_4A_RECOVERED_NO_SEND"
    state=u._read(tmp_path)
    assert state["phase"]=="worker_resume"
    assert state["expected_worker_id"]==recovery.WORKER_ID
    assert state["worker_turns"]==1 and state["drafts_created"]==0
    assert state["stage_nudges"]==1
    assert state["next_stage_hint"]==f"{recovery.STAGE_ID}: {recovery.STAGE_TITLE}"
    assert state["history"][-1]["recovered_from_state_sha256"]==previous["state_sha256"]
    with pytest.raises(u.UnifiedStop,match="NO_RECOVERY"):
        recovery.recover(**kw,confirm=lambda _:"RECOVER BAD")


def test_refusal_is_readonly(tmp_path,monkeypatch):
    kw,_,_=state_fixture(tmp_path,monkeypatch)
    before=u._path(tmp_path).read_bytes()
    with pytest.raises(u.UnifiedStop,match="DECLINED"):
        recovery.recover(**kw,confirm=lambda _:"NO")
    assert u._path(tmp_path).read_bytes()==before


@pytest.mark.parametrize("mutation", ["worker","controller","ci","grant-expiry","state","bad-claim"])
def test_recovery_fail_closed_without_mutation(tmp_path,monkeypatch,mutation):
    kw,_,observed=state_fixture(tmp_path,monkeypatch)
    path=u._path(tmp_path)
    if mutation=="worker": observed["worker_message_id"]="different"
    if mutation=="controller": observed["controller_message_id"]="different"
    if mutation=="ci": monkeypatch.setattr(u,"_ci",lambda *args,**kw: {"status":"CI_FAILED"})
    if mutation=="grant-expiry": monkeypatch.setattr(recovery.time,"time",lambda: 4102444801)
    if mutation=="state":
        s=u._read(tmp_path); u._set(tmp_path,s,"blocked",drafts_created=1)
    if mutation=="bad-claim":
        monkeypatch.setattr(u,"_stage_completion_claim",lambda *args: {"kind":"stage_complete", "hint":"WRONG", "reason":"x", "claim_sha256":"x"})
    before=path.read_bytes()
    with pytest.raises(u.UnifiedStop):
        recovery.inspect(**kw)
    assert path.read_bytes()==before


def test_recovery_requires_same_worker_after_approval(tmp_path,monkeypatch):
    kw,_,observed=state_fixture(tmp_path,monkeypatch)
    before=u._path(tmp_path).read_bytes()
    def swapped(prompt):
        observed["worker_message_id"]="changed-during-confirm"
        return "RECOVER " + prompt.split("RECOVER ")[1][:12]
    with pytest.raises(u.UnifiedStop):
        recovery.recover(**kw,confirm=swapped)
    assert before==u._path(tmp_path).read_bytes()

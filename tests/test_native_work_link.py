"""Bind exact native records to Gen2 Work without granting execution authority."""
from pathlib import Path
import pytest
from codexia_manual_agent.standalone_host import (
    native_work as nw, native_delegation as nd, product_registry as r,
    program_authority as j, runtime_factory, product_service, local_storage as rt,
)
from codexia_manual_agent.evidence_core import project_evidence_refs
from codexia_manual_agent.work_core import WorkState
from test_dw92c_admission import env
from test_native_feedback import prepare


def test_link_current_native_work_and_append_feedback_without_effects(env,monkeypatch):
    original,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    first=nw.link_project(registry,req["repository"])
    wid=first["work_id"]
    assert r.ids(registry)==[wid]
    assert first["state"]=="active" and first["completion_id"] is None
    assert not first["grant_admitted"] and not first["goal_completed"]
    assert first["evidence_count"]==2 and first["feedback_rounds"]==0
    rec=r.entry(registry,wid)
    session,store,*_=r.load_session(rec["root"])
    assert store.snapshot(wid).state is WorkState.ACTIVE
    assert store.snapshot(wid).work.objective=="Improve square."
    refs=project_evidence_refs(store.events(wid))
    assert {x.evidence_kind for x in refs}=={
        "codexia.native.chat-receipt.v1","codexia.native.draft-observation.v1"}
    assert nw.link_project(registry,req["repository"])==first
    assert len(chat.sends)==len(approvals)==1 and not api.writes
    feedback()
    assert r.status(registry,wid)["observed_phase"]=="native_evidence_pending"
    second=nw.link_project(registry,req["repository"])
    assert second["work_id"]==wid and second["evidence_count"]==4
    assert second["feedback_rounds"]==1 and second["completion_id"] is None
    assert r.status(registry,wid,timeline=True)["revision"]==4
    assert len(chat.sends)==len(approvals)==2 and not api.writes
    assert nw.link_project(registry,req["repository"])==second


def test_native_observation_is_not_executable_session(env,monkeypatch):
    original,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    out=nw.link_project(registry,req["repository"])
    rec=r.entry(registry,out["work_id"])
    with pytest.raises(j.Blocked,match="HOST_UNSUPPORTED_SESSION"):
        runtime_factory.RuntimeFactory()(rec["root"],admit=True,approved=rec["session_sha256"])
    with pytest.raises(j.Blocked,match="HOST_NATIVE_TRANSPORT_REQUIRED"):
        product_service.ProductService().native_session(registry,out["work_id"])
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_unknown_feedback_visible_and_not_completion(env,monkeypatch):
    _,chat,api,approvals,feedback,new_activity=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    out=nw.link_project(registry,req["repository"])
    chat.mode="lost"
    with pytest.raises(Exception):
        feedback()
    view=r.status(registry,out["work_id"])
    assert view["observed_phase"]=="native_recovery_required"
    assert view["evidence_count"]==2 and view["completion_id"] is None
    assert nw.link_project(registry,req["repository"])["observed_phase"]=="native_recovery_required"
    assert len(chat.sends)==2 and not api.writes


def test_missing_project_creates_no_work(env,monkeypatch):
    registry,pilots,_,api,_=env
    assert nw.link_project(registry,"example/missing")["state"]=="no_native_activity"
    assert r.ids(registry)==[] and not list(pilots.iterdir()) and not api.writes


def test_receipt_tampering_blocks_projection(env,monkeypatch):
    original,chat,api,_,feedback,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    out=nw.link_project(registry,req["repository"])
    path=Path(original["activity"])/"native-turn"/"receipt.json"
    path.write_text("{}",encoding="utf-8")
    with pytest.raises(Exception):
        r.status(registry,out["work_id"])
    assert not api.writes


def test_link_recovers_interrupted_evidence_prefix(env,monkeypatch):
    _,chat,api,approvals,_,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    real=nw.EvidenceAdmission.record
    calls=[]
    def interrupted(self,snapshot,ref):
        calls.append(ref.evidence_id)
        if len(calls)==2:
            raise RuntimeError("simulated local interruption")
        return real(self,snapshot,ref)
    monkeypatch.setattr(nw.EvidenceAdmission,"record",interrupted)
    with pytest.raises(RuntimeError,match="simulated local interruption"):
        nw.link_project(registry,req["repository"])
    monkeypatch.setattr(nw.EvidenceAdmission,"record",real)
    out=nw.link_project(registry,req["repository"])
    assert out["evidence_count"]==2 and out["revision"]==2
    assert r.ids(registry)==[out["work_id"]]
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_native_registration_cannot_cross_registry(env,monkeypatch):
    _,chat,api,approvals,_,_=prepare(env,monkeypatch)
    registry,pilots,req,_,_=env
    out=nw.link_project(registry,req["repository"])
    rec=r.entry(registry,out["work_id"])
    other=r.init(registry.parent/"other-registry",pilots)
    with pytest.raises(j.Blocked,match="NATIVE_WORK_REGISTRY_CHANGED"):
        r.register(other,rec["root"],rec["session_sha256"])
    assert r.ids(other)==[] and r.ids(registry)==[out["work_id"]]
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_observer_reports_unconsumed_evidence_without_model_or_round(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_feedback as nf
    original,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    linked=nw.link_project(registry,req["repository"])
    first=nw.observe_registered(registry,linked["work_id"],read=feedback.transport["read"])
    assert first["state"]=="feedback_approval_required"
    assert first["outer_feedback_requests"]==0 and first["github_writes"]==0
    assert first["work_id"]==linked["work_id"] and not first["goal_completed"]
    assert not (Path(original["activity"])/"feedback-v1").exists()
    assert len(chat.sends)==len(approvals)==1 and not api.writes
    feedback()
    assert r.status(registry,linked["work_id"])["observed_phase"]=="native_evidence_pending"
    second=nw.observe_registered(registry,linked["work_id"],read=feedback.transport["read"])
    assert second["state"]=="awaiting_new_evidence"
    assert second["outer_feedback_requests"]==0 and second["evidence_count"]==4
    assert len(chat.sends)==len(approvals)==2 and not api.writes


def test_observer_never_replays_pending_native_turn(env,monkeypatch):
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    linked=nw.link_project(registry,req["repository"])
    chat.mode="lost"
    with pytest.raises(Exception):
        feedback()
    out=nw.observe_registered(registry,linked["work_id"],read=lambda _:pytest.fail("unnecessary remote read"))
    assert out["state"]=="feedback_recovery_required"
    assert out["outer_feedback_requests"]==0 and out["github_writes"]==0
    assert len(chat.sends)==len(approvals)==2 and not api.writes


def test_existing_host_native_observation_loop_never_ticks_managed_work(env,monkeypatch):
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    linked=nw.link_project(registry,req["repository"])
    monkeypatch.setattr(nd,"GhRead",lambda *_:feedback.transport["read"])
    host=product_service.ProductService().host
    monkeypatch.setattr(host,"sweep",lambda *a,**k:pytest.fail("managed effects"))
    rows=[]
    host.serve(registry,sweeps=2,poll_seconds=30,native_observation_only=True,
               emit=rows.append,sleep=lambda _:None)
    assert len(rows)==2
    for row in rows:
        assert row["mode"]=="native-observation-only"
        assert row["works"][0]["work_id"]==linked["work_id"]
        assert row["works"][0]["state"]=="feedback_approval_required"
        assert row["works"][0]["outer_feedback_requests"]==0
    assert len(chat.sends)==len(approvals)==1 and not api.writes
    with pytest.raises(j.Blocked,match="NATIVE_OBSERVER_BOUNDS"):
        host.serve(registry,sweeps=121,poll_seconds=30,native_observation_only=True,
                   emit=rows.append,sleep=lambda _:None)


def test_observer_rejects_unexpected_frontier_without_send(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_feedback as nf
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    with pytest.raises(j.Blocked,match="PROJECT_ACTIVITY_CHANGED"):
        nf.advance_project(env[0],env[2]["repository"],observe_only=True,
                           expected_activity="different-activity",**feedback.transport)
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_observer_settles_known_feedback_when_ci_finishes(env,monkeypatch):
    original,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    linked=nw.link_project(registry,req["repository"])
    response=chat.response_text
    def revise(prompt):
        api.new_head="9"*40
        api.new_tree="7"*40
        api.next_tree["src/math.py"]["sha"]="6"*40
        api.refs[api.pr["head"]["ref"]]=api.new_head
        api.pr["head"]["sha"]=api.new_head
        api.mode="pending"
        return response(prompt)
    chat.response_text=revise
    first=feedback()
    assert first["state"]=="feedback_ci_pending"
    assert r.status(registry,linked["work_id"])["observed_phase"]=="native_recovery_required"
    waiting=nw.observe_registered(registry,linked["work_id"],read=feedback.transport["read"])
    assert waiting["state"]=="feedback_ci_pending"
    assert waiting["outer_feedback_requests"]==0
    api.mode="normal"
    settled=nw.observe_registered(registry,linked["work_id"],read=feedback.transport["read"])
    assert settled["state"]=="feedback_observed"
    assert settled["work_id"]==linked["work_id"] and settled["evidence_count"]==4
    assert settled["outer_feedback_requests"]==0 and not settled["goal_completed"]
    assert r.status(registry,linked["work_id"])["observed_phase"]=="native_observed"
    fresh=nw.observe_registered(registry,linked["work_id"],read=feedback.transport["read"])
    assert fresh["state"]=="feedback_approval_required"
    assert len(chat.sends)==len(approvals)==2 and not api.writes

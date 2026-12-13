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

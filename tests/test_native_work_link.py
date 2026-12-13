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


def _verification_fixture(view):
    publication=view["publication"]
    spec=dict(schema="codexia.native-review-verifier.v1",
              target_repository=view["repository"],target_head=publication["head"],
              target_tree=publication["tree"],verifier_repository="owner/verifier",
              verifier_repository_id=456,verifier_commit="a"*40,workflow_id=99,
              workflow_path=".github/workflows/witness.yml",run_id=20,job_id=21,
              job_name="witness",step_name="Verify candidate")
    run=dict(id=20,workflow_id=99,path=spec["workflow_path"],head_sha=spec["verifier_commit"],
             event="push",run_attempt=1,actor=dict(login="owner"),triggering_actor=dict(login="owner"),
             repository=dict(id=456),head_repository=dict(id=456),status="completed",conclusion="success")
    job=dict(id=21,run_id=20,run_attempt=1,head_sha=spec["verifier_commit"],name="witness",
             status="completed",conclusion="success",steps=[
                 dict(name="Verify candidate",number=4,status="completed",conclusion="success")])
    data={"user":dict(login="owner"),"repos/owner/verifier":dict(id=456,full_name="owner/verifier",private=False),
          "repos/owner/verifier/actions/runs/20":run,
          "repos/owner/verifier/actions/runs/20/jobs?per_page=100":dict(total_count=1,jobs=[job])}
    return spec,data


def test_review_evidence_preserves_work_and_quiesces_current_head(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_review as nr, native_feedback as nf
    original,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    linked=nw.link_project(registry,req["repository"])
    spec,data=_verification_fixture(linked)
    review=nr.record_review(registry,linked["work_id"],spec,read=feedback.transport["read"],
                            verifier_read=data.__getitem__,approve=lambda:None)
    assert review["state"]=="ready_for_human_review" and not review["goal_completed"]
    assert review["evidence_count"]==3 and review["feedback_rounds"]==0
    assert r.status(registry,linked["work_id"])["evidence_count"]==3
    out=nw.observe_registered(registry,linked["work_id"],read=feedback.transport["read"])
    assert out["state"]=="ready_for_human_review" and out["outer_feedback_requests"]==0
    out=nf.advance_project(registry,req["repository"],**feedback.transport)
    assert out["state"]=="ready_for_human_review"
    assert len(chat.sends)==len(approvals)==1 and not api.writes
    again=nr.record_review(registry,linked["work_id"],spec,read=feedback.transport["read"],
                            verifier_read=data.__getitem__,approve=lambda:pytest.fail("duplicate approval"))
    assert again["evidence_count"]==3
    # Explicit new evidence can warrant continuation. Historical review evidence
    # remains in the same append-only Work, and cannot pause the new frontier.
    nf.advance_project(registry,req["repository"],evidence="New counterexample",
                       evidence_head=spec["target_head"],**feedback.transport)
    after=nw.link_project(registry,req["repository"])
    assert after["evidence_count"]==5 and after["feedback_rounds"]==1
    assert len(chat.sends)==len(approvals)==2 and not api.writes


def test_review_rejects_wrong_target_and_failed_verifier(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_review as nr
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    linked=nw.link_project(registry,req["repository"])
    spec,data=_verification_fixture(linked)
    def attempt(value):
        return nr.record_review(registry,linked["work_id"],value,read=feedback.transport["read"],
                                verifier_read=data.__getitem__,approve=lambda:pytest.fail("invalid verification"))
    with pytest.raises(j.Blocked,match="NATIVE_REVIEW_TARGET"):
        attempt(dict(spec,target_tree="b"*40))
    data["repos/owner/verifier/actions/runs/20/jobs?per_page=100"]["jobs"][0]["steps"][0]["conclusion"]="failure"
    with pytest.raises(j.Blocked,match="NATIVE_REVIEW_STEP"):
        attempt(spec)
    assert r.status(registry,linked["work_id"])["evidence_count"]==2
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_review_decline_does_not_record_or_send(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_review as nr
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    linked=nw.link_project(registry,req["repository"])
    spec,data=_verification_fixture(linked)
    def decline():raise j.Blocked("DECLINED")
    with pytest.raises(j.Blocked,match="DECLINED"):
        nr.record_review(registry,linked["work_id"],spec,read=feedback.transport["read"],
                         verifier_read=data.__getitem__,approve=decline)
    assert r.status(registry,linked["work_id"])["evidence_count"]==2
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def _discovery_fixture(view):
    spec,data=_verification_fixture(view)
    descriptor={k:v for k,v in spec.items() if k not in ("run_id","job_id")}
    descriptor["schema"]="codexia.native-review-discovery.v1"
    query=("repos/owner/verifier/actions/workflows/99/runs?event=push&head_sha="
           +spec["verifier_commit"]+"&per_page=100")
    data[query]=dict(total_count=1,workflow_runs=[data["repos/owner/verifier/actions/runs/20"]])
    return descriptor,spec,data,query


def test_review_discovery_resolves_exact_run_without_duplicate_review(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_review as nr
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    linked=nw.link_project(registry,req["repository"])
    descriptor,spec,data,query=_discovery_fixture(linked)
    # Existing v1 record remains compatible with a newly resolved descriptor.
    first=nr.record_review(registry,linked["work_id"],spec,read=feedback.transport["read"],
                           verifier_read=data.__getitem__,approve=lambda:None)
    calls=[]
    def get(endpoint):
        calls.append(endpoint)
        return data[endpoint]
    second=nr.record_review(registry,linked["work_id"],descriptor,read=feedback.transport["read"],
                            verifier_read=get,approve=lambda:pytest.fail("duplicate approval"))
    assert query in calls
    assert first["review"]==second["review"]
    assert second["state"]=="ready_for_human_review" and second["evidence_count"]==3
    assert len(chat.sends)==len(approvals)==1 and not api.writes


@pytest.mark.parametrize("case",["missing","ambiguous","truncated","pending","failed","rerun","wrong_commit","wrong_repository","wrong_job","wrong_step"])
def test_review_discovery_blocks_unproven_runs(env,monkeypatch,case):
    from codexia_manual_agent.standalone_host import native_review as nr
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    registry,_,req,_,_=env
    linked=nw.link_project(registry,req["repository"])
    descriptor,spec,data,query=_discovery_fixture(linked)
    run=data["repos/owner/verifier/actions/runs/20"]
    job=data["repos/owner/verifier/actions/runs/20/jobs?per_page=100"]["jobs"][0]
    if case=="missing":data[query]=dict(total_count=0,workflow_runs=[])
    if case=="ambiguous":data[query]=dict(total_count=2,workflow_runs=[run,dict(run,id=22)])
    if case=="truncated":data[query]["total_count"]=2
    if case=="pending":run["status"]="in_progress"
    if case=="failed":run["conclusion"]="failure"
    if case=="rerun":run["run_attempt"]=2
    if case=="wrong_commit":run["head_sha"]="b"*40
    if case=="wrong_repository":run["head_repository"]["id"]=789
    if case=="wrong_job":job["name"]="other"
    if case=="wrong_step":job["steps"][0]["name"]="other"
    expected=("NATIVE_REVIEW_DISCOVERY_RUN" if case in ("missing","ambiguous","truncated") else
              "NATIVE_REVIEW_DISCOVERY_JOB" if case=="wrong_job" else
              "NATIVE_REVIEW_STEP" if case=="wrong_step" else "NATIVE_REVIEW_RUN")
    with pytest.raises(j.Blocked,match=expected):
        nr.record_review(registry,linked["work_id"],descriptor,read=feedback.transport["read"],
                         verifier_read=data.__getitem__,approve=lambda:pytest.fail("unproven review"))
    assert r.status(registry,linked["work_id"])["evidence_count"]==2
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_review_discovery_cannot_query_unrelated_endpoints(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_review as nr
    _,_,_,_,_,_=prepare(env,monkeypatch)
    linked=nw.link_project(env[0],env[2]["repository"])
    descriptor,_,_,query=_discovery_fixture(linked)
    def denied(*a,**k):pytest.fail("unexpected gh call")
    reader=nr.VerifierRead(descriptor,run=denied)
    with pytest.raises(j.Blocked,match="NATIVE_REVIEW_GET_SCOPE"):
        reader("repos/owner/verifier/actions/runs/999")
    with pytest.raises(j.Blocked,match="NATIVE_REVIEW_GET_SCOPE"):
        reader(query.replace("99/runs","98/runs"))

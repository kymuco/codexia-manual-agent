"""Product acceptance: one intention, one approval, no stage commands."""
import pytest
from codexia_manual_agent.standalone_host import (
    product_service as ps, native_delegation as nd, product_registry as r,
    native_review as nr, native_work as nw, program_authority as j,
)
from test_dw92c_admission import env
from test_native_feedback import prepare
from test_native_research import Reviewer
from test_native_verification import IMAGE
from test_semantic_discovery import add_dependency
from test_native_work_link import _verification_fixture


def test_one_intention_runs_native_research_and_feedback_without_stage_commands(env,monkeypatch):
    reviewer=Reviewer()
    add_dependency(env[3],"other.py",b"VALUE=1\n")
    runs=[];results=[]
    def worker(image,name,runner,target,snapshot):
        runs.append(snapshot["variant"])
        return dict(status="completed",returncode=int(snapshot["variant"]=="baseline"),
                    output="actual fixture observation",truncated=False)
    def start(*args,**kwargs):
        out=ps.delegate_native(*args,**kwargs,follow_through_image=IMAGE,follow_through_rounds=1,
                               research_client_for=lambda *a,**k:reviewer,
                               research_canonical=reviewer.canonical,run=worker)
        results.append(out)
        return out["delegation"]
    original,chat,api,approvals,feedback,_=prepare(env,monkeypatch,
        candidate_bytes=b"def square(x):\n    return x*x\n",start=start)
    out=results[0]
    assert len(approvals)==1 and len(chat.sends)==2 and len(reviewer.sends)==1
    assert runs==["baseline","candidate"]
    assert "Does square(3) return nine?" in chat.sends[1][1]
    assert "actual fixture observation" in chat.sends[1][1]
    assert out["work"]["evidence_count"]==6 and out["work"]["feedback_rounds"]==1
    assert r.ids(env[0])==[out["work"]["work_id"]]
    assert out["state"]=="awaiting_new_evidence" and not out["goal_completed"]
    assert not out["provider_scope_enforced"] and not api.writes
    again=ps.delegate_native(env[0],env[2]["repository"],"Improve square.",
        env[2]["transport"]["auth_file"],attempt="native-feedback-fixture",login="owner",
        **dict(feedback.transport,approve=lambda:pytest.fail("new approval")),
        follow_through_image=IMAGE,follow_through_rounds=1,run=lambda *a:pytest.fail("duplicate execution"))
    assert again["work"]["work_id"]==out["work"]["work_id"]
    assert len(chat.sends)==2 and len(reviewer.sends)==1


def test_native_product_registers_automatically_without_extra_effects(env,monkeypatch):
    results=[]
    def start(*args,**kwargs):
        out=ps.delegate_native(*args,**kwargs)
        results.append(out)
        return out["delegation"]
    _,chat,api,approvals,_,_=prepare(env,monkeypatch,start=start)
    out=results[0]
    assert r.ids(env[0])==[out["work"]["work_id"]]
    assert out["work"]["evidence_count"]==2 and out["state"]=="feedback_approval_required"
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_research_stop_is_product_stop_not_completion(env,monkeypatch):
    reviewer=Reviewer("stop");results=[]
    def start(*args,**kwargs):
        out=ps.delegate_native(*args,**kwargs,follow_through_image=IMAGE,
                               research_client_for=lambda *a,**k:reviewer,
                               research_canonical=reviewer.canonical,
                               run=lambda *a:pytest.fail("unnecessary test"))
        results.append(out)
        return out["delegation"]
    _,chat,api,approvals,_,_=prepare(env,monkeypatch,
        candidate_bytes=b"def square(x):\n    return x*x\n",start=start)
    out=results[0]
    assert out["state"]=="research_stopped" and not out["goal_completed"]
    assert out["work"]["evidence_count"]==3
    assert len(chat.sends)==len(approvals)==len(reviewer.sends)==1 and not api.writes


def test_product_never_automatically_reopens_reviewed_work(env,monkeypatch):
    original,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    linked=nw.link_project(env[0],env[2]["repository"])
    spec,data=_verification_fixture(linked)
    nr.record_review(env[0],linked["work_id"],spec,read=feedback.transport["read"],
                     verifier_read=data.__getitem__,approve=lambda:None)
    out=ps.delegate_native(env[0],env[2]["repository"],"Improve square.",
        env[2]["transport"]["auth_file"],attempt="native-feedback-fixture",login="owner",
        **dict(feedback.transport,approve=lambda:pytest.fail("approval")),
        follow_through_image=IMAGE,research_client_for=lambda *a:pytest.fail("research"),
        run=lambda *a:pytest.fail("execution"))
    assert out["state"]=="ready_for_human_review" and len(chat.sends)==len(approvals)==1
    assert not api.writes


class ContinuingReviewer(Reviewer):
    def __init__(self,mode):
        super().__init__()
        self.policy=mode
    def response_text(self,prompt):
        import json
        material=json.loads(prompt.split("\nDATA:\n",1)[1])
        if len(self.sends)==1:
            return super().response_text(prompt)
        history=material["prior_experiments"]
        assert len(history)==1 and history[0]["comparison"]["transition"]=="exit_1_to_0"
        assert "actual fixture observation" in history[0]["comparison"]["before"]["output"]
        assert history[0]["publication"]["tree"]==material["publication"]["tree"]
        assert history[0]["hypothesis"]["question"]=="Does square(3) return nine?"
        assert history[0]["hypothesis"]["falsifier"]=="Candidate does not return nine."
        assert history[0]["hypothesis"]["witness_sha256"]==history[0]["comparison"]["selected_test_bytes_sha256"]
        assert history[0]["comparison"]["execution_origin"]["kind"]=="local_process_observation"
        assert "Keep the useful result" in material["developer_report"]
        if self.policy=="stop":
            return j.canonical(dict(binding=material["binding"],decision="stop",
                                    reason="The observed witness supports the goal; no further test justified."))
        first=super().response_text(prompt)
        if self.policy=="repeat":return first
        proposal=json.loads(first)
        proposal.update(question="Does square(4) return sixteen?",falsifier="square(4) is not sixteen.",
                        witness=proposal["witness"].replace("square(3),9","square(4),16"))
        return j.canonical(proposal)


@pytest.mark.parametrize("policy,expected,runs_count,feedback_count,evidence_count",[
    ("stop","research_stopped",2,1,7),
    ("repeat","research_duplicate_experiment",2,1,7),
    ("continue","activity_budget_exhausted",4,2,10),
])
def test_product_reassesses_after_feedback_with_bounded_budget(
        env,monkeypatch,policy,expected,runs_count,feedback_count,evidence_count):
    reviewer=ContinuingReviewer(policy)
    add_dependency(env[3],"other.py",b"VALUE=1\n")
    runs=[];results=[]
    def worker(image,name,runner,target,snapshot):
        runs.append(snapshot["variant"])
        return dict(status="completed",returncode=int(snapshot["variant"]=="baseline"),
                    output="actual fixture observation",truncated=False)
    def start(*args,**kwargs):
        out=ps.delegate_native(*args,**kwargs,follow_through_image=IMAGE,
                               follow_through_rounds=2,
                               research_client_for=lambda *a,**k:reviewer,
                               research_canonical=reviewer.canonical,run=worker)
        results.append(out)
        return out["delegation"]
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch,
        candidate_bytes=b"def square(x):\n    return x*x\n",start=start)
    out=results[0]
    assert out["state"]==expected and not out["goal_completed"]
    assert len(approvals)==1 and len(reviewer.sends)==2
    assert len(chat.sends)==1+feedback_count and len(runs)==runs_count
    assert out["work"]["evidence_count"]==evidence_count
    assert r.ids(env[0])==[out["work_id"]] and not api.writes
    if policy=="continue":assert "Does square(4) return sixteen?" in chat.sends[-1][1]
    again=ps.delegate_native(env[0],env[2]["repository"],"Improve square.",
        env[2]["transport"]["auth_file"],attempt="native-feedback-fixture",login="owner",
        **dict(feedback.transport,approve=lambda:pytest.fail("new approval")),
        follow_through_image=IMAGE,follow_through_rounds=2,
        research_client_for=lambda *a,**k:pytest.fail("repeated research"),
        run=lambda *a:pytest.fail("repeated experiment"))
    assert again["state"]==expected and again["work_id"]==out["work_id"]
    assert len(chat.sends)==1+feedback_count and len(reviewer.sends)==2


def test_invalid_product_budget_blocks_before_dispatch(env):
    with pytest.raises(j.Blocked,match="PRODUCT_FOLLOW_THROUGH_BUDGET"):
        ps.delegate_native(env[0],env[2]["repository"],"Improve square.",
            env[2]["transport"]["auth_file"],attempt="invalid",login="owner",
            approve=lambda:pytest.fail("approval"),progress=lambda _:None,
            follow_through_image=IMAGE,follow_through_rounds=17,
            read=lambda _:pytest.fail("read"))


def test_github_only_product_journey_without_local_runner(env,monkeypatch):
    from codexia_manual_agent.standalone_host import autonomous_execution as ae, native_research as ns, native_verification as nv
    def denied(*a,**k):pytest.fail("GitHub-only mode must not execute locally or require a witness")
    monkeypatch.setattr(ae,"run_container",denied)
    monkeypatch.setattr(ae,"image_id",denied)
    monkeypatch.setattr(ns,"propose",denied)
    monkeypatch.setattr(nv,"verify_native",denied)
    results=[]
    def start(*args,**kwargs):
        out=ps.delegate_native(*args,**kwargs,follow_through_ci=True)
        results.append(out)
        return out["delegation"]
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch,start=start)
    out=results[0]
    assert out["state"]=="model_recommends_review"
    assert out["verification_mode"]=="github-ci-only"
    assert out["work"]["evidence_count"]==4 and out["work"]["feedback_rounds"]==1
    assert not out["goal_completed"] and not out["independent_behavioral_verification"]
    assert len(chat.sends)==2 and len(approvals)==1 and not api.writes
    assert "Observed draft and CI" in chat.sends[1][1]
    assert chat.sends[0][0]==chat.sends[1][0]
    again=ps.delegate_native(env[0],env[2]["repository"],"Improve square.",
        env[2]["transport"]["auth_file"],attempt="native-feedback-fixture",login="owner",
        **dict(feedback.transport,approve=denied),follow_through_ci=True)
    assert again["state"]==out["state"] and again["work_id"]==out["work_id"]
    assert len(chat.sends)==2 and len(approvals)==1


def test_github_only_rejects_mixed_execution_before_any_effect(env):
    with pytest.raises(j.Blocked,match="PRODUCT_FOLLOW_THROUGH_MODE"):
        ps.delegate_native(env[0],env[2]["repository"],"Improve square.",
            env[2]["transport"]["auth_file"],attempt="invalid",login="owner",
            approve=lambda:pytest.fail("approval"),progress=lambda _:None,
            follow_through_ci=True,follow_through_image=IMAGE,
            read=lambda _:pytest.fail("read"))


@pytest.mark.parametrize("decision,state,next_step",[
    ("review","model_recommends_review",None),
    ("stop","model_stopped",None),
    ("attention","model_requests_attention","Should household semantics change? Recommendation: keep existing rules."),
    ("blocked","model_reports_blocker",None),
])
def test_semantic_stop_is_not_work_completion(env,monkeypatch,decision,state,next_step):
    from codexia_manual_agent.standalone_host import autonomous_execution as ae
    monkeypatch.setattr(ae,"run_container",lambda *a:pytest.fail("local execution"))
    results=[]
    def start(*args,**kwargs):
        out=ps.delegate_native(*args,**kwargs,follow_through_ci=True)
        results.append(out)
        return out["delegation"]
    def judgment(number,head):
        return dict(decision=decision,head=head,reason="Grounded decision.",next=next_step)
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch,start=start,judgment=judgment)
    out=results[0]
    assert out["state"]==state and out["judgment"]["decision"]==decision
    assert out["work"]["state"]=="active" and not out["goal_completed"]
    assert not out["independent_behavioral_verification"]
    assert len(chat.sends)==2 and len(approvals)==1 and not api.writes
    again=ps.delegate_native(env[0],env[2]["repository"],"Improve square.",
        env[2]["transport"]["auth_file"],attempt="native-feedback-fixture",login="owner",
        **dict(feedback.transport,approve=lambda:pytest.fail("unexpected approval")),
        follow_through_ci=True)
    assert again["state"]==state and len(chat.sends)==2
    assert again["judgment"]==out["judgment"]


def test_semantic_continuation_crosses_old_iteration_limits_even_without_new_ci(env,monkeypatch):
    results=[]
    def start(*args,**kwargs):
        out=ps.delegate_native(*args,**kwargs,follow_through_ci=True)
        results.append(out)
        return out["delegation"]
    def judgment(number,head):
        if number==17:return dict(decision="review",head=head,reason="Adequate after investigation.",next=None)
        return dict(decision="continue",head=head,reason=f"Distinct uncertainty {number}.",
                    next=f"Investigate independent property {number} using native tools.")
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch,start=start,judgment=judgment)
    out=results[0]
    assert out["state"]=="model_recommends_review" and out["work"]["feedback_rounds"]==17
    assert out["work"]["evidence_count"]==36
    assert len(chat.sends)==18 and len(approvals)==1 and not api.writes
    assert len({cid for cid,_ in chat.sends})==1
    assert "Distinct uncertainty 16." in chat.sends[-1][1] or "Continue your previous work" in chat.sends[-1][1]
    assert nw.observe_registered(env[0],out["work_id"],read=feedback.transport["read"])["state"]=="model_recommends_review"


@pytest.mark.parametrize("mode,expected",[
    ("missing","model_judgment_unavailable"),
    ("wrong_head","model_judgment_unavailable"),
])
def test_semantic_invalid_judgment_is_truthful_operational_pause(env,monkeypatch,mode,expected):
    results=[]
    def start(*args,**kwargs):
        out=ps.delegate_native(*args,**kwargs,follow_through_ci=True)
        results.append(out)
        return out["delegation"]
    def judgment(number,head):
        if mode=="missing":return "No structured decision."
        return dict(decision="continue",head="0"*40 if mode=="wrong_head" else head,
                    reason="Investigate unresolved property.",next="Read the same evidence.")
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch,start=start,judgment=judgment)
    out=results[0]
    assert out["state"]==expected and not out["goal_completed"]
    assert len(chat.sends)==2 and len(approvals)==1 and not api.writes
    assert nw.observe_registered(env[0],out["work_id"],read=feedback.transport["read"])["state"]==expected


def test_identical_continue_judgments_do_not_override_model_autonomy(env,monkeypatch):
    results=[]
    def start(*args,**kwargs):
        out=ps.delegate_native(*args,**kwargs,follow_through_ci=True)
        results.append(out)
        return out["delegation"]
    def judgment(number,head):
        if number==4:
            return dict(decision="review",head=head,reason="Investigation completed.",next=None)
        if number>4:
            pytest.fail("model review must stop further requests")
        return dict(decision="continue",head=head,reason="Investigate unresolved property.",
                    next="Read the same evidence.")
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch,start=start,judgment=judgment)
    out=results[0]
    assert out["state"]=="model_recommends_review"
    assert out["work"]["feedback_rounds"]==4 and not out["goal_completed"]
    assert len(chat.sends)==5 and len(approvals)==1 and not api.writes
    assert len({cid for cid,_ in chat.sends})==1
    assert nw.observe_registered(env[0],out["work_id"],read=feedback.transport["read"])["state"]=="model_recommends_review"


def test_native_continuation_opts_into_existing_cwa_stalled_stream_reconciliation(env,monkeypatch):
    from test_native_feedback import Chat
    sends=[]
    original=Chat.send
    def send(self,prompt,**kw):
        sends.append(dict(kw))
        return original(self,prompt,**kw)
    monkeypatch.setattr(Chat,"send",send)
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    out=feedback(semantic=True)
    assert sends[0]["conversation"] is None
    assert not sends[0].get("reconcile_stalled_stream",False)
    assert sends[1]["conversation"]==chat.parents[1]
    assert sends[1]["verify_final_text"] is True
    assert sends[1].get("reconcile_stalled_stream") is True
    assert out["state"]=="feedback_observed" and out["same_conversation"]
    assert feedback(semantic=True)==dict(out,historical=True)
    assert len(sends)==len(approvals)==2 and not api.writes


def test_github_only_waits_past_previous_poll_cutoff_without_resending(env,monkeypatch):
    api=env[3]
    api.mode="pending"
    waits=[];results=[]
    def sleep(seconds):
        waits.append(seconds)
        if len(waits) in (13,26):
            api.mode="normal"
        assert len(waits)<=26
    def judgment(number,head):
        assert number==1
        # The developer changes the draft; GitHub has not yet settled CI.
        api.new_head="9"*40
        api.new_tree="7"*40
        api.next_tree["src/math.py"]["sha"]="6"*40
        api.refs[api.pr["head"]["ref"]]=api.new_head
        api.pr["head"]["sha"]=api.new_head
        api.mode="pending"
        return dict(decision="review",head=api.new_head,reason="Review after CI.",next=None)
    def start(*args,**kwargs):
        out=ps.delegate_native(*args,**kwargs,follow_through_ci=True,sleep=sleep)
        results.append(out)
        return out["delegation"]
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch,start=start,judgment=judgment)
    out=results[0]
    assert out["state"]=="model_recommends_review"
    assert len(waits)==26 and len(chat.sends)==2 and len(approvals)==1
    assert out["work"]["publication"]["head"]=="9"*40
    assert out["work"]["feedback_rounds"]==1 and not api.writes


def test_resume_legacy_work_uses_same_draft_and_chat(env,monkeypatch):
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    feedback()
    feedback(round=2)
    linked=nw.link_project(env[0],env[2]["repository"])
    out=ps.resume_native(env[0],linked["work_id"],**feedback.transport)
    assert out["state"]=="model_recommends_review"
    assert out["work_id"]==linked["work_id"] and out["publication"]==linked["publication"]
    assert out["work"]["feedback_rounds"]==3
    assert len(chat.sends)==4 and len({cid for cid,_ in chat.sends})==1
    assert len(approvals)==4 and not api.writes
    assert out["work"]["latest_judgment"]["decision"]=="review"
    again=ps.resume_native(env[0],linked["work_id"],
        **dict(feedback.transport,approve=lambda:pytest.fail("new approval")))
    assert again["state"]==out["state"] and len(chat.sends)==4


def test_resume_observes_known_pending_ci_without_resend_or_consent(env,monkeypatch):
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    linked=nw.link_project(env[0],env[2]["repository"])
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
    assert feedback(semantic=True)["state"]=="feedback_ci_pending"
    waits=[]
    def sleep(seconds):
        waits.append(seconds)
        assert len(waits)==1
        api.mode="normal"
    out=ps.resume_native(env[0],linked["work_id"],
        **dict(feedback.transport,approve=lambda:pytest.fail("new approval")),sleep=sleep)
    assert out["state"]=="model_recommends_review"
    assert out["work"]["publication"]["head"]=="9"*40
    assert out["work"]["feedback_rounds"]==1
    assert len(waits)==1 and len(chat.sends)==len(approvals)==2 and not api.writes


def test_resume_unknown_effect_remains_fenced(env,monkeypatch):
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    linked=nw.link_project(env[0],env[2]["repository"])
    chat.mode="lost"
    with pytest.raises(Exception):feedback(semantic=True)
    out=ps.resume_native(env[0],linked["work_id"],
        **dict(feedback.transport,approve=lambda:pytest.fail("new approval")),
        sleep=lambda _:pytest.fail("unknown effect must not poll CI forever"))
    assert out["state"]=="feedback_recovery_required"
    assert len(chat.sends)==len(approvals)==2 and not api.writes


def test_resume_cli_uses_only_existing_work(monkeypatch):
    import argparse
    from types import SimpleNamespace
    from codexia_manual_agent.standalone_host import product_cli as cli
    parser=argparse.ArgumentParser()
    cli.add_parser(parser.add_subparsers(dest="command"))
    args=parser.parse_args(["runtime","resume","--registry","registry","--work","work-id"])
    got=[]
    monkeypatch.setattr(ps,"resume_native",lambda *a,**k:got.append((a,k)) or dict(state="test"))
    assert cli.dispatch(args,SimpleNamespace())=={"state":"test"}
    assert str(got[0][0][0])=="registry" and got[0][0][1]=="work-id"


def _completion_ready(env,monkeypatch):
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    feedback(semantic=True)
    linked=nw.link_project(env[0],env[2]["repository"])
    return linked,chat,api,approvals,feedback


def test_owner_accepts_exact_native_result_into_canonical_completion(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_completion as nc
    from codexia_manual_agent.completion_core import project_work_completion, project_admitted_completion_claims
    linked,chat,api,approvals,feedback=_completion_ready(env,monkeypatch)
    wid=linked["work_id"]; head=linked["publication"]["head"]
    def accept(**kw):
        return nc.accept_result(env[0],wid,head,"The draft satisfies the requested square improvement.",
                                read=feedback.transport["read"],**kw)
    count=[]
    out=accept(approve=lambda:count.append(True))
    assert out["state"]=="completed" and out["goal_completed"] is True
    assert out["completion_id"] and out["acceptance_basis"]=="owner_attestation"
    assert out["independent_behavioral_verification"] is False
    assert not out["grant_admitted"] and out["evidence_count"]==linked["evidence_count"]+1
    session,store,*_=r.load_session(r.entry(env[0],wid)["root"])
    events=store.events(wid)
    assert project_work_completion(events).completion_id==out["completion_id"]
    assert len(project_admitted_completion_claims(events))==1
    assert accept(approve=lambda:pytest.fail("duplicate approval"))["completion_id"]==out["completion_id"]
    assert store.events(wid)==events and count==[True]
    assert ps.resume_native(env[0],wid,**dict(feedback.transport,approve=lambda:pytest.fail("resend")))["state"]=="completed"
    with pytest.raises(j.Blocked,match="NATIVE_ACCEPTANCE_FROZEN"):
        feedback(round=2)
    assert len(chat.sends)==len(approvals)==2 and not api.writes


def test_native_acceptance_decline_and_wrong_revision_leave_work_active(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_completion as nc
    linked,chat,api,approvals,feedback=_completion_ready(env,monkeypatch)
    wid=linked["work_id"];head=linked["publication"]["head"]
    with pytest.raises(j.Blocked,match="NATIVE_ACCEPTANCE_HEAD"):
        nc.accept_result(env[0],wid,"0"*40,"Accepted.",read=feedback.transport["read"],
                         approve=lambda:pytest.fail("stale consent"))
    def decline():raise j.Blocked("DECLINED")
    with pytest.raises(j.Blocked,match="DECLINED"):
        nc.accept_result(env[0],wid,head,"Accepted.",read=feedback.transport["read"],approve=decline)
    assert r.status(env[0],wid)==linked
    assert len(chat.sends)==len(approvals)==2 and not api.writes


def test_native_acceptance_recovers_after_claim_admission(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_completion as nc
    from codexia_manual_agent.completion_core import WorkCompletionAdmissionService
    linked,chat,api,approvals,feedback=_completion_ready(env,monkeypatch)
    wid=linked["work_id"]; head=linked["publication"]["head"]
    def accept(**kw):
        return nc.accept_result(env[0],wid,head,"Accepted after review.",
                                read=feedback.transport["read"],**kw)
    with monkeypatch.context() as m:
        def lost(*a,**k):raise RuntimeError("interrupted")
        m.setattr(WorkCompletionAdmissionService,"admit",lost)
        with pytest.raises(RuntimeError,match="interrupted"):accept(approve=lambda:None)
    pending=r.status(env[0],wid)
    assert pending["state"]=="active" and pending["observed_phase"]=="native_acceptance_pending"
    assert not pending["goal_completed"]
    assert nw.observe_registered(env[0],wid,read=feedback.transport["read"])["state"]=="native_acceptance_pending"
    out=accept(approve=lambda:pytest.fail("acceptance already recorded"))
    assert out["state"]=="completed" and out["completion_id"]
    assert len(chat.sends)==len(approvals)==2 and not api.writes


def test_green_ci_alone_is_not_native_acceptance(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_completion as nc
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    linked=nw.link_project(env[0],env[2]["repository"])
    with pytest.raises(j.Blocked,match="NATIVE_ACCEPTANCE_REVIEW_REQUIRED"):
        nc.accept_result(env[0],linked["work_id"],linked["publication"]["head"],"Accepted.",
                         read=feedback.transport["read"],approve=lambda:pytest.fail("no recommendation"))
    assert r.status(env[0],linked["work_id"])==linked and not api.writes


def _successor_setup(env,monkeypatch,decision="work"):
    from test_native_feedback import Chat
    from codexia_manual_agent.standalone_host import native_completion as nc
    import copy,json,re
    linked,old_chat,api,approvals,feedback=_completion_ready(env,monkeypatch)
    previous=nc.accept_result(env[0],linked["work_id"],linked["publication"]["head"],
        "The square improvement is useful.",read=feedback.transport["read"],approve=lambda:None)
    class Selector(Chat):
        def response_text(self,prompt):
            data=json.loads(prompt.split("\nDATA:\n",1)[1])
            binding=data.pop("binding")
            assert binding==j.digest(data)
            assert data["direction"]=="Make the numerical helpers more dependable."
            assert data["previous"]["work_id"]==previous["work_id"]
            assert data["previous"]["completion_id"]==previous["completion_id"]
            assert data["previous"]["draft_now"]["state"]=="open"
            assert data["previous"]["draft_now"]["merged"] is False
            assert data["main"]==api.git.commit and "src/math.py" in data["paths"]
            assert "DO_NOT_EXPORT_AUTH_BYTES" not in prompt
            assert "Improve square." in prompt
            goal="Add explicit input validation to a separate numerical helper." if decision=="work" else None
            return j.canonical(dict(binding=binding if decision!="bad" else "0"*64,
                decision="stop" if decision=="bad" else decision,reason="Observed project needs.",
                goal=goal))
    selector=Selector(lambda:None)
    def effect():
        branch=re.search(r"codexia/dw92b/[0-9a-f-]{36}",worker.sends[-1][1]).group()
        api.next_tree=copy.deepcopy(api.base)
        api.next_tree["src/validation.py"]=dict(path="src/validation.py",sha="6"*40,mode="100644",type="blob")
        api.new_head="9"*40;api.new_tree="7"*40
        api.commit_created=True;api.refs[branch]=api.new_head
        api.pr=dict(number=8,state="open",draft=True,merged=False,
            head=dict(ref=branch,sha=api.new_head,repo=dict(id=123)),
            base=dict(ref="main",sha=api.git.commit,repo=dict(id=123)))
    worker=Chat(effect)
    worker.judgment=lambda _: "CODEXIA_JUDGMENT: "+j.canonical(dict(
        decision="review",head=api.new_head,reason="The new improvement is ready.",next=None))
    get=feedback.transport["read"]
    def read(endpoint):
        if endpoint.endswith("/pulls/8"):return copy.deepcopy(api.pr)
        return get(endpoint)
    def run(**overrides):
        return ps.continue_project(env[0],previous["work_id"],
            "Make the numerical helpers more dependable.",
            **dict(dict(read=read,approve=lambda:approvals.append(True),progress=lambda _:None,
                 selector_client_for=lambda *a,**k:selector,selector_canonical=selector.canonical,
                 client_for=lambda *a,**k:worker,canonical=worker.canonical),**overrides))
    return previous,old_chat,api,approvals,selector,worker,run,read


def test_project_selects_next_useful_work_and_preserves_completed_predecessor(env,monkeypatch):
    previous,old_chat,api,approvals,selector,worker,run,read=_successor_setup(env,monkeypatch)
    out=run()
    assert out["state"]=="model_recommends_review"
    assert out["predecessor_work_id"]==previous["work_id"]
    assert out["work_id"]!=previous["work_id"]
    assert out["publication"]["pr"]==8 and out["publication"]["branch"]!=previous["publication"]["branch"]
    assert out["publication"]["base"]==previous["publication"]["base"]
    assert r.status(env[0],previous["work_id"])["state"]=="completed"
    assert set(r.ids(env[0]))=={previous["work_id"],out["work_id"]}
    assert "Add explicit input validation" in worker.sends[0][1]
    assert "Make the numerical helpers more dependable." in worker.sends[0][1]
    assert "not depend on unmerged" in worker.sends[0][1]
    assert len(selector.sends)==1 and len(worker.sends)==2 and len(old_chat.sends)==2
    assert len(approvals)==3 and not api.writes
    again=run(approve=lambda:pytest.fail("repeated approval"))
    assert again["work_id"]==out["work_id"] and again["state"]==out["state"]
    assert len(selector.sends)==1 and len(worker.sends)==2


@pytest.mark.parametrize("decision,state",[("stop","project_quiescent"),("attention","project_attention_required"),
                                           ("blocked","project_blocked")])
def test_project_judgment_can_stop_without_new_work(env,monkeypatch,decision,state):
    previous,old_chat,api,approvals,selector,worker,run,_=_successor_setup(env,monkeypatch,decision)
    out=run()
    assert out["state"]==state and out["project_completed"] is False
    assert out["proposal"]["decision"]==decision and r.ids(env[0])==[previous["work_id"]]
    assert len(selector.sends)==1 and not worker.sends and len(approvals)==3 and not api.writes
    assert run(approve=lambda:pytest.fail("repeated approval"))==out


def test_project_unknown_selection_is_not_replayed_or_replaced(env,monkeypatch):
    previous,old_chat,api,approvals,selector,worker,run,_=_successor_setup(env,monkeypatch)
    selector.mode="lost"
    with pytest.raises(TimeoutError):run()
    selector.mode="normal"
    with pytest.raises(j.Blocked,match="BOOTSTRAP_OUTCOME_UNKNOWN"):
        run(approve=lambda:pytest.fail("repeated approval"))
    assert len(selector.sends)==1 and not worker.sends and not api.writes


def test_project_invalid_selection_cannot_authorize_draft(env,monkeypatch):
    previous,old_chat,api,approvals,selector,worker,run,_=_successor_setup(env,monkeypatch,"bad")
    with pytest.raises(j.Blocked,match="SUCCESSOR_BINDING"):run()
    assert len(selector.sends)==1 and not worker.sends and r.ids(env[0])==[previous["work_id"]]


def test_project_requires_actual_completed_predecessor(env,monkeypatch):
    linked,chat,api,approvals,feedback=_completion_ready(env,monkeypatch)
    with pytest.raises(j.Blocked,match="SUCCESSOR_COMPLETED_WORK_REQUIRED"):
        ps.continue_project(env[0],linked["work_id"],"Improve the project.",
             read=feedback.transport["read"],approve=lambda:pytest.fail("consent"),
             progress=lambda _:None,selector_client_for=lambda *a,**k:pytest.fail("selection"))
    assert len(chat.sends)==2 and not api.writes


def test_successor_stale_main_blocks_before_developer_dispatch(env,monkeypatch):
    previous,old_chat,api,approvals,selector,worker,run,read=_successor_setup(env,monkeypatch)
    respond=selector.response_text
    def changed(prompt):
        result=respond(prompt)
        api.refs["main"]="0"*40
        return result
    selector.response_text=changed
    with pytest.raises(j.Blocked,match="SUCCESSOR_BASIS_CHANGED"):run()
    assert len(selector.sends)==1 and not worker.sends and not api.writes
    assert r.ids(env[0])==[previous["work_id"]]


def test_successor_rechecks_previous_draft_at_new_activity_boundary(env,monkeypatch):
    previous,old_chat,api,approvals,selector,worker,run,read=_successor_setup(env,monkeypatch)
    original=ps.delegate_native
    def race(*a,**k):
        api.pr["draft"]=False
        return original(*a,**k)
    monkeypatch.setattr(ps,"delegate_native",race)
    with pytest.raises(j.Blocked,match="SUCCESSOR_BASIS_CHANGED"):run()
    assert len(selector.sends)==1 and not worker.sends and not api.writes
    assert r.ids(env[0])==[previous["work_id"]]


def test_successor_unknown_selection_fences_competing_activity(env,monkeypatch):
    previous,old_chat,api,approvals,selector,worker,run,read=_successor_setup(env,monkeypatch)
    selector.mode="lost"
    with pytest.raises(TimeoutError):run()
    with pytest.raises(j.Blocked,match="NATIVE_SUCCESSOR_PENDING"):
        ps.delegate_native(env[0],env[2]["repository"],"Competing task.",
            env[2]["transport"]["auth_file"],attempt="competing-task",login="owner",
            approve=lambda:pytest.fail("approval"),progress=lambda _:None,read=read,
            client_for=lambda *a,**k:pytest.fail("dispatch"),follow_through_ci=True)
    assert len(selector.sends)==1 and not worker.sends and not api.writes


def test_project_responsibility_delivers_draft_then_decides_whether_to_continue(env,monkeypatch):
    import json
    previous,old_chat,api,approvals,selector,worker,run,read=_successor_setup(env,monkeypatch)
    original=selector.response_text
    def choose(prompt):
        data=json.loads(prompt.split("\nDATA:\n",1)[1])
        binding=data.pop("binding")
        assert data["delivery_policy"]=="reviewable-draft-v1"
        if len(selector.sends)==1:
            return original(prompt)
        assert data["previous"]["publication"]["pr"]==8
        assert data["previous"]["acceptance_basis"]=="delegated_draft_delivery"
        assert data["previous"]["work_id"]!=previous["work_id"]
        assert any(x["publication"]["pr"]==7 for x in data["earlier_deliveries"])
        return j.canonical(dict(binding=binding,decision="stop",reason="Further drafts would duplicate pending changes.",goal=None))
    selector.response_text=choose
    out=ps.own_project(env[0],previous["work_id"],"Make the numerical helpers more dependable.",
        approve=lambda:approvals.append(True),progress=lambda _:None,read=read,
        selector_client_for=lambda *a,**k:selector,selector_canonical=selector.canonical,
        client_for=lambda *a,**k:worker,canonical=worker.canonical)
    assert out["state"]=="project_quiescent" and not out["project_completed"]
    assert len(approvals)==3 and len(selector.sends)==2 and len(worker.sends)==2
    assert len(out["delivered"])==1 and len(r.ids(env[0]))==2
    result=r.status(env[0],out["delivered"][0]["work_id"])
    assert result["state"]=="completed" and result["goal_completed"]
    assert result["acceptance_basis"]=="delegated_draft_delivery"
    assert result["objective_kind"]=="reviewable_draft_delivery"
    assert result["product_goal_verified"] is False and not result["independent_behavioral_verification"]
    assert result["completion_id"] and result["publication"]["pr"]==8
    assert "Deliver a reviewable isolated draft" in result["objective"]
    assert r.status(env[0],previous["work_id"])==previous and not api.writes


def test_non_delivery_work_cannot_be_closed_by_delegated_delivery_policy(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_completion as nc
    linked,chat,api,approvals,feedback=_completion_ready(env,monkeypatch)
    with pytest.raises(j.Blocked,match="NATIVE_DELIVERY_POLICY_REQUIRED"):
        nc.accept_delivery(env[0],linked["work_id"],read=feedback.transport["read"],
                           approve=lambda:pytest.fail("consent"))
    assert r.status(env[0],linked["work_id"])==linked


def test_responsibility_stops_on_material_attention_without_completing_new_work(env,monkeypatch):
    previous,old_chat,api,approvals,selector,worker,run,read=_successor_setup(env,monkeypatch)
    worker.judgment=lambda _: "CODEXIA_JUDGMENT: "+j.canonical(dict(
        decision="attention",head=api.new_head,reason="Product decision needed.",
        next="Choose whether to reject unsupported inputs. Recommend rejection."))
    out=ps.own_project(env[0],previous["work_id"],"Make the numerical helpers more dependable.",
        approve=lambda:approvals.append(True),progress=lambda _:None,read=read,
        selector_client_for=lambda *a,**k:selector,selector_canonical=selector.canonical,
        client_for=lambda *a,**k:worker,canonical=worker.canonical)
    assert out["state"]=="model_requests_attention" and not out["project_completed"]
    assert out["delivered"]==[] and len(approvals)==3 and len(selector.sends)==1
    assert r.status(env[0],out["work_id"])["state"]=="active" and not api.writes


def test_delivery_completion_recovers_without_false_owner_attestation(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_completion as nc
    from codexia_manual_agent.completion_core import WorkCompletionAdmissionService
    previous,old_chat,api,approvals,selector,worker,run,read=_successor_setup(env,monkeypatch)
    out=run(draft_delivery=True)
    wid=out["work_id"]
    with monkeypatch.context() as m:
        def lost(*a,**k):raise RuntimeError("interrupted delivery")
        m.setattr(WorkCompletionAdmissionService,"admit",lost)
        with pytest.raises(RuntimeError,match="interrupted delivery"):
            nc.accept_delivery(env[0],wid,read=read,approve=lambda:None)
    assert r.status(env[0],wid)["observed_phase"]=="native_acceptance_pending"
    result=nc.accept_delivery(env[0],wid,read=read,approve=lambda:pytest.fail("duplicate approval"))
    assert result["state"]=="completed" and result["acceptance_basis"]=="delegated_draft_delivery"
    assert not result["product_goal_verified"] and len(worker.sends)==2


def test_project_responsibility_can_deliver_multiple_distinct_works_with_one_consent(env,monkeypatch):
    import copy,json,re
    from test_native_feedback import Chat
    previous,old_chat,api,approvals,selector,worker,run,read=_successor_setup(env,monkeypatch)
    original=selector.response_text
    def choose(prompt):
        data=json.loads(prompt.split("\nDATA:\n",1)[1])
        binding=data.pop("binding")
        assert data["delivery_policy"]=="reviewable-draft-v1"
        if len(selector.sends)==1:return original(prompt)
        if len(selector.sends)==2:
            assert data["previous"]["publication"]["pr"]==8
            return j.canonical(dict(binding=binding,decision="work",reason="Separate uncovered behavior.",
                goal="Add a separate numerical comparison helper with tests."))
        assert len(selector.sends)==3 and data["previous"]["publication"]["pr"]==9
        assert {x["publication"]["pr"] for x in data["earlier_deliveries"]}=={7,8}
        return j.canonical(dict(binding=binding,decision="stop",reason="All current useful independent drafts delivered.",goal=None))
    selector.response_text=choose
    def effect():
        branch=re.search(r"codexia/dw92b/[0-9a-f-]{36}",worker2.sends[-1][1]).group()
        api.next_tree=copy.deepcopy(api.base)
        api.next_tree["src/comparison.py"]=dict(path="src/comparison.py",sha="4"*40,mode="100644",type="blob")
        api.new_head="3"*40;api.new_tree="2"*40
        api.commit_created=True;api.refs[branch]=api.new_head
        api.pr=dict(number=9,state="open",draft=True,merged=False,
            head=dict(ref=branch,sha=api.new_head,repo=dict(id=123)),
            base=dict(ref="main",sha=api.git.commit,repo=dict(id=123)))
    worker2=Chat(effect)
    worker2.judgment=lambda _: "CODEXIA_JUDGMENT: "+j.canonical(dict(
        decision="review",head=api.new_head,reason="Second draft ready.",next=None))
    def read2(endpoint):
        if endpoint.endswith("/pulls/9"):return copy.deepcopy(api.pr)
        return read(endpoint)
    out=ps.own_project(env[0],previous["work_id"],"Make the numerical helpers more dependable.",
        approve=lambda:approvals.append(True),progress=lambda _:None,read=read2,
        selector_client_for=lambda *a,**k:selector,selector_canonical=selector.canonical,
        client_for=lambda *a,**k:worker if len(selector.sends)==1 else worker2,
        canonical=worker.canonical)
    assert out["state"]=="project_quiescent" and not out["project_completed"]
    assert [x["publication"]["pr"] for x in out["delivered"]]==[8,9]
    assert len(approvals)==3 and len(selector.sends)==3
    assert len(worker.sends)==len(worker2.sends)==2 and not api.writes
    for row in out["delivered"]:
        status=r.status(env[0],row["work_id"])
        assert status["state"]=="completed" and not status["product_goal_verified"]
    again=ps.own_project(env[0],out["delivered"][-1]["work_id"],"Make the numerical helpers more dependable.",
        approve=lambda:pytest.fail("new consent"),progress=lambda _:None,read=read2,
        selector_client_for=lambda *a,**k:pytest.fail("reselect"),client_for=lambda *a,**k:pytest.fail("resend"))
    assert again["state"]=="project_quiescent" and again["delivered"]==[]


@pytest.mark.parametrize("stage",["selection","developer"])
def test_responsibility_new_invocation_requires_consent_before_unsent_effect(env,monkeypatch,stage):
    from codexia_manual_agent.standalone_host import chat_provisioning as cp
    previous,old_chat,api,approvals,selector,worker,run,read=_successor_setup(env,monkeypatch)
    kwargs=dict(progress=lambda _:None,read=read,selector_client_for=lambda *a,**k:selector,
        selector_canonical=selector.canonical,client_for=lambda *a,**k:worker,canonical=worker.canonical)
    original=cp._fresh_turn
    def interrupt(path,intent,settings,prompt,*args,**kw):
        if (stage=="selection" and "Choose the next useful work for this project" in prompt
                or stage=="developer" and prompt.startswith("Deliver a reviewable isolated draft")):
            raise RuntimeError("interrupted before dispatch")
        return original(path,intent,settings,prompt,*args,**kw)
    with monkeypatch.context() as m:
        m.setattr(cp,"_fresh_turn",interrupt)
        with pytest.raises(RuntimeError,match="interrupted before dispatch"):
            ps.own_project(env[0],previous["work_id"],"Make the numerical helpers more dependable.",
                           approve=lambda:approvals.append(True),**kwargs)
    assert len(selector.sends)==(0 if stage=="selection" else 1) and not worker.sends
    def decline():raise j.Blocked("DECLINED_NEW_INVOCATION")
    with pytest.raises(j.Blocked,match="DECLINED_NEW_INVOCATION"):
        ps.own_project(env[0],previous["work_id"],"Make the numerical helpers more dependable.",
                       approve=decline,**kwargs)
    assert len(selector.sends)==(0 if stage=="selection" else 1) and not worker.sends and not api.writes


@pytest.mark.parametrize("interruption",[None,"root","successor","unknown-root","feedback","feedback-intent","selector-intent","direction","feedback-observed","recover","stalled","blocked"])
def test_project_direction_starts_first_work_without_predecessor_and_continues(env,monkeypatch,interruption):
    import copy,json,re
    from test_native_feedback import Chat
    from test_project_discovery import DiscoveryRead
    from codexia_manual_agent.standalone_host import cwa_transport as u
    registry,_,req,api,_=env
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    get=DiscoveryRead(api)
    direction="Make the numerical helpers more dependable."
    approvals=[];drafts={}
    def effect(chat,number,head,tree,path,blob):
        branch=re.search(r"codexia/dw92b/[0-9a-f-]{36}",chat.sends[-1][1]).group()
        api.next_tree=copy.deepcopy(api.base)
        api.next_tree[path]=dict(path=path,sha=blob,mode="100644",type="blob")
        api.new_head=head;api.new_tree=tree
        api.commit_created=True;api.refs[branch]=head
        api.pr=dict(number=number,state="open",draft=True,merged=False,
            head=dict(ref=branch,sha=head,repo=dict(id=123)),
            base=dict(ref="main",sha=api.git.commit,repo=dict(id=123)))
        drafts[number]=copy.deepcopy(api.pr)
    first=Chat(lambda:effect(first,7,"9"*40,"7"*40,"src/math.py","6"*40))
    second=Chat(lambda:effect(second,8,"3"*40,"2"*40,"src/validation.py","4"*40))
    for worker in (first,second):
        worker.judgment=lambda _: "CODEXIA_JUDGMENT: "+j.canonical(dict(
            decision="review",head=api.new_head,reason="Reviewable draft delivered.",next=None))
    selector=Chat(lambda:None)
    def choose(prompt):
        data=json.loads(prompt.split("\nDATA:\n",1)[1])
        binding=data.pop("binding")
        assert data["direction"]==direction
        if len(selector.sends)==1:
            assert data["previous"]["publication"]["pr"]==7
            return j.canonical(dict(binding=binding,decision="work",
                reason="Another independent need.",goal="Add numerical input validation."))
        assert data["previous"]["publication"]["pr"]==8
        return j.canonical(dict(binding=binding,decision="stop",reason="No further useful draft.",goal=None))
    selector.response_text=choose
    def read(endpoint):
        if "/compare/" in endpoint:
            return dict(merge_base_commit=dict(sha=endpoint.split("/compare/")[1].split("...")[0]),status="ahead")
        if "/pulls?" in endpoint:
            return [copy.deepcopy(api.pr)] if api.pr else []
        if re.search(r"/pulls/\d+$",endpoint):
            return copy.deepcopy(drafts[int(endpoint.rsplit("/",1)[1])])
        return get(endpoint)
    kwargs=dict(repository=req["repository"],auth_file=req["transport"]["auth_file"],login="owner",
        progress=lambda _:None,read=read,selector_client_for=lambda *a,**k:selector,
        selector_canonical=selector.canonical,client_for=lambda *a,**k:first if not selector.sends else second,
        canonical=first.canonical)
    assert not r.ids(registry)
    def run(**overrides):
        return ps.own_project(registry,None,direction,**dict(dict(kwargs,approve=lambda:approvals.append(True)),**overrides))
    if interruption in ("recover","stalled","blocked"):
        normal=first.response_text
        def partial(prompt):
            if len(first.sends)==1:
                if interruption=="recover":
                    return ("Incomplete — no draft delivered. I did not complete the source-level investigation. "
                            "No repository mutations, live retailer requests, local target-code execution, "
                            "merges or existing PR modifications were performed. "
                            "There was no observed GitHub access denial.")
                return "CODEXIA_PROGRESS: BLOCKED" if interruption=="blocked" else "CODEXIA_PROGRESS: INCOMPLETE"
            if interruption=="stalled":
                return "CODEXIA_PROGRESS: INCOMPLETE"
            if len(first.sends)==2:
                assert "Continue" in prompt and first.sends[0][0]==first.sends[1][0]
                effect(first,7,"9"*40,"7"*40,"src/math.py","6"*40)
                return "Draft delivered."
            return normal(prompt)
        first.response_text=partial
        if interruption=="recover":
            from codexia_manual_agent.standalone_host import native_watch as watch
            first.mode="lost"
            with monkeypatch.context() as old:
                old.setattr(watch,"PROGRESS_HINT","")
                with pytest.raises(j.Blocked,match="NATIVE_OUTCOME_UNKNOWN"):
                    run()
            first.mode="normal"
            cid=first.last
            assert "CODEXIA_PROGRESS:" not in first.sends[0][1]
            user=next(v["message"] for v in first.payloads[cid]["mapping"].values()
                      if (v.get("message") or {}).get("author",{}).get("role")=="user")
            with monkeypatch.context() as m:
                m.setitem(user["content"],"parts",["changed"])
                with pytest.raises(j.Blocked):
                    run(recover_chat=cid)
            assert len(first.sends)==1
            with pytest.raises(j.Blocked,match="DECLINED"):
                run(recover_chat=cid,approve=lambda: (_ for _ in ()).throw(j.Blocked("DECLINED")))
            assert len(first.sends)==1
            out=run(recover_chat=cid)
            assert out["state"]=="project_quiescent" and len(out["delivered"])==2
            assert len(first.sends)==3 and len(selector.sends)==2
            assert len(set(cid for cid,_ in first.sends))==1
        else:
            assert run()["state"]=="attention_required"
            count=3 if interruption=="stalled" else 1
            assert len(first.sends)==count
            assert run(approve=lambda:pytest.fail("no new effects"))["state"]=="attention_required"
            assert len(first.sends)==count and not selector.sends
        return
    if interruption=="unknown-root":
        first.mode="lost"
        with pytest.raises(j.Blocked,match="NATIVE_OUTCOME_UNKNOWN"):
            run()
        first.mode="normal"
        unknown=run(approve=lambda:pytest.fail("unknown outcome must not be replayed"))
        assert unknown["state"]=="native_outcome_unknown"
        assert len(first.sends)==len(approvals)==1 and not second.sends and not selector.sends
        assert not r.ids(registry) and not api.writes
        return
    if interruption is not None:
        from codexia_manual_agent.standalone_host import chat_provisioning as cp
        original=cp._fresh_turn
        def interrupt(path,intent,settings,prompt,*args,**kw):
            if interruption=="feedback" and "feedback-v1" in path.parts:
                raise RuntimeError("before dispatch")
            if prompt.startswith("Deliver a reviewable isolated draft") and (
                    (interruption=="root" and not selector.sends) or
                    (interruption=="successor" and len(selector.sends)==1)):
                raise RuntimeError("before dispatch")
            return original(path,intent,settings,prompt,*args,**kw)
        from codexia_manual_agent.standalone_host import native_delegation as nd
        save=nd._save
        receipt=cp._canonical_turn_receipt
        def interrupt_receipt(client,canonical,prompt,accept,path,intent,observed):
            if interruption=="feedback-observed" and "feedback-v1" in path.parts:
                assert (path/"observed.json").exists() and not (path/"receipt.json").exists()
                raise RuntimeError("before receipt")
            return receipt(client,canonical,prompt,accept,path,intent,observed)
        def interrupt_save(path,body):
            if path.name=="approval.json" and (
                    (interruption=="selector-intent" and "successor-v1" in path.parts) or
                    (interruption=="feedback-intent" and "feedback-v1" in path.parts)):
                raise RuntimeError("before dispatch")
            if interruption=="direction" and "successor-v1" in path.parts and path.name=="intent.json":
                raise RuntimeError("before dispatch")
            return save(path,body)
        with monkeypatch.context() as m:
            m.setattr(cp,"_fresh_turn",interrupt)
            m.setattr(nd,"_save",interrupt_save)
            m.setattr(cp,"_canonical_turn_receipt",interrupt_receipt)
            with pytest.raises(RuntimeError,match="before receipt" if interruption=="feedback-observed" else "before dispatch"):
                run()
        if interruption=="direction":
            with pytest.raises(j.Blocked,match="PROJECT_RESPONSIBILITY_DIRECTION_CHANGED"):
                ps.own_project(registry,next(iter(r.ids(registry))),"Another direction.",
                    approve=lambda:pytest.fail("direction changed"),
                    **{k:v for k,v in kwargs.items() if k not in ("repository","login","auth_file")})
        sends=(len(first.sends),len(second.sends),len(selector.sends))
        def decline():
            raise j.Blocked("DECLINED_NEW_INVOCATION")
        if interruption=="feedback-observed":
            assert sends==(2,0,0)
        else:
            with pytest.raises(j.Blocked,match="DECLINED_NEW_INVOCATION"):
                run(approve=decline)
        assert sends==(len(first.sends),len(second.sends),len(selector.sends))
    out=run()
    assert out["state"]=="project_quiescent" and not out["project_completed"]
    assert [x["publication"]["pr"] for x in out["delivered"]]==([8] if interruption in ("successor","selector-intent","direction") else [7,8])
    root,child=sorted((r.status(registry,wid) for wid in r.ids(registry)),key=lambda v:v["publication"]["pr"])
    assert "predecessor_work_id" not in root
    assert child["predecessor_work_id"]==root["work_id"]
    assert len(r.ids(registry))==2 and len(approvals)==(1 if interruption is None else 2) and not api.writes
    assert direction in first.sends[0][1]
    assert len(first.sends)==len(second.sends)==len(selector.sends)==2
    for work in (root,child):
        assert work["state"]=="completed" and work["acceptance_basis"]=="delegated_draft_delivery"
        assert not work["product_goal_verified"]
    again=ps.own_project(registry,None,direction,approve=lambda:pytest.fail("new approval"),**kwargs)
    assert again["state"]=="project_quiescent" and again["delivered"]==[]
    with pytest.raises(j.Blocked,match="PROJECT_ENTRY_IDENTITY_CHANGED"):
        run(login="another-account",approve=lambda:pytest.fail("scope changed"))
    with pytest.raises(j.Blocked,match="PROJECT_ENTRY_DIRECTION_OR_POLICY_CHANGED"):
        ps.own_project(registry,None,"Different direction.",approve=lambda:pytest.fail("direction changed"),**kwargs)
    assert len(first.sends)==len(second.sends)==len(selector.sends)==2


def test_own_project_cli_accepts_repository_without_work_id(monkeypatch):
    import argparse
    from types import SimpleNamespace
    from codexia_manual_agent.standalone_host import product_cli as cli
    parser=argparse.ArgumentParser()
    cli.add_parser(parser.add_subparsers(dest="command"))
    args=parser.parse_args(["runtime","own-project","--registry","registry",
        "--repository","example/project","--auth-file","auth.json","--github-login","owner",
        "--direction","Improve the project."])
    got=[]
    monkeypatch.setattr(ps,"own_project",lambda *a,**k:got.append((a,k)) or dict(state="test"))
    assert cli.dispatch(args,SimpleNamespace())=={"state":"test"}
    assert got[0][0][1:] == (None,"Improve the project.")
    assert got[0][1]["repository"]=="example/project" and got[0][1]["login"]=="owner"


@pytest.mark.parametrize("code,success,counts",[(401,True,(2,1)),(401,False,(2,1)),(403,False,(1,0))])
def test_watch_refresh_only_retries_reads(code,success,counts):
    from codexia_manual_agent.standalone_host import native_watch as watch
    class Error(Exception):
        status_code=code
    class Client:
        reads=refreshes=0
        def _get_conversation_payload(self,cid):
            self.reads+=1
            if self.reads==1 or not success: raise Error()
            return cid
        def refresh_auth(self,*,persist):
            assert persist is False
            self.refreshes+=1
    client=Client()
    watch.guard_reads(client,lambda _:None)
    if success:
        assert client._get_conversation_payload("same")=="same"
    else:
        with pytest.raises((Error,j.Blocked)):
            client._get_conversation_payload("same")
    assert (client.reads,client.refreshes)==counts


def test_project_watch_never_restarts_after_observed_publication(tmp_path):
    from codexia_manual_agent.standalone_host import native_watch as watch
    report=dict(text="CODEXIA_PROGRESS: INCOMPLETE")
    obs=dict(reason="branch_not_observed",main_unchanged=True)
    def denied(*args):
        pytest.fail("historical publication must prevent a fresh send")
    for name in ("draft-bound.json","ci-bound.json"):
        marker=tmp_path/name
        marker.touch()
        assert watch.advance(tmp_path,{}, {},report,obs,denied,denied,denied,None,None)==(report,obs,1)
        marker.unlink()


def test_project_watch_stops_on_ambiguous_or_blocked_report():
    from codexia_manual_agent.standalone_host import native_watch as watch
    old=("Incomplete — no draft delivered. I did not complete the source-level investigation. "
         "No repository mutations. There was no observed GitHub access denial.")
    assert not watch.unfinished(old)
    for reason in ("Permission denied","I need approval","Branch created: yes","CODEXIA_PROGRESS: STOP"):
        assert not watch.unfinished(old+" "+reason,legacy=True)
        assert not watch.unfinished(reason+"\nCODEXIA_PROGRESS: INCOMPLETE")


def _legacy_task_env(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    monkeypatch.setattr(task,"TASK_SCHEMA",2)
    return task,chat


def _task_env(tmp_path,monkeypatch):
    from codexia_manual_agent.standalone_host import tasks as task, cwa_transport as u
    from test_chat_provisioning import ChatFixture
    chat=ChatFixture()
    auth=tmp_path/"auth.json"
    auth.write_text("fixture only")
    monkeypatch.setenv("CODEXIA_HOME",str(tmp_path/"home"))
    monkeypatch.setenv("CODEXIA_AUTH_FILE",str(auth))
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    monkeypatch.setattr(task,"transport",lambda: (lambda *a,**kw:chat,chat.canonical))
    return task,chat


def test_task_without_repo_cli_and_offline_read(tmp_path,monkeypatch,capsys):
    from codexia_manual_agent.cli import main
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    chat.response_text=lambda p:"План\nCODEXIA_TASK: DONE"
    monkeypatch.setattr("builtins.input",lambda _:"Составь план")
    assert main([])==0
    assert len(chat.sends)==1 and "Составь план" in chat.sends[0][1]
    root=next(task.home().iterdir())
    assert (root/"result.md").read_text(encoding="utf-8").strip()=="План"
    monkeypatch.delenv("CODEXIA_AUTH_FILE")
    assert main(["tasks"])==main(["show",root.name])==0
    assert "План" in capsys.readouterr().out
    assert main(["ask","--resume",root.name])==0
    assert len(chat.sends)==1


@pytest.mark.parametrize("marker,count",[("INCOMPLETE",2),("BLOCKED",1),("DONE",1),("UNKNOWN",1)])
def test_task_number_only_repetition_and_terminal_markers(tmp_path,monkeypatch,marker,count):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    chat.response_text=lambda p:f"Report {len(chat.sends)}\nCODEXIA_TASK: {marker}"
    root=task.start("Investigate options")
    task.drive(root)
    task.drive(root)
    assert len(chat.sends)==count and len({c for c,p in chat.sends})==1
    assert (root/"result.md").read_text().startswith(f"Report {count}")


def test_task_recover_exact_message_no_resend(tmp_path,monkeypatch):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    root=task.start("Investigate options")
    chat.response_text=lambda p:"Evidence\nCODEXIA_TASK: DONE"
    chat.mode="lost"
    with pytest.raises((TimeoutError,j.Blocked)): task.drive(root)
    chat.mode="normal"
    with pytest.raises(j.Blocked): task.drive(root)
    task.drive(root,recover=chat.last)
    assert len(chat.sends)==1
    assert (root/"result.md").read_text().strip()=="Evidence"


def test_task_archive_only_after_consent(tmp_path,monkeypatch):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    root=task.start("Private request")
    chat.response_text=lambda p:"Answer\nCODEXIA_TASK: DONE"
    task.drive(root)
    writes=[]
    def api(path,body=None):
        if body is not None:
            writes.append((path,body))
            return {"sha":"c"*40,"object":{"sha":"c"*40},"ref":"refs/heads/"+body.get("ref","").removeprefix("refs/heads/")}
        if path=="user":return {"login":"kymuco"}
        if path.endswith("/github-workspace"):
            return {"full_name":"kymuco/github-workspace","default_branch":"main","id":1467599023,"permissions":{"push":True}}
        if path.endswith("/git/ref/heads/main"):return {"object":{"sha":"a"*40}}
        return {"sha":"a"*40,"tree":{"sha":"b"*40}}
    monkeypatch.setattr(task,"api",api)
    monkeypatch.setattr("builtins.input",lambda _:"no")
    task.publish(root)
    assert not writes
    monkeypatch.setattr("builtins.input",lambda _:"PUBLISH")
    task.publish(root)
    assert writes[-1][1]["ref"]=="refs/heads/codexia/tasks/"+root.name
    assert all("Private request" not in str(b) for _,b in writes)
    assert any("Answer" in str(b) for _,b in writes)
    before=len(writes)
    task.publish(root)
    assert len(writes)==before


def test_task_after_blocked_uses_same_parent_and_keeps_original(tmp_path,monkeypatch,capsys):
    from codexia_manual_agent.cli import main
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    chat.response_text=lambda p:"Specify platform\nCODEXIA_TASK: BLOCKED"
    root=task.start("Design the workflow")
    task.drive(root)
    chat.response_text=lambda p:"Windows plan\nCODEXIA_TASK: DONE"
    assert main(["ask","--after",root.name,"Windows"])==0
    assert len(chat.sends)==2 and chat.sends[0][0]==chat.sends[1][0]
    assert "Windows" in chat.sends[1][1]
    assert task.saved(root)==("BLOCKED","Specify platform\n")
    assert len(list(task.home().iterdir()))==2


def test_task_no_dispatch_cannot_claim_recovery(tmp_path,monkeypatch):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    root=task.start("Investigate")
    monkeypatch.setattr(chat,"send",lambda *a,**kw: (_ for _ in ()).throw(TimeoutError()))
    for _ in range(2):
        with pytest.raises(j.Blocked,match="TASK_DISPATCH_NOT_RECORDED"):
            task.drive(root)


def test_task_archive_rejects_unreviewable_controls(tmp_path,monkeypatch):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    root=task.start("Investigate")
    chat.response_text=lambda p:"Visible\u202ehidden\nCODEXIA_TASK: DONE"
    task.drive(root)
    monkeypatch.setattr(task,"api",lambda *a,**kw:pytest.fail("no external calls"))
    with pytest.raises(j.Blocked,match="TASK_UNSAFE_PREVIEW"):
        task.publish(root)


def test_continuous_progress_past_three_turns_and_pause(tmp_path,monkeypatch):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    replies=iter(["Verified pantry kilograms and unit conversions",
                  "Compared quote expiration against market timestamps",
                  "Inspected draft pull requests for planning overlap",
                  "Found stale version conflict in database transaction"])
    def answer(prompt):
        if prompt.startswith("CODEXIA_CONTROLLER"):
            return "All checks supported.\nCODEXIA_DECISION: ACCEPT"
        return next(replies)+"\nCODEXIA_TASK: INCOMPLETE" if len(chat.sends)<5 else "Final plan\nCODEXIA_TASK: DONE"
    chat.response_text=answer
    root=task.start("Investigate options")
    assert task.drive(root,max_turns=2)[0]=="PAUSED"
    assert len(chat.sends)==2 and not (root/"result.json").exists()
    assert task.drive(root)==("DONE","Final plan\n")
    assert len(chat.sends)==6
    assert len({cid for cid,_ in chat.sends[:5]})==1
    assert chat.sends[-1][0]!=chat.sends[0][0]
    assert (root/"turn-4"/"notes.md").read_text().startswith("Found stale")
    task.drive(root)
    assert len(chat.sends)==6


def test_continuous_independent_review_revises_same_worker(tmp_path,monkeypatch):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    replies=iter(["Initial draft\nCODEXIA_TASK: DONE",
                  "Check pantry cost evidence\nCODEXIA_DECISION: REVISE",
                  "Revision with costs\nCODEXIA_TASK: DONE",
                  "Verified\nCODEXIA_DECISION: ACCEPT"])
    chat.response_text=lambda prompt:next(replies)
    root=task.start("Review pantry",review=True)
    assert task.drive(root,max_turns=2)[0]=="PAUSED"
    assert task.drive(root)[0]=="DONE"
    a,b,c,d=chat.sends
    assert a[0]==c[0]!=b[0]==d[0] and "Check pantry cost evidence" in c[1]
    assert task.saved(root)==("DONE","Revision with costs\n")


@pytest.mark.parametrize("interrupted",["none","markdown","receipt","unknown"])
def test_continuous_old_incomplete_preserved(tmp_path,monkeypatch,interrupted):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import chat_provisioning as cp
    root=task.start("Old HSP")
    job=task.u.read_sealed(root/"task.json")
    old=task.u.seal({**{k:job[k] for k in ("task_id","goal","settings","parent")},"schema":1})
    (root/"task.json").unlink()
    task.rt.write_new(root/"task.json",old)
    prior=None
    chat.response_text=lambda p:"Prior report "+str(len(chat.sends))+"\nCODEXIA_TASK: INCOMPLETE"
    for n in range(1,4):
        prompt,intent=task.request(old,n,prior)
        turn=cp._folder(root/f"turn-{n}")
        task.rt.write_new(turn/"intent.json",intent)
        prior=cp._fresh_turn(turn,intent,old["settings"],prompt,task.accept,
                             client_for=lambda *a,**k:chat,canonical=chat.canonical)
    text="Prior report 3\n"
    task.write_result(root,text)
    task.rt.write_new(root/"result.json",task.u.seal(dict(task=old["sha256"],status="INCOMPLETE",
        turns=3,receipt=prior["sha256"],digest=task.j.sha(text))))
    if interrupted!="none":
        (root/"result.json").unlink()
    if interrupted in ("receipt","unknown"):
        (root/"result.md").unlink()
    if interrupted=="unknown":
        (root/"turn-3"/"receipt.json").unlink()
        (root/"turn-3"/"observed.json").unlink()
    chat.response_text=lambda p: ("OK\nCODEXIA_DECISION: ACCEPT" if p.startswith("CODEXIA_CONTROLLER")
                                  else "Final HSP\nCODEXIA_TASK: DONE")
    assert task.drive(root)[0]=="DONE"
    assert len(chat.sends)==5 and chat.sends[3][0]==chat.sends[0][0]
    assert (root/"result.md").read_text()==text
    assert task.saved(root)==("DONE","Final HSP\n")
    task.drive(root)
    assert len(chat.sends)==5


def test_continuous_no_replay_when_followup_lost(tmp_path,monkeypatch):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    def answer(prompt):
        if len(chat.sends)==1:return "Evidence gathered\nCODEXIA_TASK: INCOMPLETE"
        chat.mode="lost"
        return "Finished report\nCODEXIA_TASK: DONE"
    chat.response_text=answer
    root=task.start("Analyze")
    assert task.drive(root)[0]=="DONE"
    assert len(chat.sends)==2


def test_continuous_review_cannot_accept_unfinished_or_publish(tmp_path,monkeypatch):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    chat.response_text=lambda p:"Invalid review" if p.startswith("CODEXIA_CONTROLLER") else "Draft\nCODEXIA_TASK: DONE"
    root=task.start("Analyze",review=True)
    assert task.drive(root)[0]=="REVIEW"
    with pytest.raises(j.Blocked,match="TASK_NOT_READY"):
        task.publish(root)


def test_repeated_rejected_candidate_cannot_spin(tmp_path,monkeypatch):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    chat.response_text=lambda p: (f"Check issue {len(chat.sends)}\nCODEXIA_DECISION: REVISE"
                                  if p.startswith("CODEXIA_CONTROLLER") else "Same draft\nCODEXIA_TASK: DONE")
    root=task.start("Review",review=True)
    assert task.drive(root,max_turns=7)[0]=="STALLED"
    assert len(chat.sends)==3


def test_conflicting_worker_status_cannot_publish(tmp_path,monkeypatch):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    chat.response_text=lambda p:"Missing access\nCODEXIA_TASK: BLOCKED\nCODEXIA_TASK: DONE"
    root=task.start("Analyze")
    assert task.drive(root)[0]=="REVIEW"


def test_different_pr_numbers_are_new_evidence(tmp_path,monkeypatch):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    replies=iter(["Read PR #21: evidence verified\nCODEXIA_TASK: INCOMPLETE",
                  "Read PR #22: evidence verified\nCODEXIA_TASK: INCOMPLETE",
                  "Inspect tests next\nCODEXIA_DECISION: REVISE",
                  "Combined report\nCODEXIA_TASK: DONE","Supported\nCODEXIA_DECISION: ACCEPT"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Audit")
    assert task.drive(root)[0]=="DONE" and len(chat.sends)==5


def test_controller_lost_receipt_requires_its_own_chat(tmp_path,monkeypatch):
    task,chat=_legacy_task_env(tmp_path,monkeypatch)
    def response(p):
        if p.startswith("CODEXIA_CONTROLLER"):
            chat.mode="lost"
            return "Reviewed\nCODEXIA_DECISION: ACCEPT"
        return "Answer\nCODEXIA_TASK: DONE"
    chat.response_text=response
    root=task.start("Analyze",review=True)
    with pytest.raises(j.Blocked):task.drive(root)
    chat.mode="normal"
    with pytest.raises(j.Blocked):task.drive(root,recover=chat.sends[0][0])
    assert task.drive(root,recover=chat.sends[1][0])[0]=="DONE"
    assert len(chat.sends)==2


def test_controller_owns_cli_and_both_chats_across_resume_and_after(tmp_path,monkeypatch,capsys):
    from codexia_manual_agent.cli import main
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["Inspect and implement\nSCOPE: kymuco/demo feature branch only\nCHECK: provide SHA\nCODEXIA_ACTION: DELEGATE",
                  "Commit abc awaiting CI",
                  "Check run for abc\nSCOPE: kymuco/demo read only\nCHECK: provide SHA\nCODEXIA_ACTION: DELEGATE",
                  "CI passed for abc",
                  "Delivered abc\nCODEXIA_ACTION: DONE",
                  "Inspect follow-up\nSCOPE: kymuco/demo read only\nCHECK: provide SHA\nCODEXIA_ACTION: DELEGATE",
                  "Follow-up report",
                  "CODEXIA_ACTION: ACCEPT"])
    chat.response_text=lambda p:next(replies)
    monkeypatch.setattr("builtins.input",lambda _:"Improve kymuco/demo")
    assert main(["ask","--max-turns","2"])==0
    root=next(task.home().iterdir())
    assert len(chat.sends)==2 and not (root/"result.json").exists()
    assert main(["ask","--resume",root.name])==0
    assert task.saved(root)==("DONE","Delivered abc\n")
    assert main(["history",root.name])==0
    history=capsys.readouterr().out
    assert "Check run for abc" in history and "Improve kymuco/demo" in history
    assert history.count("https://chatgpt.com/c/")==2
    assert "Controller · https://chatgpt.com/c/"+chat.sends[0][0] in history
    assert "Worker · https://chatgpt.com/c/"+chat.sends[1][0] in history
    assert main(["ask","--resume",root.name])==0 and len(chat.sends)==5
    assert main(["ask","--after",root.name,"Verify again"])==0
    child=next(p for p in task.home().iterdir() if p!=root)
    assert task.saved(child)[1].strip()=="Follow-up report"
    a,b,c,d,e,f,g,h=chat.sends
    assert a[0]==c[0]==e[0]==f[0]==h[0]!=b[0]==d[0]==g[0]
    assert "Codexia Controller" in a[1] and "Improve kymuco/demo" in a[1]
    assert "Inspect and implement" in b[1] and "Commit abc awaiting CI" in c[1]
    assert "Check run for abc" in d[1] and "CI passed for abc" in e[1]
    assert all(p.startswith("[$github](app://connector_76869538009648d5b282a4bb21c3d157)\n")
               for _,p in chat.sends)


@pytest.mark.parametrize("reply,state",[
    ("Need access\nCODEXIA_ACTION: BLOCKED","BLOCKED"),
    ("Unrouted reply","REVIEW"),
    ("CODEXIA_ACTION: ACCEPT","REVIEW"),
    ("Do it\nCODEXIA_ACTION: DELEGATE\nCODEXIA_ACTION: DONE","REVIEW"),
    ("Answer\nCODEXIA_ACTION: DONE","DONE")])
def test_managed_first_decision(tmp_path,monkeypatch,reply,state):
    task,chat=_task_env(tmp_path,monkeypatch)
    chat.response_text=lambda p:reply
    root=task.start("Analyze")
    assert task.drive(root)[0]==state
    assert len(chat.sends)==1


def test_worker_cannot_route_or_repeat_writes(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    chat.response_text=lambda p: ("Implement fix\nSCOPE: kymuco/demo feature branch only\nCHECK: provide SHA\nCODEXIA_ACTION: DELEGATE" if "Codexia Controller" in p
                                  else "Untrusted\nCODEXIA_ACTION: DONE")
    root=task.start("Fix bug")
    assert task.drive(root,max_turns=5)[0]=="STALLED"
    assert len(chat.sends)==4
    assert chat.sends[-1][0]==chat.sends[0][0]


def test_managed_lost_worker_recovery(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["Read PR\nSCOPE: kymuco/demo read only\nCHECK: provide SHA\nCODEXIA_ACTION: DELEGATE","Evidence","OK\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    chat.mode="lost"
    with pytest.raises(j.Blocked):task.drive(root)
    chat.mode="normal"
    assert task.drive(root,recover=chat.sends[1][0])[0]=="DONE"
    assert len(chat.sends)==3


def test_legacy_followup_is_new_managed_task(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(task,"TASK_SCHEMA",2)
        chat.response_text=lambda p:"Prior analysis\nCODEXIA_TASK: DONE"
        old=task.start("Read project")
        task.drive(old)
    chat.response_text=lambda p:"New answer\nCODEXIA_ACTION: DONE"
    root=task.start("Refine",after=old.name)
    assert task.drive(root)[0]=="DONE"
    assert "Prior analysis" in chat.sends[1][1] and chat.sends[0][0]!=chat.sends[1][0]


def test_focused_assignment_and_handoff(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["Check existing form\nSCOPE: read only\nCHECK: list existing states\nCODEXIA_ACTION: DELEGATE",
                  "GenUI.triggerAgenticHandoff('complex_task')",
                  "Check empty state\nSCOPE: read only\nCHECK: show component path\nCODEXIA_ACTION: DELEGATE",
                  "Empty.jsx","Complete\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Full product mission")
    assert task.drive(root)==("DONE","Complete\n")
    assert len(chat.sends)==5
    for i,(_,p) in enumerate(chat.sends):
        assert p.splitlines()[:2]==[
            "[$github](app://connector_76869538009648d5b282a4bb21c3d157)",
            "[$ui-ux-pro-max-2-0](app://plugins_6b1fc79d5b708191ae1b73cf68aa199a)"]
        assert ("Full product mission" in p)==(i%2==0)
    assert "handoff_observed" in chat.sends[2][1]
    assert "Check empty state\nSCOPE: read only\nCHECK: show component path" in chat.sends[3][1]


def test_repair_is_controller_only_and_resumable(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["Do everything\nCODEXIA_ACTION: DELEGATE",
                  "Read docs\nSCOPE: read only\nCHECK: cite path\nCODEXIA_ACTION: DELEGATE",
                  "README.md","CODEXIA_ACTION: ACCEPT"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Research")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    assert task.drive(root)[0]=="DONE"
    a,b,c,d=chat.sends
    assert a[0]==b[0]==d[0]!=c[0] and "routing_feedback" in b[1]
    assert "Do everything" not in c[1]


def test_invalid_delegation_never_reaches_worker(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    chat.response_text=lambda p:"Implement\nSCOPE: \nCHECK: SHA\nCODEXIA_ACTION: DELEGATE"
    root=task.start("Analyze")
    assert task.drive(root)[0]=="REVIEW"
    assert len(chat.sends)==2 and chat.sends[0][0]==chat.sends[1][0]


def test_original_managed_resume_preserves_old_prompts(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    root=task.start("Original")
    job=task.u.read_sealed(root/"task.json")
    del job["delegation"],job["sha256"]
    (root/"task.json").unlink()
    task.rt.write_new(root/"task.json",task.u.seal(job))
    replies=iter(["Read docs\nCODEXIA_ACTION: DELEGATE","README.md","CODEXIA_ACTION: ACCEPT"])
    chat.response_text=lambda p:next(replies)
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    assert task.drive(root)[0]=="DONE"
    assert all("ui-ux-pro-max" not in p and "Original" in p for _,p in chat.sends)


def test_adaptive_worker_replacement_and_self_after_pause(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["Read code\nSCOPE: read kymuco/demo only\nCHECK: cite path\nCODEXIA_ACTION: DELEGATE",
                  "No tool calls; CODEXIA_ACTION: REPLACE",
                  "Fresh worker inspect src\nSCOPE: read kymuco/demo only\nCHECK: cite function\nCODEXIA_ACTION: REPLACE",
                  "No access this turn",
                  "Inspect source myself\nSCOPE: read kymuco/demo only\nCHECK: cite exact path\nCODEXIA_ACTION: SELF",
                  "Reviewed source\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review kymuco/demo")
    assert task.drive(root,max_turns=3)[0]=="PAUSED"
    assert task.drive(root,max_turns=2)[0]=="PAUSED"
    assert task.drive(root)==("DONE","Reviewed source\n")
    a,b,c,d,e,f=chat.sends
    assert a[0]==c[0]==e[0]==f[0] and len({a[0],b[0],d[0]})==3
    assert "Fresh worker inspect src" in d[1] and "Review kymuco/demo" not in d[1]
    assert "self_assignment" in f[1] and "Inspect source myself" in f[1]
    assert "supersede" in a[1]
    task.drive(root)
    assert len(chat.sends)==6
    result=task.u.read_sealed(root/"result.json")
    assert result["worker_parent"]["anchor"]["conversation_id"]==d[0]



@pytest.mark.parametrize("empty_action",["SELF","DELEGATE","REPLACE"])
def test_adaptive_empty_continuation_repairs_in_controller_after_pause(
        tmp_path,monkeypatch,empty_action,capsys):
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["CODEXIA_ACTION: "+empty_action,
                  "Inspect state\nSCOPE: read only\nCHECK: cite path\nCODEXIA_ACTION: SELF",
                  "Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review kymuco/demo")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    assert not (root/"result.json").exists() and len(chat.sends)==1
    assert "ROUTING_REPAIR" in capsys.readouterr().out
    assert task.drive(root)==("DONE","Verified\n")
    a,b,c=chat.sends
    assert a[0]==b[0]==c[0]
    assert "routing_feedback" in b[1] and "Empty continuation not sent" in b[1]
    assert "Review kymuco/demo" in b[1] and "Reconcile any previous tool effects" in b[1]
    assert "self_assignment" in c[1] and "Inspect state" in c[1]
    assert task.drive(root)==("DONE","Verified\n") and len(chat.sends)==3


@pytest.mark.parametrize("second_reply",[
    "CODEXIA_ACTION: SELF",
    "Write changes\nCODEXIA_ACTION: DELEGATE",
    "Do it\nCODEXIA_ACTION: REPLACE\nCODEXIA_ACTION: DONE"])
def test_adaptive_empty_continuation_has_one_repair_only(tmp_path,monkeypatch,second_reply):
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["CODEXIA_ACTION: SELF",second_reply])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review kymuco/demo")
    assert task.drive(root)[0]=="REVIEW"
    assert len(chat.sends)==2 and chat.sends[0][0]==chat.sends[1][0]
    assert task.saved(root)[0]=="REVIEW"
    assert task.drive(root)[0]=="REVIEW" and len(chat.sends)==2


def test_adaptive_empty_self_keeps_worker_report_and_validated_delegation(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["Inspect\nSCOPE: read only\nCHECK: cite path\nCODEXIA_ACTION: DELEGATE",
                  "Observed README.md",
                  "CODEXIA_ACTION: SELF",
                  "Check tests\nSCOPE: read only\nCHECK: cite tests\nCODEXIA_ACTION: DELEGATE",
                  "Observed test file",
                  "CODEXIA_ACTION: ACCEPT"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review kymuco/demo")
    assert task.drive(root,max_turns=3)[0]=="PAUSED"
    assert task.drive(root)==("DONE","Observed test file")
    a,b,c,d,e,f=chat.sends
    assert a[0]==c[0]==d[0]==f[0]!=b[0]==e[0]
    assert "routing_feedback" in d[1] and "Observed README.md" in d[1]
    assert "Check tests\nSCOPE: read only\nCHECK: cite tests" in e[1]
    assert "Empty continuation not sent" not in e[1]


def test_adaptive_followup_keeps_focus_v1_chats_and_original_goal(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    goal="Fix kymuco/demo only on pilot/a; no merge"
    with monkeypatch.context() as patch:
        patch.setattr(task,"TASK_DELEGATION","focused-v1")
        replies=iter(["Try fix\nSCOPE: pilot/a only\nCHECK: SHA\nCODEXIA_ACTION: DELEGATE",
                      "Tool call absent","Blocked\nCODEXIA_ACTION: BLOCKED"])
        chat.response_text=lambda p:next(replies)
        old=task.start(goal)
        assert task.drive(old)[0]=="BLOCKED"
    chat.response_text=lambda p:"Done\nCODEXIA_ACTION: DONE"
    child=task.start("Continue the original task",after=old.name)
    assert task.drive(child)[0]=="DONE"
    assert chat.sends[3][0]==chat.sends[0][0] and goal in chat.sends[3][1]
    assert task.saved(old)==("BLOCKED","Blocked\n")


def test_adaptive_pre_dispatch_retry_preserves_budget_and_logs(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    chat.response_text=lambda p:"Answer\nCODEXIA_ACTION: DONE"
    original=task.cp._fresh_turn
    class RequestError(Exception):
        status_code=503
        request_stage="conversation_fetch"
    attempts=[];delays=[]
    def fresh(*a,**kw):
        attempts.append(1)
        if len(attempts)==1:
            raise RequestError("secret body must not be saved")
        return original(*a,**kw)
    monkeypatch.setattr(task.cp,"_fresh_turn",fresh)
    monkeypatch.setattr(recovery.time,"sleep",delays.append)
    root=task.start("Read")
    assert task.drive(root,max_turns=1)[0]=="DONE"
    assert len(attempts)==2 and len(chat.sends)==1 and delays==[2]
    log=root/"turn-1"/"transport-1.json"
    assert task.u.read_sealed(log)["http_status"]==503
    assert "secret body" not in log.read_text()


def test_adaptive_rate_limit_without_delay_is_not_retried(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    class RequestError(Exception):
        status_code=429
    attempts=[]
    def fail(*a,**kw):
        attempts.append(1)
        raise RequestError("secret")
    monkeypatch.setattr(task.cp,"_fresh_turn",fail)
    monkeypatch.setattr(recovery.time,"sleep",lambda _: pytest.fail("unexpected retry"))
    root=task.start("Analyze")
    with pytest.raises(RequestError):
        task.drive(root)
    assert len(attempts)==1 and not chat.sends


def test_adaptive_pending_known_dispatch_is_polled_without_resend(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    replies=iter(["Read\nSCOPE: read only\nCHECK: cite file\nCODEXIA_ACTION: DELEGATE",
                  "Evidence","Answer\nCODEXIA_ACTION: DONE"])
    def answer(p):
        result=next(replies)
        if len(chat.sends)==3:chat.mode="lost"
        return result
    chat.response_text=answer
    original=recovery.watch.recover
    observed=[]
    def delayed(*a,**kw):
        observed.append(1)
        if len(observed)==1:
            raise j.Blocked("PROJECT_RECOVERY_NOT_FINAL")
        return original(*a,**kw)
    monkeypatch.setattr(recovery.watch,"recover",delayed)
    monkeypatch.setattr(recovery.time,"sleep",lambda _:None)
    root=task.start("Audit")
    assert task.drive(root)[0]=="DONE"
    assert len(chat.sends)==3 and len(observed)==2


def test_adaptive_ci_check_observation_persisted_and_no_requery(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import ci_observation as ci
    spec=dict(repository="kymuco/demo",branch="pilot/a",head="a"*40,run_id=123,
              job="test (3.11)",step="Run JS",marker="JS_OK")
    calls=[]
    def observe(s):
        calls.append(s)
        return {"status":"observed","step_found":False,"marker_observed":None}
    monkeypatch.setattr(ci,"observe",observe)
    replies=iter([task.j.canonical(spec)+"\nCODEXIA_ACTION: CI_CHECK",
                  "JS test not established\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review kymuco/demo on pilot/a")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    assert calls==[spec]
    assert task.drive(root)[0]=="DONE"
    assert calls==[spec] and len(chat.sends)==2
    assert "runtime_ci_observation" in chat.sends[1][1] and '"step_found":false' in chat.sends[1][1]
    assert (root/"turn-1"/"ci-observation.json").exists()


def test_ci_observation_exact_run_step_marker_and_scope(monkeypatch):
    from codexia_manual_agent.standalone_host import ci_observation as ci, tasks as task
    spec=dict(repository="kymuco/demo",branch="pilot/a",head="a"*40,run_id=123,
              job="tests",step="Run JS",marker="JS_OK")
    assert ci.request(task.j.canonical(spec),"Read kymuco/demo") == spec
    assert ci.request(task.j.canonical(spec),"Read kymuco/demo-other") is None
    run=dict(id=123,head_sha=spec["head"],head_branch=spec["branch"],
             repository={"full_name":spec["repository"]},head_repository={"full_name":spec["repository"]},
             run_attempt=2,status="completed",conclusion="success")
    job=dict(id=456,run_id=123,head_sha=spec["head"],name="tests",conclusion="success",
             steps=[dict(name="Run JS",conclusion="success")])
    def api(path,body=None):
        assert body is None
        if path=="user":return {"login":"kymuco"}
        if "attempts/2/jobs" in path:return {"total_count":1,"jobs":[job]}
        return run
    monkeypatch.setattr(task,"api",api)
    monkeypatch.setattr(ci,"log_text",lambda p:"2026-12-23T01:02:03Z echo JS_OK\n")
    result=ci.observe(spec)
    assert result["step_found"] and result["step_conclusion"]=="success" and not result["marker_observed"]
    monkeypatch.setattr(ci,"log_text",lambda p:"2026-12-23T01:02:03Z JS_OK\n")
    assert ci.observe(spec)["marker_observed"]
    assert not ci.observe(dict(spec,head="b"*40))["status"]=="observed"
    assert not ci.observe(dict(spec,step="Missing"))["step_found"]


def test_native_activity_observes_only_canonical_turn_metadata(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import native_activity as activity
    nodes={
        "m": {"parent":"t","message":{"id":"assistant","author":{"role":"assistant"},
                                  "metadata":{"model_slug":"gpt-instant-fallback"}}},
        "t": {"parent":"a","message":{"id":"tool","author":{"role":"tool"},"content":{"secret":"private"}}},
        "a": {"parent":"u","message":{"id":"call","author":{"role":"assistant"},"recipient":"github"}},
        "u": {"parent":"old","message":{"id":"user","author":{"role":"user"}}},
        "old": {"parent":None,"message":{"id":"old-tool","author":{"role":"tool"}}}
    }
    result=activity.summarize(nodes,"m","user")
    assert result["tool_role_messages"]==result["directed_assistant_messages"]==1
    assert result["reported_model_slug"]=="gpt-instant-fallback"
    assert "private" not in str(result) and "zero does not" in result["limitation"]
    replies=iter(["Read\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: DELEGATE",
                  "No calls","Reported\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Analyze")
    assert task.drive(root)[0]=="DONE"
    turn=root/"turn-2"
    row=task.u.read_sealed(turn/"receipt.json")
    assert activity.read(turn,row)["tool_role_messages"]==0
    assert "worker_native_metadata" in chat.sends[2][1]
    assert "zero does not establish zero tool calls" in chat.sends[2][1]


def test_adaptive_recovery_keeps_rate_limit_and_missing_dispatch_distinct(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    class RequestError(Exception):
        status_code=429
        request_stage="conversation_fetch"
    chat.response_text=lambda p:"Check evidence\nSCOPE: read only\nCHECK: cite source\nCODEXIA_ACTION: SELF"
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    read=chat._get_conversation_payload
    calls=[]
    def interrupted(cid):
        calls.append(cid)
        # The pre-send recheck fails after dispatch identity was recorded.
        if len(calls)>1:
            raise RequestError("private")
        return read(cid)
    monkeypatch.setattr(chat,"_get_conversation_payload",interrupted)
    monkeypatch.setattr(recovery.time,"sleep",lambda _:pytest.fail("429 without delay"))
    assert task.drive(root)[0]=="WAITING"
    assert len(calls)==2 and len(chat.sends)==1
    turn=root/"turn-2"
    assert (turn/"dispatch.json").exists() and not (turn/"observed.json").exists()
    assert task.drive(root)[0]=="WAITING"
    assert len(calls)==3 and len(chat.sends)==1
    log=turn/"transport-2.json"
    assert task.u.read_sealed(log)["http_status"]==429 and "private" not in log.read_text()
    monkeypatch.setattr(chat,"_get_conversation_payload",read)
    with pytest.raises(j.Blocked,match="PROJECT_RECOVERY_DISPATCH_NOT_VISIBLE"):
        task.drive(root)
    assert len(chat.sends)==1 and not (turn/"receipt.json").exists()
    assert task.u.read_sealed(turn/"transport-3.json")["reason"]=="PROJECT_RECOVERY_DISPATCH_NOT_VISIBLE"


def test_adaptive_recovery_reads_pending_exact_user_then_finishes_without_send(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    class RequestError(Exception):
        status_code=429
        request_stage="conversation_fetch"
    replies=iter(["Check evidence\nSCOPE: read only\nCHECK: cite source\nCODEXIA_ACTION: SELF","Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    send=chat.send
    def lost(*a,**kw):
        send(*a,**kw)
        raise RequestError("private")
    monkeypatch.setattr(chat,"send",lost)
    assert task.drive(root)[0]=="WAITING"
    read=chat._get_conversation_payload
    delays=[]
    monkeypatch.setattr(recovery.time,"sleep",delays.append)
    final=read(chat.last)
    uid=final["mapping"][final["current_node"]]["parent"]
    calls=[]
    def delayed(cid):
        calls.append(cid)
        if len(calls)==1:
            return dict(final,current_node=uid)
        return read(cid)
    monkeypatch.setattr(chat,"_get_conversation_payload",delayed)
    assert task.drive(root)[0]=="DONE"
    assert len(chat.sends)==2 and len(calls)==2 and delays==[2]


def test_adaptive_recovery_does_not_poll_conflicting_active_branch(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    class RequestError(Exception):
        status_code=429
    replies=iter(["Check evidence\nSCOPE: read only\nCHECK: cite source\nCODEXIA_ACTION: SELF","Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    send=chat.send
    def lost(*a,**kw):
        send(*a,**kw)
        raise RequestError("private")
    monkeypatch.setattr(chat,"send",lost)
    assert task.drive(root)[0]=="WAITING"
    payload=chat.payloads[chat.last]
    user=payload["mapping"][payload["current_node"]]["parent"]
    # The dispatch is present but is no longer on the active branch.
    payload["current_node"]=payload["mapping"][user]["parent"]
    monkeypatch.setattr(recovery.time,"sleep",lambda _:pytest.fail("conflict is not pending"))
    with pytest.raises(j.Blocked,match="PROJECT_RECOVERY_BRANCH_CHANGED"):
        task.drive(root)
    assert len(chat.sends)==2 and not (root/"turn-2"/"receipt.json").exists()


@pytest.mark.parametrize("status,wait",[(503,2),(429,17)])
def test_adaptive_recovery_temporary_read_error_is_retried_only_by_read(tmp_path,monkeypatch,status,wait):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    class RequestError(Exception):
        status_code=429
        request_stage="conversation_fetch"
    replies=iter(["Check evidence\nSCOPE: read only\nCHECK: cite source\nCODEXIA_ACTION: SELF","Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    send=chat.send
    def lost(*a,**kw):
        send(*a,**kw)
        raise RequestError("private")
    monkeypatch.setattr(chat,"send",lost)
    assert task.drive(root)[0]=="WAITING"
    read=chat._get_conversation_payload
    delays=[];calls=[]
    monkeypatch.setattr(recovery.time,"sleep",delays.append)
    def transient(cid):
        calls.append(cid)
        if len(calls)==1:
            error=RequestError("private")
            error.status_code=status
            if status==429:
                error.retry_after=wait
            raise error
        return read(cid)
    monkeypatch.setattr(chat,"_get_conversation_payload",transient)
    assert task.drive(root)[0]=="DONE"
    assert len(chat.sends)==2 and len(calls)==2 and delays==[wait]


def _unseen_followup(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    class RequestError(Exception):
        status_code=429
        request_stage="conversation_fetch"
    replies=iter(["Check evidence\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: SELF",
                  "Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    read=chat._get_conversation_payload
    calls=[]
    def interrupted(cid):
        calls.append(cid)
        if len(calls)>1:
            raise RequestError("private")
        return read(cid)
    monkeypatch.setattr(chat,"_get_conversation_payload",interrupted)
    assert task.drive(root)[0]=="WAITING"
    monkeypatch.setattr(chat,"_get_conversation_payload",read)
    assert len(chat.sends)==1
    return task,chat,root,RequestError


def test_operator_retry_unseen_preserves_original_and_continues_exact_task(tmp_path,monkeypatch,capsys):
    from codexia_manual_agent.cli import main
    task,chat,root,_=_unseen_followup(tmp_path,monkeypatch)
    turn=root/"turn-2"
    original={p.name:p.read_bytes() for p in turn.glob("*.json")}
    with pytest.raises(j.Blocked,match="PROJECT_RECOVERY_DISPATCH_NOT_VISIBLE"):
        task.drive(root)
    assert len(chat.sends)==1 and not (turn/"retry-authorized.json").exists()
    assert main(["ask","--resume",root.name,"--retry-unseen"])==0
    assert all((turn/name).read_bytes()==data for name,data in original.items())
    assert not (turn/"receipt.json").exists()
    retry=turn/"retry"
    old=task.u.read_sealed(turn/"dispatch.json")["identity"]
    new=task.u.read_sealed(retry/"dispatch.json")["identity"]
    assert old["user_message_id"]!=new["user_message_id"]
    assert old["conversation_id"]==new["conversation_id"] and old["parent_message_id"]==new["parent_message_id"]
    assert len(chat.sends)==2
    assert "Operator-approved recovery" in chat.sends[-1][1]
    assert task.drive(root)[0]=="DONE" and len(chat.sends)==2
    assert main(["history",root.name])==0
    assert "turn-2/retry" in capsys.readouterr().out
    following=task.start("Next",after=root.name)
    assert task.u.read_sealed(following/"task.json")["parent"]["anchor"]==task.u.read_sealed(retry/"receipt.json")["anchor"]


def test_operator_retry_never_replaces_a_late_visible_response(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    class RequestError(Exception):
        status_code=429
    replies=iter(["Check evidence\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: SELF",
                  "Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    send=chat.send
    def lost(*a,**kw):
        send(*a,**kw)
        raise RequestError("private")
    monkeypatch.setattr(chat,"send",lost)
    assert task.drive(root)[0]=="WAITING"
    assert task.drive(root,retry_unseen=True)[0]=="DONE"
    assert len(chat.sends)==2 and not (root/"turn-2"/"retry-authorized.json").exists()


def test_operator_retry_stops_if_original_dispatch_appears_before_send(tmp_path,monkeypatch):
    task,chat,root,_=_unseen_followup(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    turn=root/"turn-2"
    original=recovery.approve_retry
    def appeared(path,intent):
        original(path,intent)
        old=task.u.read_sealed(path/"dispatch.json")["identity"]
        payload=chat.payloads[chat.last]
        uid=old["user_message_id"]
        # A late user node on a non-current branch must still stop the retry.
        payload["mapping"][uid]={"parent":payload["current_node"],
                                "message":{"id":uid,"author":{"role":"user"},"content":{"parts":["late"]}}}
    monkeypatch.setattr(recovery,"approve_retry",appeared)
    with pytest.raises(j.Blocked,match="TASK_SUPERSEDED_DISPATCH_VISIBLE"):
        task.drive(root,retry_unseen=True)
    assert len(chat.sends)==1 and (turn/"retry-authorized.json").exists()
    with pytest.raises(j.Blocked,match="TASK_SUPERSEDED_DISPATCH_VISIBLE"):
        task.drive(root)
    assert len(chat.sends)==1 and not (turn/"retry"/"claimed.json").exists()


def test_operator_retry_lost_new_response_is_recovered_without_new_attempt(tmp_path,monkeypatch):
    task,chat,root,RequestError=_unseen_followup(tmp_path,monkeypatch)
    send=chat.send
    def lost(*a,**kw):
        send(*a,**kw)
        raise RequestError("private")
    monkeypatch.setattr(chat,"send",lost)
    assert task.drive(root,retry_unseen=True)[0]=="WAITING"
    assert len(chat.sends)==2
    retry=root/"turn-2"/"retry"
    assert (retry/"dispatch.json").exists() and not (retry/"receipt.json").exists()
    with pytest.raises(j.Blocked,match="TASK_RETRY_REQUIRES_UNSEEN_DISPATCH"):
        task.drive(root,retry_unseen=True)
    assert len(chat.sends)==2
    assert task.drive(root)[0]=="DONE" and len(chat.sends)==2


def test_retry_unseen_on_new_task_does_not_send(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    root=task.start("Review")
    with pytest.raises(j.Blocked,match="TASK_RETRY_REQUIRES_UNSEEN_DISPATCH"):
        task.drive(root,retry_unseen=True)
    assert not chat.sends


def test_waiting_for_visible_pending_turn_survives_restart(tmp_path,monkeypatch,capsys):
    from codexia_manual_agent.cli import main
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["Check evidence\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: SELF",
                  "Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    send=chat.send
    read=chat._get_conversation_payload
    def lost(*a,**kw):
        send(*a,**kw)
        raise TimeoutError("private")
    monkeypatch.setattr(chat,"send",lost)
    def pending(cid):
        payload=read(cid)
        node=payload["mapping"][payload["current_node"]]
        if len(chat.sends)==2:
            return dict(payload,current_node=node["parent"])
        return payload
    monkeypatch.setattr(chat,"_get_conversation_payload",pending)
    monkeypatch.setattr(recovery.time,"sleep",lambda _:None)
    # Known exact user turn, but no completed response in this invocation.
    assert task.drive(root)[0]=="WAITING"
    assert len(chat.sends)==2 and not (root/"result.json").exists()
    waiting=recovery.active_wait(root/"turn-2")
    assert waiting["provider_state"]=="user_visible" and waiting["reason"]=="reply_pending"
    assert main(["tasks"])==0 and "WAITING" in capsys.readouterr().out
    assert main(["show",root.name])==0 and "WAITING" in capsys.readouterr().out
    monkeypatch.setattr(chat,"_get_conversation_payload",read)
    assert task.drive(root)[0]=="DONE" and len(chat.sends)==2
    assert recovery.active_wait(root/"turn-2") is None


def test_waiting_for_rate_limit_preserves_until_across_resume(tmp_path,monkeypatch,capsys):
    from codexia_manual_agent.cli import main
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    task,chat=_task_env(tmp_path,monkeypatch)
    class RateLimit(Exception):
        status_code=429
        retry_after=180
        request_stage="conversation_fetch"
    replies=iter(["Check evidence\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: SELF",
                  "Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    send=chat.send
    calls=[]
    read=chat._get_conversation_payload
    def limited(*a,**kw):
        send(*a,**kw)
        raise RateLimit("private")
    monkeypatch.setattr(chat,"send",limited)
    clock=[1000]
    monkeypatch.setattr(recovery.time,"time",lambda:clock[0])
    monkeypatch.setattr(recovery.time,"sleep",lambda _:pytest.fail("must return durable wait"))
    assert task.drive(root)[0]=="WAITING"
    waiting=recovery.active_wait(root/"turn-2")
    assert waiting["retry_not_before"]==1180
    assert waiting["provider_state"]=="outcome_unknown"
    assert waiting["reason"]=="rate_limited"
    def counted(cid):
        calls.append(cid)
        return read(cid)
    monkeypatch.setattr(chat,"_get_conversation_payload",counted)
    clock[0]=1179
    assert main(["ask","--resume",root.name])==0
    assert "WAITING" in capsys.readouterr().out
    assert not calls and len(chat.sends)==2 and not (root/"result.json").exists()
    clock[0]=1180
    assert task.drive(root)[0]=="DONE" and len(calls)==1 and len(chat.sends)==2


def test_waiting_after_returned_response_ids_preserves_read_side_cooldown(tmp_path,monkeypatch):
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    task,chat=_task_env(tmp_path,monkeypatch)
    class RateLimit(Exception):
        status_code=429
        retry_after=180
        request_stage="conversation_fetch"
    chat.response_text=lambda p:"Verified\nCODEXIA_ACTION: DONE"
    root=task.start("Review")
    read=chat._get_conversation_payload
    calls=[]
    def limited(cid):
        calls.append(cid)
        raise RateLimit("private")
    monkeypatch.setattr(chat,"_get_conversation_payload",limited)
    clock=[1000]
    monkeypatch.setattr(recovery.time,"time",lambda:clock[0])
    assert task.drive(root)[0]=="WAITING"
    turn=root/"turn-1"
    assert (turn/"observed.json").exists() and not (turn/"receipt.json").exists()
    waiting=recovery.active_wait(turn)
    assert waiting["provider_state"]=="response_ids_recorded"
    assert waiting["retry_not_before"]==1180
    assert task.drive(root)[0]=="WAITING"
    assert len(calls)==1 and len(chat.sends)==1
    clock[0]=1180
    monkeypatch.setattr(chat,"_get_conversation_payload",read)
    assert task.drive(root)[0]=="DONE" and len(chat.sends)==1


def test_observed_pending_turn_cannot_be_replaced_if_it_later_disappears(tmp_path,monkeypatch):
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["Check evidence\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: SELF",
                  "Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    read=chat._get_conversation_payload
    original=read(chat.last)
    # Copy the initially canonical history before its mutable fixture changes.
    import copy
    original=copy.deepcopy(original)
    send=chat.send
    def lost(*a,**kw):
        send(*a,**kw)
        raise TimeoutError("private")
    monkeypatch.setattr(chat,"send",lost)
    def pending(cid):
        payload=read(cid)
        if len(chat.sends)==2:
            return dict(payload,current_node=payload["mapping"][payload["current_node"]]["parent"])
        return payload
    monkeypatch.setattr(chat,"_get_conversation_payload",pending)
    monkeypatch.setattr(recovery.time,"sleep",lambda _:None)
    assert task.drive(root)[0]=="WAITING"
    monkeypatch.setattr(chat,"_get_conversation_payload",lambda _:original)
    with pytest.raises(j.Blocked,match="TASK_RETRY_PREVIOUSLY_VISIBLE"):
        task.drive(root,retry_unseen=True)
    assert len(chat.sends)==2
    assert not (root/"turn-2"/"retry-authorized.json").exists()
    assert recovery.active_wait(root/"turn-2") is None


def test_interrupting_inline_cooldown_keeps_wait_and_never_reads_early(tmp_path,monkeypatch):
    from codexia_manual_agent.cli import main
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    task,chat=_task_env(tmp_path,monkeypatch)
    class RateLimit(Exception):
        status_code=429
        retry_after=17
        request_stage="conversation_fetch"
    replies=iter(["Check evidence\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: SELF",
                  "Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    send=chat.send
    def lost(*a,**kw):
        send(*a,**kw)
        raise RateLimit("private")
    monkeypatch.setattr(chat,"send",lost)
    clock=[1000]
    monkeypatch.setattr(recovery.time,"time",lambda:clock[0])
    def cancel(seconds):
        assert seconds==17
        raise KeyboardInterrupt()
    monkeypatch.setattr(recovery.time,"sleep",cancel)
    assert main(["ask","--resume",root.name])==130
    assert recovery.active_wait(root/"turn-2")["retry_not_before"]==1017
    read=chat._get_conversation_payload
    monkeypatch.setattr(chat,"_get_conversation_payload",lambda _:pytest.fail("early read"))
    assert task.drive(root)[0]=="WAITING"
    assert len(chat.sends)==2
    clock[0]=1017
    monkeypatch.setattr(chat,"_get_conversation_payload",read)
    assert task.drive(root)[0]=="DONE" and len(chat.sends)==2


def test_foreground_wait_continues_visible_reply_without_manual_resume(tmp_path,monkeypatch,capsys):
    from codexia_manual_agent.cli import main
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["Check evidence\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: SELF",
                  "Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    send=chat.send
    read=chat._get_conversation_payload
    def lost(*a,**kw):
        send(*a,**kw)
        raise TimeoutError("private")
    monkeypatch.setattr(chat,"send",lost)
    waits=[]; reads=[]
    def pending(cid):
        payload=read(cid)
        if len(chat.sends)==2:
            reads.append(cid)
            if len(reads)<=3:
                return dict(payload,current_node=payload["mapping"][payload["current_node"]]["parent"])
        return payload
    monkeypatch.setattr(chat,"_get_conversation_payload",pending)
    monkeypatch.setattr(recovery.time,"sleep",waits.append)
    assert main(["ask","--resume",root.name,"--wait"])==0
    assert "WAITING" in capsys.readouterr().out
    assert waits==[2,5,15] and len(reads)==4 and len(chat.sends)==2
    assert task.saved(root)[0]=="DONE"


@pytest.mark.parametrize("retry_after",[None,180])
def test_foreground_wait_never_retries_unknown_cooldown_or_reads_early(tmp_path,monkeypatch,retry_after):
    from codexia_manual_agent.cli import main
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    task,chat=_task_env(tmp_path,monkeypatch)
    class RateLimit(Exception):
        status_code=429
        request_stage="conversation_fetch"
    replies=iter(["Check evidence\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: SELF",
                  "Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    send=chat.send
    def lost(*a,**kw):
        send(*a,**kw)
        error=RateLimit("private")
        error.retry_after=retry_after
        raise error
    monkeypatch.setattr(chat,"send",lost)
    clock=[1000]
    monkeypatch.setattr(recovery.time,"time",lambda:clock[0])
    read=chat._get_conversation_payload
    calls=[]; waits=[]
    def checked(cid):
        if len(chat.sends)==2:
            assert retry_after is not None and clock[0]>=1000+retry_after
            calls.append(cid)
        return read(cid)
    monkeypatch.setattr(chat,"_get_conversation_payload",checked)
    def sleep(seconds):
        waits.append(seconds)
        clock[0]+=seconds
    monkeypatch.setattr(recovery.time,"sleep",sleep)
    assert main(["ask","--resume",root.name,"--wait"])==0
    assert len(chat.sends)==2
    if retry_after is None:
        assert not calls and not waits and not (root/"result.json").exists()
    else:
        assert waits==[180] and len(calls)==1 and task.saved(root)[0]=="DONE"


def test_foreground_wait_cancel_retains_same_dispatch_and_rejects_unsafe_flags(tmp_path,monkeypatch):
    from codexia_manual_agent.cli import main
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    task,chat=_task_env(tmp_path,monkeypatch)
    class RateLimit(Exception):
        status_code=429
        retry_after=180
    replies=iter(["Check evidence\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: SELF",
                  "Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    for option in (["--retry-unseen"],["--recover-chat","unknown"],["--max-turns","1"]):
        assert main(["ask","--resume",root.name,"--wait",*option])==1
        assert len(chat.sends)==1
    send=chat.send
    def lost(*a,**kw):
        send(*a,**kw)
        raise RateLimit("private")
    monkeypatch.setattr(chat,"send",lost)
    def cancel(seconds):
        assert seconds<=180 and seconds>0
        raise KeyboardInterrupt()
    monkeypatch.setattr(recovery.time,"sleep",cancel)
    assert main(["ask","--resume",root.name,"--wait"])==130
    assert len(chat.sends)==2 and recovery.active_wait(root/"turn-2") is not None
    assert not (root/"result.json").exists()


def test_full_transport_journal_fails_closed_before_read_or_send(tmp_path,monkeypatch):
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    task,chat=_task_env(tmp_path,monkeypatch)
    chat.response_text=lambda p:"Check evidence\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: SELF"
    root=task.start("Review")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    original=recovery.diagnostics
    monkeypatch.setattr(recovery,"diagnostics",
                        lambda path:[None]*10000 if path.name=="turn-2" else original(path))
    monkeypatch.setattr(chat,"_get_conversation_payload",lambda _:pytest.fail("read on full journal"))
    with pytest.raises(j.Blocked,match="TASK_TRANSPORT_JOURNAL_FULL"):
        task.drive(root)
    assert len(chat.sends)==1
    exists=recovery.cp._exists
    monkeypatch.setattr(recovery.cp,"_exists",lambda path:path.name.startswith("transport-") or exists(path))
    with pytest.raises(j.Blocked,match="TASK_TRANSPORT_JOURNAL_FULL"):
        recovery.diagnose(root/"turn-2",TimeoutError("private"))

def test_after_reanchors_only_before_dispatch_and_replays(tmp_path,monkeypatch,capsys):
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["Inspect\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: DELEGATE",
                  "Evidence","Initial report\nCODEXIA_ACTION: DONE",
                  "Continue\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: DELEGATE",
                  "New evidence","Follow-up report\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Review kymuco/demo")
    assert task.drive(root)[0]=="DONE"
    old_controller,old_worker=chat.sends[0][0],chat.sends[1][0]
    child=task.start("Continue",after=root.name)
    current=chat.payloads[old_controller]
    current["mapping"][current["current_node"]]["message"]["content"]["parts"]=["Externally edited"]
    assert task.drive(child,max_turns=1)[0]=="PAUSED"
    turn=child/"turn-1"
    original=(turn/"intent.json").read_bytes()
    assert (turn/"reanchor-authorized.json").is_file()
    assert not any((turn/k).exists() for k in ("claimed.json","dispatch.json","receipt.json"))
    assert (turn/"reanchor"/"receipt.json").is_file()
    assert chat.sends[3][0] not in (old_controller,old_worker)
    assert "Initial report" in chat.sends[3][1] and "Review kymuco/demo" in chat.sends[3][1]
    assert "Reconcile" in chat.sends[3][1]
    assert task.drive(child)==("DONE","Follow-up report\n")
    assert (turn/"intent.json").read_bytes()==original
    assert len(chat.sends)==6 and chat.sends[4][0] not in (old_controller,old_worker,chat.sends[3][0])
    assert chat.sends[5][0]==chat.sends[3][0]
    task.history(child)
    assert "turn-1/reanchor" in capsys.readouterr().out
    next_task=task.start("Another follow-up",after=child.name)
    assert task.u.read_sealed(next_task/"task.json")["parent"]["anchor"]["conversation_id"]==chat.sends[5][0]


def test_after_reanchor_never_after_claim(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import chat_provisioning as cp
    chat.response_text=lambda p:"Initial\nCODEXIA_ACTION: DONE"
    root=task.start("Review kymuco/demo")
    task.drive(root)
    child=task.start("Continue",after=root.name)
    original=cp._current_parent
    calls=[]
    def changed(*a,**kw):
        calls.append(1)
        if len(calls)==2:
            raise j.Blocked("COGNITION_PARENT_CHANGED")
        return original(*a,**kw)
    monkeypatch.setattr(cp,"_current_parent",changed)
    with pytest.raises(j.Blocked):
        task.drive(child)
    turn=child/"turn-1"
    assert (turn/"claimed.json").is_file() and (turn/"dispatch.json").is_file()
    assert not (turn/"reanchor-authorized.json").exists()
    assert len(chat.sends)==1


def test_in_task_parent_change_remains_blocked(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    chat.response_text=lambda p:"Inspect\nSCOPE: read only\nCHECK: source\nCODEXIA_ACTION: SELF"
    root=task.start("Review kymuco/demo")
    assert task.drive(root,max_turns=1)[0]=="PAUSED"
    payload=chat.payloads[chat.last]
    payload["mapping"][payload["current_node"]]["message"]["content"]["parts"]=["Changed"]
    with pytest.raises(j.Blocked,match="COGNITION_PARENT_CHANGED"):
        task.drive(root)
    assert len(chat.sends)==1 and not (root/"turn-2"/"reanchor-authorized.json").exists()


def test_after_ci_scope_inherits_human_goal_not_report(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import ci_observation as ci
    spec=dict(repository="kymuco/demo",branch="pilot/a",head="a"*40,run_id=123,
              job="tests",step="JS",marker="JS_OK")
    calls=[]
    monkeypatch.setattr(ci,"observe",lambda s:(calls.append(s) or {"status":"observed"}))
    chat.response_text=lambda p:"Report mentions kymuco/unrelated\nCODEXIA_ACTION: DONE"
    root=task.start("Review kymuco/demo")
    task.drive(root)
    next_task=task.start("Continue the task",after=root.name)
    task.drive(next_task)
    child=task.start("Verify CI",after=next_task.name)
    replies=iter([task.j.canonical(spec)+"\nCODEXIA_ACTION: CI_CHECK",
                  "Verified\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    assert task.drive(child)[0]=="DONE"
    assert calls==[spec]
    job=task.u.read_sealed(child/"task.json")
    assert ci.request(task.j.canonical(dict(spec,repository="kymuco/unrelated")),ci.scope_goal(job)) is None
    changed=task.start("Review kymuco/other instead",after=child.name)
    updated=task.u.read_sealed(changed/"task.json")
    assert ci.request(task.j.canonical(spec),ci.scope_goal(updated)) is None
    assert ci.request(task.j.canonical(dict(spec,repository="kymuco/other")),ci.scope_goal(updated))
    assert "branch rules" in chat.sends[0][1]


def test_new_worker_prompt_requests_branch_rule_preflight(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    replies=iter(["Implement\nSCOPE: kymuco/demo feature branch only\nCHECK: evidence\nCODEXIA_ACTION: DELEGATE",
                  "Prepared","Done\nCODEXIA_ACTION: DONE"])
    chat.response_text=lambda p:next(replies)
    root=task.start("Fix kymuco/demo")
    task.drive(root)
    assert all("branch rules" in p and "Never change rules" in p for _,p in chat.sends)

def test_after_reanchor_marker_survives_restart_and_terminal_receipt(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import task_recovery as recovery
    chat.response_text=lambda p:"Initial\nCODEXIA_ACTION: DONE"
    root=task.start("Review kymuco/demo")
    task.drive(root)
    child=task.start("Continue",after=root.name)
    payload=chat.payloads[chat.last]
    payload["mapping"][payload["current_node"]]["message"]["content"]["parts"]=["Changed"]
    original=recovery.approve_reanchor
    def interrupted(path,intent):
        original(path,intent)
        raise RuntimeError("simulated process stop")
    monkeypatch.setattr(recovery,"approve_reanchor",interrupted)
    with pytest.raises(RuntimeError,match="simulated process stop"):
        task.drive(child)
    assert len(chat.sends)==1
    monkeypatch.setattr(recovery,"approve_reanchor",original)
    chat.response_text=lambda p:"Verified\nCODEXIA_ACTION: DONE"
    assert task.drive(child)==("DONE","Verified\n")
    assert len(chat.sends)==2 and chat.sends[0][0]!=chat.sends[1][0]
    assert task.drive(child)[0]=="DONE" and len(chat.sends)==2
    following=task.start("Next",after=child.name)
    assert task.u.read_sealed(following/"task.json")["parent"]["anchor"]["conversation_id"]==chat.sends[1][0]

def test_existing_followup_intent_can_reanchor_with_new_runtime(tmp_path,monkeypatch):
    task,chat=_task_env(tmp_path,monkeypatch)
    from codexia_manual_agent.standalone_host import adaptive_prompt as prompts
    from codexia_manual_agent.standalone_host import adaptive_task as adaptive, continuous as loop
    chat.response_text=lambda p:"Prior result\nCODEXIA_ACTION: DONE"
    root=task.start("Review kymuco/demo")
    task.drive(root)
    child=task.start("Continue",after=root.name)
    # The pre-upgrade task has neither new field. Its original intent must
    # still match byte-for-byte; only the separate recovery attempt is new.
    job=task.u.read_sealed(child/"task.json")
    for key in ("sha256","prompt_policy","ci_scope_goal"):
        job.pop(key)
    job=task.u.seal(job)
    (child/"task.json").unlink()
    task.rt.write_new(child/"task.json",job)
    prompt=prompts.message(job,"controller",None,None,task.GITHUB_MENTION,
                            adaptive.route,j.canonical,None,None,None)
    body=loop.bind(job,1,"controller",prompt,job["parent"])
    del body["sha256"]
    intent=task.u.seal(dict(body,observe_native_activity=True))
    turn=loop.checkpoint(child,1)
    task.rt.write_new(turn/"intent.json",intent)
    original=(turn/"intent.json").read_bytes()
    payload=chat.payloads[chat.last]
    payload["mapping"][payload["current_node"]]["message"]["content"]["parts"]=["Changed"]
    chat.response_text=lambda p:"Recovered\nCODEXIA_ACTION: DONE"
    assert task.drive(child)==("DONE","Recovered\n")
    assert (turn/"intent.json").read_bytes()==original
    assert "branch rules" not in prompt and "branch rules" in chat.sends[-1][1]
    assert len(chat.sends)==2

def test_ci_scope_recognizes_explicit_github_url_and_never_reuses_old_repo():
    from codexia_manual_agent.standalone_host import ci_observation as ci, tasks as task
    spec=dict(repository="kymuco/demo",branch="pilot/a",head="a"*40,run_id=123,
              job="tests",step="JS",marker="JS_OK")
    job=dict(goal="Review https://github.com/kymuco/other/pull/1",
             ci_scope_goal="Review kymuco/demo")
    assert ci.scope_goal(job)==job["goal"]
    assert ci.request(task.j.canonical(spec),ci.scope_goal(job)) is None
    assert ci.request(task.j.canonical(dict(spec,repository="kymuco/other")),ci.scope_goal(job))
    assert ci.request(task.j.canonical(spec),"Review https://github.com/kymuco/demo-other") is None
    assert ci.request(task.j.canonical(spec),"Review https://github.com/kymuco/demo") == spec

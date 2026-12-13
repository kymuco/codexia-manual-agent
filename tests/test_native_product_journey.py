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
        out=ps.delegate_native(*args,**kwargs,follow_through_image=IMAGE,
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
        follow_through_image=IMAGE,run=lambda *a:pytest.fail("duplicate execution"))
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

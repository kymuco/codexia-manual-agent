"""Research judgment proposes, never admits, an exact-current experiment."""
import json
import pytest
from codexia_manual_agent.standalone_host import (
    native_work as nw, native_verification as nv, native_review as nr,
    program_authority as j, product_registry as r,
)
from test_native_verification import setup, WITNESS, IMAGE
from test_native_work_link import _verification_fixture
from test_chat_provisioning import ChatFixture
from test_dw92c_admission import env


class Reviewer(ChatFixture):
    def __init__(self,decision="propose"):
        super().__init__()
        self.decision=decision
    def response_text(self,prompt):
        material=json.loads(prompt.split("\nDATA:\n",1)[1])
        binding=material.pop("binding")
        assert binding==j.digest(material)
        assert material["publication"]["head"]
        assert "Improve square."==material["goal"]
        assert "DO_NOT_EXPORT_AUTH_BYTES" not in prompt
        if self.decision=="stop":
            return j.canonical(dict(binding=binding,decision="stop",reason="No useful further experiment."))
        row=next(x for x in material["changes"] if x["path"]=="src/math.py")
        assert "return x*x" in row["candidate"]["text"]
        return j.canonical(dict(binding=binding if self.decision!="bad-binding" else "0"*64,
                                decision="propose",question="Does square(3) return nine?",
                                reason="The implementation changed multiplication.",
                                falsifier="Candidate does not return nine.",
                                path=row["path"],excerpt="return x*x",
                                witness=WITNESS.decode()))


def research(env,linked,feedback,reviewer,approve=lambda:None):
    from codexia_manual_agent.standalone_host import native_research as ns
    return ns.propose(env[0],linked["work_id"],approve=approve,
                      read=feedback.transport["read"],client_for=lambda *a,**k:reviewer,
                      canonical=reviewer.canonical)


def test_research_selects_experiment_and_reuses_existing_executor(env,monkeypatch):
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    reviewer=Reviewer();consents=[]
    out=research(env,linked,feedback,reviewer,lambda:consents.append("research"))
    assert out["state"]=="research_proposed" and out["evidence_count"]==3
    assert out["proposal"]["witness_sha256"]
    assert not out["execution_authorized"] and not out["goal_completed"]
    assert reviewer.last!=chat.last and len(reviewer.sends)==1
    assert r.status(env[0],linked["work_id"])["evidence_count"]==3
    again=research(env,linked,feedback,reviewer,lambda:pytest.fail("duplicate approval"))
    assert again["proposal"]==out["proposal"] and len(reviewer.sends)==1
    calls=[]
    def run(image,name,runner,target,snapshot):
        import base64
        row=next(x for x in snapshot["files"] if x["path"]==nv.WITNESS_PATH)
        assert base64.b64decode(row["content"])==WITNESS
        calls.append(snapshot["variant"])
        return dict(status="completed",returncode=int(len(calls)==1),
                    output="observed",truncated=False)
    result=nv.verify_native(env[0],linked["work_id"],IMAGE,None,
                             approve=lambda:consents.append("execute"),
                             read=feedback.transport["read"],run=run)
    assert result["evidence_count"]==4 and calls==["baseline","candidate"]
    assert consents==["research","execute"]
    assert len(chat.sends)==len(approvals)==1 and not api.writes
    assert len(reviewer.sends)==1


def test_research_stop_does_not_create_execution_or_review(env,monkeypatch):
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    reviewer=Reviewer("stop")
    out=research(env,linked,feedback,reviewer)
    assert out["state"]=="research_stopped" and out["evidence_count"]==3
    assert out["proposal"]["decision"]=="stop" and not out["goal_completed"]
    with pytest.raises(j.Blocked,match="NATIVE_RESEARCH_NO_WITNESS"):
        nv.verify_native(env[0],linked["work_id"],IMAGE,None,
                         read=feedback.transport["read"],approve=lambda:pytest.fail("approval"),
                         run=lambda *a:pytest.fail("execution"))
    assert len(reviewer.sends)==1 and len(chat.sends)==1 and not api.writes


def test_research_lost_or_invalid_never_replays(env,monkeypatch):
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    reviewer=Reviewer();reviewer.mode="lost"
    with pytest.raises(TimeoutError):
        research(env,linked,feedback,reviewer)
    reviewer.mode="normal"
    with pytest.raises(j.Blocked,match="BOOTSTRAP_OUTCOME_UNKNOWN"):
        research(env,linked,feedback,reviewer,lambda:pytest.fail("approval"))
    assert len(reviewer.sends)==1 and len(chat.sends)==1 and not api.writes
    assert r.status(env[0],linked["work_id"])["evidence_count"]==2


def test_research_rejects_bad_binding_and_does_not_execute(env,monkeypatch):
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    reviewer=Reviewer("bad-binding")
    with pytest.raises(j.Blocked,match="NATIVE_RESEARCH_BINDING"):
        research(env,linked,feedback,reviewer)
    with pytest.raises(j.Blocked,match="NATIVE_RESEARCH_BINDING"):
        research(env,linked,feedback,reviewer,lambda:pytest.fail("approval"))
    assert len(reviewer.sends)==1 and r.status(env[0],linked["work_id"])["evidence_count"]==2
    assert len(chat.sends)==1 and not api.writes


def test_research_respects_existing_review_pause(env,monkeypatch):
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    spec,data=_verification_fixture(linked)
    nr.record_review(env[0],linked["work_id"],spec,read=feedback.transport["read"],
                     verifier_read=data.__getitem__,approve=lambda:None)
    reviewer=Reviewer()
    with pytest.raises(j.Blocked,match="NATIVE_RESEARCH_REVIEWED"):
        research(env,linked,feedback,reviewer,lambda:pytest.fail("approval"))
    assert not reviewer.sends and len(chat.sends)==1 and not api.writes

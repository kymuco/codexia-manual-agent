"""Native feedback reuses exact durable chat and draft identity, without host writes."""
import copy
from pathlib import Path
import pytest
from codexia_manual_agent.standalone_host import (
    native_feedback as nf, native_delegation as nd, program_authority as j,
    cwa_transport as u, product_registry as r, product_cli as cli,
)
from test_dw92c_admission import env
from test_chat_provisioning import ChatFixture
from test_project_discovery import DiscoveryRead


class Chat(ChatFixture):
    def __init__(self, effect):
        super().__init__()
        self.effect=effect
        self.parents=[]
        self.judgment=None
    def response_text(self,prompt):
        if len(self.sends)==1:
            self.effect()
        report="Keep the useful result; no unnecessary changes."
        if "CODEXIA_JUDGMENT:" in prompt and self.judgment is not None:
            return report+"\n"+self.judgment(len(self.sends)-1)
        return report
    def send(self,prompt,**kw):
        assert kw["model"]=="gpt-6" and kw["reasoning_effort"]=="high"
        assert kw["verify_final_text"] is True
        self.parents.append(copy.deepcopy(kw["conversation"]))
        kw["model"]="gpt-6-instant"
        return super().send(prompt,**kw)


def prepare(env,monkeypatch,*,candidate_bytes=None,start=None,judgment=None):
    registry,_,req,api,_=env
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    read=DiscoveryRead(api)
    auth=req["transport"]["auth_file"]
    args=(registry,req["repository"],"Improve square.",auth)
    approvals=[]
    ident=dict(registry=str(r.base(registry)[0]),repository=args[1],goal=args[2],
               auth_file=u.settings(auth)["auth_file"],attempt="native-feedback-fixture")
    job=u.seal(dict(schema=nd.SCHEMA,identity=ident,settings=u.settings(auth)))
    branch=nd._branch(job)
    def effect():
        api.next_tree=copy.deepcopy(api.base)
        api.next_tree["src/math.py"]["sha"]=("8"*40 if candidate_bytes is None else nd.p.oid(candidate_bytes))
        api.commit_created=True
        api.refs[branch]=api.new_head
        api.pr=dict(number=7,state="open",draft=True,merged=False,
                    head=dict(ref=branch,sha=api.new_head,repo=dict(id=123)),
                    base=dict(ref="main",sha=api.git.commit,repo=dict(id=123)))
    def get(endpoint):
        if candidate_bytes is not None and endpoint.endswith("/git/blobs/"+nd.p.oid(candidate_bytes)):
            import base64
            return dict(sha=nd.p.oid(candidate_bytes),encoding="base64",
                        size=len(candidate_bytes),content=base64.b64encode(candidate_bytes).decode("ascii"))
        if "/compare/" in endpoint:
            start=endpoint.split("/compare/")[1].split("...")[0]
            return dict(merge_base_commit=dict(sha=start),status="ahead")
        if "/pulls?" in endpoint:
            return [copy.deepcopy(api.pr)] if api.pr else []
        return read(endpoint)
    chat=Chat(effect)
    def decide(number):
        choice=judgment(number,api.refs[branch]) if judgment is not None else dict(
            decision="review",head=api.refs[branch],reason="Ready for review.",next=None)
        return "CODEXIA_JUDGMENT: "+j.canonical(choice) if type(choice) is dict else choice
    chat.judgment=decide
    transport=dict(read=get,client_for=lambda *a,**k:chat,canonical=chat.canonical,
                   progress=lambda _:None,approve=lambda:approvals.append(True))
    begin=nd.delegate if start is None else start
    original=begin(*args,attempt=ident["attempt"],login="owner",**transport)
    assert original["state"]=="draft_ci_passed"
    def feedback(round=1,evidence="",**kw):
        return nf.continue_activity(registry,Path(original["activity"]),round=round,
                                    evidence=evidence,**dict(transport,**kw))
    def new_activity():
        return nd.delegate(*args,attempt="other",login="owner",**transport)
    feedback.transport=transport
    return original,chat,api,approvals,feedback,new_activity


def test_same_conversation_no_change_and_replay(env,monkeypatch):
    original,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    prior=chat.payloads[chat.last]["current_node"]
    out=feedback(evidence="Independent witness supports the exact tree.")
    assert out["state"]=="feedback_observed"
    assert out["same_conversation"] and out["conversation_id"]==original["conversation_id"]
    assert out["observation"]["publication"]==original["publication"]
    assert out["prior_tree_unchanged"] and not out["goal_completed"]
    assert chat.parents[1]==dict(conversation_id=chat.last,parent_message_id=prior)
    assert "Improve square." in chat.sends[1][1]
    assert "Independent witness supports the exact tree." in chat.sends[1][1]
    assert len(chat.sends)==len(approvals)==2 and not api.writes
    assert feedback(evidence="Independent witness supports the exact tree.")==dict(out,historical=True)
    assert len(chat.sends)==len(approvals)==2


def test_second_round_continues_latest_anchor(env,monkeypatch):
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    one=feedback()
    two=feedback(round=2)
    assert two["conversation_id"]==one["conversation_id"]
    assert chat.parents[2]["parent_message_id"]==one["assistant_message_id"]
    assert len(chat.sends)==len(approvals)==3 and not api.writes
    assert feedback()==dict(one,historical=True)


def test_unknown_feedback_blocks_new_activity_and_resend(env,monkeypatch):
    _,chat,api,approvals,feedback,new_activity=prepare(env,monkeypatch)
    chat.mode="lost"
    with pytest.raises(Exception):
        feedback()
    chat.mode="normal"
    out=feedback()
    assert out["state"]=="feedback_outcome_unknown"
    with pytest.raises(j.Blocked,match="NATIVE_FEEDBACK_PENDING"):
        new_activity()
    with pytest.raises(j.Blocked):
        feedback(round=2)
    assert len(chat.sends)==len(approvals)==2 and not api.writes


def test_changed_evidence_cannot_reuse_approved_round(env,monkeypatch):
    _,chat,api,_,feedback,_=prepare(env,monkeypatch)
    feedback(evidence="first")
    with pytest.raises(j.Blocked,match="FEEDBACK_EVIDENCE_CHANGED"):
        feedback(evidence="different")
    assert len(chat.sends)==2 and not api.writes


def test_decline_or_changed_base_prevents_send(env,monkeypatch):
    _,chat,api,_,feedback,_=prepare(env,monkeypatch)
    def decline():
        raise j.Blocked("DECLINED")
    with pytest.raises(j.Blocked,match="DECLINED"):
        feedback(approve=decline)
    assert len(chat.sends)==1
    def move():
        api.refs["main"]="0"*40
    with pytest.raises(j.Blocked):
        feedback(approve=move)
    assert len(chat.sends)==1 and not api.writes


def test_moved_existing_draft_prevents_feedback(env,monkeypatch):
    _,chat,api,_,feedback,_=prepare(env,monkeypatch)
    api.new_head="9"*40
    api.refs[api.pr["head"]["ref"]]=api.new_head
    api.pr["head"]["sha"]=api.new_head
    with pytest.raises(j.Blocked,match="FEEDBACK_DRAFT_MOVED"):
        feedback()
    assert len(chat.sends)==1 and not api.writes


def test_round_gap_rejected_before_send(env,monkeypatch):
    _,chat,api,_,feedback,_=prepare(env,monkeypatch)
    with pytest.raises(j.Blocked):
        feedback(round=2)
    assert len(chat.sends)==1 and not api.writes


def test_pending_ci_reobserved_without_resend(env,monkeypatch):
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    # Simulate connector completing a revision while CI is still queued.
    original=chat.response_text
    def revise(prompt):
        api.new_head="9"*40
        api.new_tree="7"*40
        api.next_tree["src/math.py"]["sha"]="6"*40
        branch=api.pr["head"]["ref"]
        api.refs[branch]=api.new_head
        api.pr["head"]["sha"]=api.new_head
        api.mode="pending"
        return original(prompt)
    chat.response_text=revise
    first=feedback()
    assert first["state"]=="feedback_ci_pending"
    assert first["prior_tree_unchanged"] is False
    api.mode="normal"
    final=feedback()
    assert final["state"]=="feedback_observed"
    assert final["observation"]["publication"]["head"]=="9"*40
    assert not final["goal_completed"] and len(chat.sends)==len(approvals)==2
    assert not api.writes


def test_cli_feedback_dispatches_without_new_goal(monkeypatch):
    import argparse
    from types import SimpleNamespace
    parser=argparse.ArgumentParser()
    cli.add_parser(parser.add_subparsers(dest="command"))
    args=parser.parse_args(["runtime","feedback","--registry","registry","--activity","activity",
                            "--round","2","--evidence","observed facts"])
    got=[]
    monkeypatch.setattr(nf,"continue_activity",lambda *a,**k:got.append((a,k)) or {"state":"test"})
    assert cli.dispatch(args,SimpleNamespace())=={"state":"test"}
    assert got[0][1]["round"]==2 and got[0][1]["evidence"]=="observed facts"


def test_project_advance_uses_current_activity_and_quiesces(env,monkeypatch):
    original,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    args=(env[0],env[2]["repository"])
    first=nf.advance_project(*args,**feedback.transport)
    assert first["state"]=="feedback_observed"
    assert first["conversation_id"]==original["conversation_id"]
    idle=nf.advance_project(*args,**feedback.transport)
    assert idle["state"]=="awaiting_new_evidence"
    assert idle["goal_completed"] is False
    assert len(chat.sends)==len(approvals)==2 and not api.writes


def test_project_advance_new_evidence_is_bound_and_deduplicated(env,monkeypatch):
    original,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    args=(env[0],env[2]["repository"])
    nf.advance_project(*args,**feedback.transport)
    with pytest.raises(j.Blocked,match="PROJECT_EVIDENCE_HEAD"):
        nf.advance_project(*args,evidence="new witness",evidence_head="0"*40,**feedback.transport)
    result=nf.advance_project(*args,evidence="new witness",evidence_head=original["publication"]["head"],**feedback.transport)
    assert result["round"]==2 and result["state"]=="feedback_observed"
    again=nf.advance_project(*args,evidence="new witness",evidence_head=original["publication"]["head"],**feedback.transport)
    assert again["state"]=="awaiting_new_evidence"
    assert len(chat.sends)==len(approvals)==3 and not api.writes


def test_project_advance_resumes_unknown_without_asking_or_resending(env,monkeypatch):
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    args=(env[0],env[2]["repository"])
    chat.mode="lost"
    with pytest.raises(Exception):
        nf.advance_project(*args,**feedback.transport)
    chat.mode="normal"
    out=nf.advance_project(*args,**feedback.transport)
    assert out["state"]=="feedback_outcome_unknown"
    assert len(chat.sends)==len(approvals)==2 and not api.writes


def test_project_advance_new_ci_after_revision_is_new_evidence(env,monkeypatch):
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch)
    args=(env[0],env[2]["repository"])
    original=chat.response_text
    def revise(prompt):
        api.new_head="9"*40
        api.new_tree="7"*40
        api.next_tree["src/math.py"]["sha"]="6"*40
        api.refs[api.pr["head"]["ref"]]=api.new_head
        api.pr["head"]["sha"]=api.new_head
        return original(prompt)
    chat.response_text=revise
    first=nf.advance_project(*args,**feedback.transport)
    assert first["state"]=="feedback_observed" and not first["prior_tree_unchanged"]
    chat.response_text=original
    second=nf.advance_project(*args,**feedback.transport)
    assert second["state"]=="feedback_observed" and second["round"]==2
    assert nf.advance_project(*args,**feedback.transport)["state"]=="awaiting_new_evidence"
    assert len(chat.sends)==len(approvals)==3 and not api.writes


def test_project_advance_missing_project_does_not_create_activity(env,monkeypatch):
    called=[]
    out=nf.advance_project(env[0],"example/missing",approve=lambda:called.append("approve"),
                           progress=lambda _:None,read=lambda _:pytest.fail("network"))
    assert out["state"]=="no_native_activity" and not called

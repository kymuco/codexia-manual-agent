"""Native development: real durable chat receipt, independent GET-only observations."""
import copy
from types import SimpleNamespace as NS
import pytest
from codexia_manual_agent.standalone_host import (
    native_delegation as nd, program_authority as j, cwa_transport as u,
    semantic_discovery as sd, project_discovery as d, product_cli as cli,
)
from test_dw92c_admission import env
from test_chat_provisioning import ChatFixture
from test_project_discovery import DiscoveryRead


class NativeChat(ChatFixture):
    def __init__(self, effect):
        super().__init__()
        self.effect=effect
    def response_text(self,prompt):
        self.effect()
        return "Normal prose report, not JSON."
    def send(self,prompt,**kw):
        assert kw["model"]=="gpt-6" and kw["reasoning_effort"]=="high"
        assert kw["verify_final_text"] is True and kw["conversation"] is None
        kw["model"]="gpt-6-instant"
        return super().send(prompt,**kw)


def setup(env,monkeypatch):
    registry,_,req,api,_=env
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    read=DiscoveryRead(api)
    args=(registry,req["repository"],"Improve square.",req["transport"]["auth_file"])
    calls=[]
    def invoke(chat,**kw):
        return nd.delegate(*args,attempt=kw.pop("attempt","native-test"),login="owner",
                           approve=kw.pop("approve",lambda:calls.append("approved")),progress=lambda _:None,
                           read=read,client_for=lambda *a,**k:chat,canonical=chat.canonical,**kw)
    return invoke,read,calls,args


def test_natural_report_and_no_draft_are_not_completion(env,monkeypatch):
    invoke,read,approvals,_=setup(env,monkeypatch)
    chat=NativeChat(lambda:None)
    result=invoke(chat)
    assert result["state"]=="attention_required" and result["report"]=="Normal prose report, not JSON."
    assert result["outer_chat_requests"]==1 and not result["goal_completed"]
    assert len(chat.sends)==len(approvals)==1 and not env[3].writes
    assert invoke(chat)==result and len(chat.sends)==1
    with pytest.raises(j.Blocked,match="PROJECT_RESEARCH_PENDING"):
        invoke(chat,attempt="new")
    assert len(chat.sends)==1


def test_unknown_send_never_replayed(env,monkeypatch):
    invoke,_,approvals,_=setup(env,monkeypatch)
    chat=NativeChat(lambda:None);chat.mode="lost"
    with pytest.raises(j.Blocked,match="NATIVE_OUTCOME_UNKNOWN"):
        invoke(chat)
    chat.mode="normal"
    result=invoke(chat)
    assert result["state"]=="native_outcome_unknown" and result["report"] is None
    assert len(chat.sends)==len(approvals)==1 and not env[3].writes


def test_decline_before_send(env,monkeypatch):
    invoke,_,_,_=setup(env,monkeypatch)
    chat=NativeChat(lambda:None)
    def decline():
        raise j.Blocked("START_DECLINED")
    with pytest.raises(j.Blocked,match="START_DECLINED"):
        invoke(chat,approve=decline)
    assert not chat.sends and not env[3].writes
    assert invoke(chat)["state"]=="attention_required"


def test_managed_cannot_adopt_native_job(env,monkeypatch):
    invoke,read,_,args=setup(env,monkeypatch)
    chat=NativeChat(lambda:None)
    invoke(chat)
    with pytest.raises(j.Blocked,match="NATIVE_ROUTE_CHANGED"):
        sd.discover(*args,attempt="native-test",read=read,launch=lambda *a:pytest.fail("send"),workspace=True)
    assert len(chat.sends)==1


def test_public_cli_explicit_opt_in(monkeypatch):
    import argparse
    parser=argparse.ArgumentParser()
    cli.add_parser(parser.add_subparsers(dest="command"))
    args=parser.parse_args(["runtime","delegate","--registry","registry","--repository","example/project",
                            "--auth-file","auth.json","--native-chat","--github-login","owner","Improve it."])
    received=[]
    monkeypatch.setattr(nd,"delegate",lambda *a,**k:received.append((a,k)) or {"state":"test"})
    assert cli.dispatch(args,NS())=={"state":"test"}
    assert received[0][1]["login"]=="owner"
    with pytest.raises(SystemExit):
        parser.parse_args(["runtime","delegate","--registry","registry","--repository","example/project",
                           "--native-chat","--remote","Improve it."])


def test_protected_leaf_detected_even_without_model_claim():
    assert nd._allowed("src/example.py",{"type":"blob","mode":"100644"})
    for path in (".github/workflows/ci.yml","src/.hidden","pyproject.toml"):
        assert not nd._allowed(path,{"type":"blob","mode":"100644"})
    assert not nd._allowed("src/example.py",{"type":"blob","mode":"120000"})

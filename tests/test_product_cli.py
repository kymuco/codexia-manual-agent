"""Installed CLI and child entrypoint; all external effects use test fixtures."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace as NS

import pytest

from codexia_manual_agent import cli
from codexia_manual_agent.standalone_host import (
    product_cli as c, product_service as service, cwa_child as child,
    cwa_transport as u, product_registry as r, program_authority as j,
    local_storage as rt,
)
from codexia_manual_agent.standalone_host.runtime_factory import RuntimeFactory
from test_dw92c_admission import env, ReadApi
from test_dw92b_adaptive import TwoDraftApi
from test_ajc01_quality_revision import QualityTransport
from codexia_manual_agent.standalone_host import adaptive_development_ports
from test_dw92d_native_transport import Client, fake_confirm, grant, payload, ModelFixture


@pytest.mark.parametrize("mode",["normal","missing","revoke","quality","quality_blocked"])
def test_installed_cli_lifecycle(env,monkeypatch,capsys,mode):
    registry,pilots,request,api,responses=env
    request["transport"].pop("supervisor_file")
    quality_mode=mode in ("quality","quality_blocked")
    if quality_mode:
        api=TwoDraftApi("normal")
        api.first=ReadApi();api.second=ReadApi();api.current=api.first
        api.second.new_head="9"*40;api.second.new_tree="8"*40
        request.update(pack="adaptive-development",repair_steps=[["test (3.11)","Tests"]],
                       quality_revision=True,max_rounds=2 if mode=="quality" else 1)
    request_path=pilots.parent/"request.json"
    plan_path=pilots.parent/"plan.json"
    rt.write_new(request_path,request)
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    cls=c.a.ex.GhApi
    original=cls.__init__
    def run(args,**kw):
        method=args[6]
        body=json.loads(kw["input"]) if method=="POST" else None
        return NS(returncode=0,stdout=json.dumps(api(method,args[2],body)))
    monkeypatch.setattr(cls,"__init__",lambda self,repo,**kw:original(self,repo,run=kw.get("run",run)))
    adaptive_cls=adaptive_development_ports.GhApi
    adaptive_original=adaptive_cls.__init__
    monkeypatch.setattr(adaptive_cls,"__init__",lambda self,repo,**kw:adaptive_original(self,repo,run=kw.get("run",run)))
    monkeypatch.setattr(c.a.ex.time,"sleep",lambda _:None)
    model=QualityTransport(api,"revise-review") if quality_mode else ModelFixture()
    model.anchors={cid:dict(pair[0]) for cid,pair in responses.items()}
    latest_text={cid:pair[1] for cid,pair in responses.items()}
    sends=[];reads=[];last_payload={}
    bind=RuntimeFactory().request_binding

    def launch(args,timeout,*,capture=False):
        parser=argparse.ArgumentParser()
        child.add_child_parsers(parser.add_subparsers(dest="action",required=True))
        x=parser.parse_args(args)
        if x.action=="latest":
            assert capture and timeout==u.READ_SECONDS
            return j.canonical(dict(anchor=model.latest(x.chat),text=latest_text[x.chat])).encode()
        assert not capture
        s,store,pending,g,ledger,intent=bind(x.root,x.request,active=x.action=="send")
        path=u.record_path(store,g.request_id)
        assert u.read_sealed(path/"intent.json")==intent
        prompt=u.render_prompt(pending.request)
        if x.action=="_observe":
            reads.append(g.request_id)
            client=NS(_get_conversation_payload=lambda cid:last_payload[g.request_id])
        else:
            sends.append(g.request_id)
            assert len(sends)==len(set(sends))
            result=model.send_once(g,prompt)
            latest_text[g.conversation_id]=result.response_text
            client=Client(g,prompt,path,mode="read-timeout" if mode=="missing" and len(sends)==1 else "ok",
                          text=result.response_text,assistant=result.assistant_message_id,user=result.user_message_id)
            last_payload[g.request_id]=client.payload
        child.execute(x,bind=bind,client_for=lambda *a,**k:client,confirm=fake_confirm)

    monkeypatch.setattr(c,"launch",launch)

    def command(action,*args,expected=0):
        code=cli.main(["runtime",action,"--registry",str(registry),*args])
        captured=capsys.readouterr()
        assert code==expected,captured.err
        return json.loads(captured.out) if captured.out else captured.err

    plan=command("plan","--request",str(request_path),"--plan",str(plan_path))
    assert plan["execution_authorized"] is False and not list(pilots.iterdir())
    assert not sends and not api.writes
    out=command("submit","--plan",str(plan_path),"--plan-sha256",plan["plan_sha256"])
    wid=out["work_id"];root=Path(out["root"]);digest=out["session_sha256"]
    assert out["execution_authorized"] is False and not sends and not api.writes
    assert command("status","--work",wid)["observed_phase"]=="approval_required"
    assert command("host-status")[0]["armed"] is False
    if quality_mode:
        api.first.allow_effects=True;api.second.allow_effects=True
    else:api.allow_effects=True
    monkeypatch.setattr("builtins.input",lambda:"NO")
    assert "START_DECLINED" in command("arm","--work",wid,"--session-sha256",digest,expected=1)
    assert not (registry/"host-v1").exists()
    monkeypatch.setattr("builtins.input",lambda:"START "+digest)
    assert command("arm","--work",wid,"--session-sha256",digest)["armed"] is True
    assert not sends and not api.writes
    if mode=="revoke":
        monkeypatch.setattr("builtins.input",lambda:"REVOKE "+digest)
        assert command("revoke","--work",wid,"--session-sha256",digest)["revoked"] is True
        assert command("tick","--work",wid)["reason"]=="authority_inactive"
        assert not sends and not api.writes
        return
    if mode=="missing":
        for _ in range(10):
            result=command("sweep","--steps","4")[0]
            if result["reason"]=="host_blocked":break
        assert len(sends)==1 and not api.writes
        pending=command("tick","--work",wid)
        assert pending["reason"]=="slice_recovery_required"
        intent=pending["intent_sha256"]
        recovery=["--work",wid,"--intent-sha256",intent,"--previous-owner-stopped"]
        assert "NATIVE_RECEIPT_MISSING_NO_REPLAY" in command("reconcile",*recovery,expected=1)
        assert not reads and len(sends)==1
        observed=command("observe",*recovery)
        assert observed["model_sends"]==0 and observed["requires_local_reconcile"]
        assert len(reads)==1 and len(sends)==1
        assert command("reconcile",*recovery)["reason"]=="reconciled"
        assert len(sends)==1 and not api.writes
    for _ in range(30):
        result=command("tick","--work",wid)
        if result["reason"]!="bound_exhausted":break
    view=command("timeline","--work",wid)
    assert view["revoked"] and not view["pending_intents"] and not view["pending_post_intents"]
    assert not view["role_handoffs_unresolved"] and not view["capability_handoffs_unresolved"]
    host_view=command("host-status")[0]
    assert host_view["frontier_matches"] and host_view["pending_slice_sha256"] is None
    if mode=="quality_blocked":
        assert view["state"]=="active" and not view["completion_id"] and not view["attention_id"]
        assert view["observed_phase"]=="operational_blocked"
        assert view["operational_blocker"]=="QUALITY_REVISION_ROUND_LIMIT"
        assert len(sends)==4 and len(api.writes)==5
        assert command("tick","--work",wid)["reason"]=="operational_blocked"
    else:
        assert view["state"]=="completed" and view["completion_id"]
        if mode=="quality":
            assert [x["pr"] for x in view["publications"]]==[7,8]
            assert [x["conclusion"] for x in view["ci_runs"]]==["success","success"]
            assert [x["run_id"] for x in view["ci_runs"]]==[33,34]
            assert len(sends)==8 and len(api.writes)==10
            assert api.first.refs["main"]==api.second.refs["main"]==api.git.commit
        else:assert len(sends)==4 and len(api.writes)==5
        assert command("tick","--work",wid)["reason"]=="completed"
    assert len(sends)==len(set(sends))==len(list(root.glob("cwa-unified-*")))


def test_child_latest_uses_canonical_projection(tmp_path):
    auth=tmp_path/"auth.json";auth.write_text("{}")
    g=grant();p=payload(g,"test prompt")
    result=child.execute(NS(action="latest",auth_file=str(auth),chat=g.conversation_id),
                         bind=lambda *a,**k:pytest.fail("read-only latest requested grant"),
                         client_for=lambda _:NS(_get_conversation_payload=lambda cid:p),
                         canonical=lambda *a,**k:"answer")
    assert result==dict(anchor=dict(conversation_id=g.conversation_id,parent_message_id="assistant",
                                    response_sha256=u.sha("answer")),text="answer")


def test_child_without_reservation_fails_before_client(tmp_path):
    with pytest.raises(Exception):
        child.execute(NS(action="send",root=tmp_path,request="absent"),
                      bind=RuntimeFactory().request_binding,
                      client_for=lambda *a,**k:pytest.fail("unreserved request opened client"))
    assert not list(tmp_path.iterdir())


def test_product_launcher_uses_installed_module(monkeypatch):
    seen=[]
    def launch(args,timeout,**kw):
        seen.append((args,timeout,kw))
        return b"result"
    monkeypatch.setattr(u,"launch_child",launch)
    assert service.launch(["latest"],75,capture=True)==b"result"
    assert seen[0][2]["module"]=="codexia_manual_agent.standalone_host.cwa_child"
    assert seen[0][2]["cwd"]==Path(service.__file__).resolve().parent
    assert "pythonpath" not in seen[0][2]


def test_cli_catalog_without_historical_tools():
    code = """
import sys
class NoHistoricalTools:
    def find_spec(self, fullname, *args):
        if fullname == 'tools' or fullname.startswith('tools.'):
            raise ImportError(fullname)
sys.meta_path.insert(0, NoHistoricalTools())
from codexia_manual_agent.cli import main
assert main(['runtime','catalog'])==0
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
"""
    result=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert len(json.loads(result.stdout)["admission"])==3

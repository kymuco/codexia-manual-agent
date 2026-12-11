"""Installed admission and registry composition, no live sends or writes."""
import copy
import subprocess
import sys
from pathlib import Path

import pytest

from codexia_manual_agent.standalone_host import (
    product_admission as a, product_registry as r, cwa_transport as u,
    program_authority as j,
)
from tools import dw92c_admission_v1 as legacy, dw92c_registry_v1 as legacy_registry
from tools import dw92a_native_smoke_cli_v1 as native
from test_dw92c_admission import env
from test_dw92c_registry import bytes_of, make
from test_dw92b_execution import Transport
from test_product_research_deployment import full_deployment


@pytest.mark.parametrize("pack",["reviewed-draft","adaptive-development","reviewed-research"])
def test_product_admission_and_registry_roundtrip(env,monkeypatch,pack):
    reg,pilots,request,api,responses=env
    request["transport"].pop("supervisor_file")
    request["pack"]=pack
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    monkeypatch.setattr(r.observation.time,"time",lambda:101)
    if pack=="adaptive-development":
        request["repair_steps"]=[["test (3.11)","Tests"]]
    elif pack=="reviewed-research":
        request={k:request[k] for k in ("pack","purpose","max_rounds","chats","transport")}
        request.update(schema=a.research.REQUEST,predecessor_sha256="d"*64)
        full=full_deployment()
        monkeypatch.setattr(a.research.pinned,"verified",lambda actual:copy.deepcopy(full))
        for lane,cid in request["chats"].items():
            anchor,_=responses[cid]
            text=a.research.MARKERS[lane]
            responses[cid]=(dict(anchor,response_sha256=j.sha(text)),text)
    assert a.normalize(request)==legacy.normalize(request)
    assert a.pin is legacy.pin and a.create_session is legacy.create_session
    plan=a.make_plan(reg,request,api=api,latest=responses.__getitem__,now=100)
    assert plan["scope"]["mode"]==u.MODE
    assert not list(pilots.iterdir()) and not r.ids(reg)
    assert not api.writes
    with pytest.raises(j.Blocked,match="ADMISSION_EXACT_PLAN_REQUIRED"):
        a.submit(reg,plan,"0"*64,api=api,latest=responses.__getitem__,now=101)
    assert not list(pilots.iterdir())
    out=a.submit(reg,plan,plan["plan_sha256"],api=api,latest=responses.__getitem__,now=101)
    root=Path(out["root"]);wid=out["work_id"]
    assert out["execution_authorized"] is False
    assert out["model_sends"]==out["github_writes"]==0
    before=bytes_of(root)
    s,store,ledger,kind,module=r.load_session(root)
    assert kind==pack and s["profile"]==plan["profile"]
    assert module.SCHEMA==s["schema"] and not ledger.exists()
    assert s["session_sha256"]==out["session_sha256"]
    assert r.entry(reg,wid)==legacy_registry.entry(reg,wid)
    assert r.status(reg,wid,timeline=True)==legacy_registry.status(reg,wid,timeline=True)
    view=r.status(reg,wid)
    assert view["observed_phase"]=="approval_required" and not view["grant_admitted"]
    assert r.register(reg,root,out["session_sha256"])==r.entry(reg,wid)
    assert bytes_of(root)==before
    assert "DO_NOT_EXPORT_AUTH_BYTES" not in j.canonical(s)
    with pytest.raises(j.Blocked,match="ADMISSION_CHAT_IN_USE"):
        a.make_plan(reg,request,api=api,latest=responses.__getitem__,now=101)
    assert not api.writes and not ledger.exists()


def test_product_admission_rejects_legacy_before_external_reads(env):
    reg,pilots,request,api,responses=env
    assert legacy.normalize(request)["transport"].get("supervisor_file")
    assert "supervisor-live" in legacy.catalog()["admission"][0]["cognition_modes"]
    assert all(x["cognition_modes"]==[u.MODE] for x in a.catalog()["admission"])
    with pytest.raises(j.Blocked,match="ADMISSION_NATIVE_ONLY"):
        a.make_plan(reg,request,api=api,latest=lambda _:pytest.fail("unexpected latest"))
    assert not api.calls and not list(pilots.iterdir())


def test_product_registry_fails_closed_on_historical_native_smoke(tmp_path):
    pilots,reg=make(tmp_path)
    root=pilots/"native"
    t=Transport()
    scope=dict(mode="fixture-transport",anchors=t.anchors,transport={},reasoning_effort="medium")
    s=native.create(root,"research",scope)
    before=bytes_of(root)
    with pytest.raises(j.Blocked,match="REGISTRY_UNSUPPORTED_SESSION"):
        r.register(reg,root,s["session_sha256"])
    assert not r.ids(reg)
    legacy_registry.register(reg,root,s["session_sha256"])
    assert legacy_registry.status(reg,s["work_id"])["kind"]=="native-smoke"
    with pytest.raises(j.Blocked,match="REGISTRY_UNSUPPORTED_SESSION"):
        r.status(reg,s["work_id"])
    assert bytes_of(root)==before


def test_product_composition_import_without_tools():
    code = """
import sys
class NoHistoricalTools:
    def find_spec(self, fullname, *args):
        if fullname == 'tools' or fullname.startswith('tools.'):
            raise ImportError(fullname)
sys.meta_path.insert(0, NoHistoricalTools())
from codexia_manual_agent.standalone_host import product_registry, product_admission
assert len(product_admission.catalog()['admission'])==3
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
"""
    result=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr

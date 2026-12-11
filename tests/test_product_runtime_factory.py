"""Installed runtime composition without actual model or network effects."""
import json
import subprocess
import sys
from types import SimpleNamespace as NS
import time

import pytest

from codexia_manual_agent.standalone_host import runtime_factory as f
from codexia_manual_agent.standalone_host import cwa_transport as u, program_authority as j
from codexia_manual_agent.standalone_host import (
    development_session as dev, adaptive_development_session as adaptive,
    research_session as research, research_transport,
)
from test_product_sessions import profile_for
from test_dw92b_execution import Api, Transport


def session(tmp_path,module,*,mode=u.MODE):
    profile,kwargs=profile_for(module)
    auth=tmp_path/"auth.json"
    auth.write_text("fixture-not-a-credential")
    model=Transport()
    scope=dict(mode=mode,anchors=model.anchors,transport=u.settings(auth),reasoning_effort="high")
    if mode=="supervisor-live":
        scope["transport"]=dict(auth_file=str(auth),supervisor_file="legacy.py",supervisor_sha256="a"*64)
    root=tmp_path/"work"
    s=module.create(root,profile,scope,**kwargs)
    return root,s,model


@pytest.mark.parametrize("module",[dev,adaptive,research])
def test_factory_exact_admission_and_offline_reopen(tmp_path,monkeypatch,module):
    root,s,model=session(tmp_path,module)
    calls=[]
    api=Api()
    # Live construction is injected only at the transport boundary.
    def cognition(store,scope):
        calls.append("cognition")
        return model,model.latest
    factory=f.RuntimeFactory(transport_factory=cognition)
    if module is research:
        monkeypatch.setattr(research.pinned,"token_from_gh",lambda:"fixture-not-a-credential")
        monkeypatch.setattr(research_transport.PinnedDw89Transport,"preflight",lambda self:self.scope)
    else:
        cls=module.e.GhApi
        original=cls.__init__
        def run(args,**kw):
            method=args[6]
            body=json.loads(kw["input"]) if method=="POST" else None
            return NS(returncode=0,stdout=json.dumps(api(method,args[2],body)))
        monkeypatch.setattr(cls,"__init__",lambda self,repo,**kw:original(self,repo,run=kw.get("run",run)))
    with pytest.raises(j.Blocked,match="HOST_EXACT_FRESH_APPROVAL"):
        factory(root,admit=True,approved="0"*64)
    with pytest.raises(j.Blocked,match="HOST_EXISTING_GRANT_REQUIRED"):
        factory(root,recovery_only=True)
    with pytest.raises(j.Blocked,match="HOST_RECOVERY_CANNOT_ADMIT"):
        factory(root,admit=True,approved=s["session_sha256"],recovery_only=True)
    assert not calls and not api.calls and not model.calls
    host=factory(root,admit=True,approved=s["session_sha256"])
    assert type(host) is module.host.Host
    assert host.journal.config==s["config"]
    assert host.journal.events()[0]["kind"]=="approved"
    assert host.live() and not model.calls and not api.writes
    assert calls==["cognition"]
    previous=host.journal.events()
    monkeypatch.setattr(factory,"transport_factory",lambda *a:pytest.fail("offline cognition constructed"))
    if module is research:
        monkeypatch.setattr(research.pinned,"token_from_gh",lambda:pytest.fail("offline credential read"))
    offline=factory(root,recovery_only=True)
    assert type(offline) is module.host.Host
    assert offline.journal.events()==previous
    assert offline.store.snapshot(offline.wid)==host.store.snapshot(host.wid)
    with pytest.raises(j.Blocked,match="HOST_RECOVERY_EXTERNAL_EFFECT_DENIED"):
        offline.transport.send_once(None,None)
    with pytest.raises(j.Blocked,match="HOST_RECOVERY_EXTERNAL_EFFECT_DENIED"):
        offline.latest("worker")
    with pytest.raises(j.Blocked,match="HOST_RECOVERY_EXTERNAL_EFFECT_DENIED"):
        if module is research:
            offline.external.api.api.get("")
        else:
            offline.external.api("GET",offline.external.prefix,None)
    offline.revoke()
    assert not factory(root,recovery_only=True).live()
    assert not api.writes and not model.calls


def test_product_factory_uses_installed_cwa_transport(tmp_path,monkeypatch):
    root,s,model=session(tmp_path,dev)
    calls=[]
    def launch(args,timeout,*,capture=False):
        calls.append(args)
        assert args[0]=="latest" and capture
        cid=args[-1]
        anchor=model.latest(cid)
        # Use a canonical fixture for the returned latest text and hash.
        return j.canonical(dict(anchor=dict(anchor,response_sha256=u.sha("ready")),text="ready")).encode()
    factory=f.RuntimeFactory(launch=launch)
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    actual,store,provider=dev.load(root)
    transport,latest=factory.transport_for(store,actual["scope"])
    assert type(transport) is u.Transport
    cid=actual["scope"]["anchors"]["worker"]["conversation_id"]
    assert latest(cid)["response_sha256"]==u.sha("ready")
    assert len(calls)==1
    assert transport.bind==factory.request_binding


def test_unadapted_legacy_supervisor_is_not_a_product_route(tmp_path):
    root,s,_=session(tmp_path,dev,mode="supervisor-live")
    factory=f.RuntimeFactory()
    with pytest.raises(j.Blocked,match="HOST_NATIVE_TRANSPORT_REQUIRED"):
        factory(root,admit=True,approved=s["session_sha256"])
    actual,store,_=dev.load(root)
    assert not dev.host.Host.ledger_path(store,s["work_id"]).exists()


def test_factory_import_without_tools():
    code = """
import sys
class NoHistoricalTools:
    def find_spec(self, fullname, *args):
        if fullname == 'tools' or fullname.startswith('tools.'):
            raise ImportError(fullname)
sys.meta_path.insert(0, NoHistoricalTools())
from codexia_manual_agent.standalone_host.runtime_factory import RuntimeFactory
assert RuntimeFactory().transport_factory is None
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
"""
    result=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr

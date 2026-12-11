"""Installed CWA transport: exact reservations and receipts, no live effects."""
import subprocess
import sys
from types import SimpleNamespace as NS

import pytest

from codexia_manual_agent.standalone_host import cwa_transport as u
from codexia_manual_agent.standalone_host import cwa_preflight as preflight
from codexia_manual_agent.standalone_host import native_scope
from codexia_manual_agent.standalone_host import program_authority as j
from tools import dw92d_native_transport_v1 as legacy
from tools import dw92d_cwa_preflight_v1 as legacy_preflight
from tools import dw92b_native_host_v1 as legacy_scope
from test_dw92d_native_transport import Client, grant, fake_confirm


def test_cwa_transport_compatibility_identity():
    for name in ("settings","validate_settings","check_settings","seal","read_sealed",
                 "directory","record_path","identity_fields","check_prepared",
                 "canonical_observation","perform","saved_dispatch","saved_turn",
                 "observe","latest_from_payload","client_for"):
        assert getattr(legacy,name) is getattr(u,name)
    assert legacy_preflight.inspect_distribution is preflight.inspect_distribution
    assert legacy_scope.validate_scope is native_scope.validate_scope
    assert issubclass(legacy.Transport,u.Transport)


def test_installed_transport_exact_send_and_offline_recovery(tmp_path,monkeypatch):
    path=tmp_path/"work.sqlite3"
    path.touch()
    store=NS(path=path)
    auth=tmp_path/"auth.json"
    auth.write_text("{}")
    settings=u.settings(auth)
    g=grant()
    pending=NS(request=object())
    intent=u.seal(dict(schema=u.SCHEMA,grant_sha256=g.digest,request_id=g.request_id))
    session=dict(scope=dict(transport=settings))
    active=[]
    calls=[]
    checks=[]
    def bind(root,request_id,*,active):
        assert root==tmp_path and request_id==g.request_id
        states.append(active)
        return session,store,pending,g,None,intent
    states=active
    monkeypatch.setattr(u,"render_prompt",lambda req:"test prompt")
    def launch(args,timeout):
        calls.append(args)
        assert args==["send","--root",str(tmp_path),"--request",g.request_id]
        assert timeout==u.SEND_SECONDS
        record=u.record_path(store,g.request_id)
        assert u.read_sealed(record/"intent.json")==intent
        client=Client(g,"test prompt",record)
        u.perform(client,g,"test prompt",record,intent,guard=lambda:None,confirm=fake_confirm)
        assert client.calls==client.posts==client.reads==1
    transport=u.Transport(store,settings,bind=bind,check=checks.append,launch=launch)
    result=transport.send_once(g,"test prompt")
    assert checks==[settings] and states==[True] and len(calls)==1
    assert u.recover_saved(store,pending,g,bind=bind)==result
    assert states==[True,False]
    with pytest.raises(FileExistsError):
        transport.send_once(g,"test prompt")
    assert len(calls)==1
    with pytest.raises(j.Blocked,match="UNIFIED_RECOVERY_BINDING"):
        u.recover_saved(store,object(),g,bind=bind)
    assert len(calls)==1


def test_installed_native_scope_and_latest_binding(tmp_path):
    auth=tmp_path/"auth.json"
    auth.write_text("{}")
    settings=u.settings(auth)
    anchor=lambda cid:dict(conversation_id=cid,parent_message_id="parent",response_sha256=u.sha("ready"))
    scope=dict(mode=u.MODE,anchors=dict(worker=anchor("worker"),controller=anchor("controller")),
               transport=settings,reasoning_effort="high")
    native_scope.validate_scope(scope)
    with pytest.raises(j.Blocked,match="NATIVE_CHAT_COLLISION"):
        native_scope.validate_scope(dict(scope,anchors=dict(worker=anchor("worker"),controller=anchor("worker"))))
    with pytest.raises(j.Blocked,match="UNIFIED_TRANSPORT_SCOPE"):
        native_scope.validate_scope(dict(scope,transport=dict(settings,cwa_commit="wrong")))
    def launch(args,timeout,*,capture):
        assert args==["latest","--auth-file",str(auth),"--chat","worker"]
        assert capture is True and timeout==u.READ_SECONDS
        return j.canonical(dict(anchor=anchor("worker"),text="ready")).encode()
    assert u.latest(settings,"worker",launch=launch)==(anchor("worker"),"ready")
    with pytest.raises(j.Blocked,match="UNIFIED_LATEST_BINDING"):
        u.latest(settings,"controller",launch=lambda *a,**k:j.canonical(dict(anchor=anchor("worker"),text="ready")).encode())


def test_cwa_child_launcher_works_outside_checkout(tmp_path):
    raw=u.launch_child(["--help"],30,module="json.tool",cwd=tmp_path,capture=True)
    assert b"usage:" in raw.lower()


def test_cwa_transport_import_without_historical_tools():
    code = """
import sys
class NoHistoricalTools:
    def find_spec(self, fullname, *args):
        if fullname == 'tools' or fullname.startswith('tools.'):
            raise ImportError(fullname)
sys.meta_path.insert(0, NoHistoricalTools())
from codexia_manual_agent.standalone_host import cwa_transport, cwa_preflight, native_scope
assert cwa_preflight.VERSION == '0.4.2'
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
"""
    result=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr

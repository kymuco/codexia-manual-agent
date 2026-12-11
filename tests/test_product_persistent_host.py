"""Installed persistent host uses the same durable fences as the CLI."""
import pytest

from codexia_manual_agent.standalone_host.persistent_host import PersistentHost
from codexia_manual_agent.standalone_host import persistent_host as installed
from codexia_manual_agent.standalone_host import program_authority as j
from tools import dw92c_host_v1 as legacy, dw92c_registry_v1 as registry
from test_dw92c_host import env


def test_installed_service_uses_existing_records(env):
    reg,new=env
    root,s,transport,api=new()
    wid=s["work_id"]
    host=PersistentHost(registry,legacy.runtime)
    assert host.inspect(reg)==legacy.inspect(reg)
    assert host.sweep(reg)==[]
    assert not transport.calls and not api.writes
    with pytest.raises(j.Blocked,match="HOST_EXACT_FRESH_APPROVAL"):
        host.arm(reg,wid,"0"*64)
    host.arm(reg,wid,s["session_sha256"])
    assert host.load_arm(reg,wid)==legacy.load_arm(reg,wid)
    assert host.inspect(reg)==legacy.inspect(reg)
    assert not transport.calls and not api.writes
    assert host.tick(reg,wid,steps=1)["reason"]=="bound_exhausted"
    assert host.inspect(reg)==legacy.inspect(reg)


def test_legacy_host_record_primitives_are_installed():
    for name in ("sealed","read","directory","binding","history"):
        assert getattr(legacy,name) is getattr(installed,name)


def test_installed_service_keeps_interrupted_slice_fence(env):
    reg,new=env
    root,s,transport,api=new()
    wid=s["work_id"]
    PersistentHost(registry,legacy.runtime).arm(reg,wid,s["session_sha256"])
    calls=[]
    def unavailable(*args,**kwargs):
        calls.append(kwargs)
        raise RuntimeError("interrupted")
    service=PersistentHost(registry,unavailable)
    with pytest.raises(RuntimeError,match="interrupted"):
        service.tick(reg,wid)
    pending=service.tick(reg,wid)
    assert pending["reason"]=="slice_recovery_required"
    assert len(calls)==1
    assert not transport.calls and not api.writes
    result=PersistentHost(registry,legacy.runtime).reconcile(
        reg,wid,pending["intent_sha256"],previous_owner_stopped=True)
    assert result["reason"]=="reconciled"
    assert not transport.calls and not api.writes

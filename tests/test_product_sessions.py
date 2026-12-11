"""Installed session creation and exact reconstruction without effect authority."""
import copy
from dataclasses import replace
import subprocess
import sys

import pytest

from codexia_manual_agent.standalone_host import (
    development_session as dev, adaptive_development_session as adaptive,
    research_session as research, cwa_transport, program_authority as j,
    local_storage as storage,
)
from codexia_manual_agent.work_core import WorkState
from tools import dw92b_execution_cli_v1 as legacy_dev
from tools import dw92d_adaptive_session_v1 as legacy_adaptive
from tools import dw92d_research_session_v1 as legacy_research
from test_dw92b_execution import Api, xp
from test_product_research_deployment import full_deployment


def profile_for(module):
    if module is research:
        full=full_deployment()
        profile=module.p.Profile.create("Assess bounded synthetic trace.","d"*64,module.ports.deployment_identity(full))
        return profile,dict(deployment=full)
    api=Api()
    basis=api.basis
    kwargs={}
    if module is adaptive:
        # The general patch fixture permits two edits. Session admission allows
        # one editable source file; tests remain pinned read-only context.
        api.read.profile=replace(api.git,edit_paths=("src/math.py",))
        basis=dev.a.snapshot(api.read.profile,api.read)
        kwargs={"repair_steps":(("test (3.11)","Tests"),)}
    return module.p.Profile.create("Correct square and verify CI.",basis,xp(),**kwargs),{}


@pytest.mark.parametrize("module,legacy",[
    (dev,legacy_dev),(adaptive,legacy_adaptive),(research,legacy_research),
])
def test_installed_session_creation_and_reconstruction(tmp_path,module,legacy):
    assert legacy.create is module.create
    assert legacy.load is module.load
    assert legacy.validate is module.validate
    profile,kwargs=profile_for(module)
    if module is adaptive:
        assert profile.git.edit_paths==("src/math.py",)
        assert "tests/test_math.py" in dict(profile.git.files)
        assert profile.repair_steps
    auth=tmp_path/"auth.json"
    auth.write_text("fixture-not-a-credential")
    scope=dict(mode=cwa_transport.MODE,
               anchors={lane:dict(conversation_id=lane,parent_message_id=lane+"-ready",response_sha256="a"*64)
                        for lane in ("worker","controller")},
               transport=cwa_transport.settings(auth),reasoning_effort="high")
    root=tmp_path/"session"
    s=module.create(root,profile,scope,now=100,**kwargs)
    before=(root/"session.json").read_bytes()
    assert s["schema"]==module.SCHEMA
    assert s["config"]["created"]==100 and s["config"]["expires"]==7300
    assert s["session_sha256"]==j.digest({k:v for k,v in s.items() if k!="session_sha256"})
    for loader in (module.load,legacy.load):
        actual,store,provider=loader(root)
        assert actual==s and provider.profile==profile
        assert store.snapshot(s["work_id"]).state is WorkState.ACTIVE
        assert not module.host.Host.ledger_path(store,s["work_id"]).exists()
        assert module.validate(actual,store).profile==profile
    assert (root/"session.json").read_bytes()==before
    assert not list(root.glob("cwa-unified-*"))
    assert b"fixture-not-a-credential" not in before
    with pytest.raises(j.Blocked):
        module.create(root,profile,scope,now=100,**kwargs)
    assert (root/"session.json").read_bytes()==before
    bad=copy.deepcopy(s)
    bad["config"]["basis_sha256"]="0"*64
    bad["session_sha256"]=j.digest({k:v for k,v in bad.items() if k!="session_sha256"})
    with pytest.raises(j.Blocked,match="SESSION_(SCOPE|CONFIG)_CHANGED"):
        module.validate(bad,store)
    bad=copy.deepcopy(s)
    bad["session_sha256"]="0"*64
    with pytest.raises(j.Blocked,match="SESSION_CHANGED"):
        module.validate(bad,store)
    assert not module.host.Host.ledger_path(store,s["work_id"]).exists()


@pytest.mark.parametrize("invalid",["multiple-edits","no-repair-steps"])
def test_adaptive_session_rejects_invalid_scope_before_creation(tmp_path,invalid):
    api=Api()
    basis=api.basis
    repairs=(("test (3.11)","Tests"),)
    if invalid=="no-repair-steps":
        api.read.profile=replace(api.git,edit_paths=("src/math.py",))
        basis=dev.a.snapshot(api.read.profile,api.read)
        repairs=()
    profile=adaptive.p.Profile.create("Correct square and verify CI.",basis,xp(),repair_steps=repairs)
    if invalid=="multiple-edits":
        assert len(profile.git.edit_paths)==2 and profile.repair_steps
    else:
        assert len(profile.git.edit_paths)==1 and not profile.repair_steps
    auth=tmp_path/"auth.json"
    auth.write_text("fixture-not-a-credential")
    scope=dict(mode=cwa_transport.MODE,
               anchors={lane:dict(conversation_id=lane,parent_message_id=lane+"-ready",response_sha256="a"*64)
                        for lane in ("worker","controller")},
               transport=cwa_transport.settings(auth),reasoning_effort="high")
    root=tmp_path/"session"
    with pytest.raises(j.Blocked,match="ADAPTIVE_CREATE_SCOPE"):
        adaptive.create(root,profile,scope,now=100)
    assert not root.exists()
    assert not api.writes


def test_installed_sessions_import_without_tools():
    code = """
import sys
class NoHistoricalTools:
    def find_spec(self, fullname, *args):
        if fullname == 'tools' or fullname.startswith('tools.'):
            raise ImportError(fullname)
sys.meta_path.insert(0, NoHistoricalTools())
from codexia_manual_agent.standalone_host import development_session, adaptive_development_session, research_session
assert len({m.SCHEMA for m in (development_session,adaptive_development_session,research_session)})==3
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
"""
    result=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr

"""Installed effect adapters preserve exact type and transport boundaries."""
import subprocess
import sys
from uuid import uuid4

import pytest
from codexia_manual_agent.standalone_host import development_ports as dev
from codexia_manual_agent.standalone_host import adaptive_development_ports as adaptive
from codexia_manual_agent.standalone_host import program_authority as j
from tools import dw92b_execution_ports_v1 as legacy
from tools import dw92b_adaptive_ports_v1 as legacy_adaptive
from test_dw92b_execution import Api, xp
from test_dw92b_preparation import patch


def test_installed_development_port_identities():
    for old,new in ((legacy,dev),(legacy_adaptive,adaptive)):
        for name in ("Profile","GhApi","Port","branch_for","validate_post",
                     "verify_publication","verify_ci","passed","verify_write_checkpoints"):
            assert getattr(old,name) is getattr(new,name)
    assert adaptive.Profile is dev.Profile
    assert issubclass(adaptive.Port,dev.Port)
    assert not issubclass(adaptive.GhApi,dev.GhApi)
    assert adaptive.verify_ci is dev.verify_ci


def test_installed_development_publication_and_ci():
    api=Api()
    wid=str(uuid4())
    candidate=dev.p.compile_patch(api.git,api.basis,patch())
    port=dev.Port(api.git,xp(),api,sleep=lambda _:None)
    events=[]
    def checkpoint(key,value):
        events.append(dict(kind="checkpoint",data=dict(key="need/"+key,value=value,value_sha256=j.digest(value))))
    receipt=port.publish(wid,api.basis,patch(),candidate,guard=lambda:None,checkpoint=checkpoint)
    assert receipt["draft"] is True and receipt["merged"] is False
    assert dev.verify_write_checkpoints(api.git,wid,candidate,receipt,events,"need")
    ci=port.observe(wid,receipt,guard=lambda:None)
    assert dev.passed(xp(),receipt,ci)
    assert len(api.writes)==5


def test_installed_effect_adapter_namespace_fences():
    def denied(*args,**kwargs):
        pytest.fail("out-of-scope operation reached subprocess")
    wid=str(uuid4())
    for module,other in ((dev,adaptive.branch_for(adaptive.slot_for(wid,0))),
                         (adaptive,dev.branch_for(wid))):
        api=module.GhApi("example/project",run=denied)
        with pytest.raises(j.Blocked,match="API_METHOD_SCOPE"):
            api("GET","repos/example/project/git/matching-refs/heads/"+other)
        with pytest.raises(j.Blocked,match="POST_REF_SCOPE"):
            api("POST","repos/example/project/git/refs",dict(ref="refs/heads/"+other,sha="a"*40))
        with pytest.raises(j.Blocked,match="API_METHOD_SCOPE"):
            api("POST","repos/example/project/merges",{})


def test_development_ports_import_without_tools():
    code = """
import sys
class NoHistoricalTools:
    def find_spec(self, fullname, *args):
        if fullname == 'tools' or fullname.startswith('tools.'):
            raise ImportError(fullname)
sys.meta_path.insert(0, NoHistoricalTools())
from codexia_manual_agent.standalone_host import development_ports, adaptive_development_ports
assert adaptive_development_ports.Profile is development_ports.Profile
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
"""
    result=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr

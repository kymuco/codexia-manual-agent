"""Installed research effects preserve the frozen evidence and dispatch boundary."""
import hashlib
import io
import subprocess
import sys
import time
from uuid import uuid4
import zipfile

import pytest

from codexia_manual_agent.standalone_host import research_ports as ports
from codexia_manual_agent.standalone_host import research_evidence as evidence
from codexia_manual_agent.standalone_host import research_preparation as prep
from codexia_manual_agent.standalone_host import research_remote_contract as remote
from codexia_manual_agent.standalone_host import program_authority as j
from tools import dw92b_research_ports_v1 as legacy
from test_dw92b_research import Api, SCOPE, archive_for
from test_dw92b_preparation import protocol


def params():
    return dict(work_id=str(uuid4()),profile_sha256="f"*64,
                plan=prep.compile_protocol("d"*64,0,protocol()),trace_sha256="a"*64)


def test_installed_research_effect_identities_and_archive():
    for name in ("Port","verify_run","verify_jobs","verify_artifact","verify_archive"):
        assert getattr(legacy,name) is getattr(ports,name)
    assert (remote.WORKFLOW,remote.STEPS)==(legacy.deployment.WORKFLOW,legacy.deployment.STEPS)
    assert (remote.REPO,remote.REPO_ID,remote.ACTOR)==(legacy.workflow.REPO,legacy.workflow.REPO_ID,legacy.workflow.ACTOR)
    request=params()
    ident=ports.expected_identity(request,SCOPE,1)
    raw=archive_for(request["plan"],ident)
    files=evidence.read_zip(raw)
    assert files==legacy.previous.read_zip(raw)
    trace=evidence.parse_exact(files["trace.json"])
    online=evidence.parse_exact(files["online.json"])
    assert evidence.manifest(request["plan"],trace,online,ident)==files
    meta=dict(id=5,sha256=hashlib.sha256(raw).hexdigest(),size=len(raw))
    value=ports.verify_archive(request,SCOPE,1,meta,raw)
    assert value["assessment"]=="hypothesis_fail"
    assert value["scientific_validity_verified"] is False
    with pytest.raises(j.Blocked,match="RESEARCH_EVIDENCE_RECOMPUTATION"):
        ports.verify_archive(request,SCOPE,2,meta,raw)
    with pytest.raises(j.Blocked,match="RESEARCH_ARCHIVE_HASH"):
        ports.verify_archive(request,SCOPE,1,meta,raw+b"x")


def test_installed_research_port_checkpoints_and_offline_read(tmp_path):
    api=Api()
    request=params()
    now=int(time.time())
    port=ports.Port(SCOPE,api,tmp_path,created=now,expires=now+3600,sleep=lambda _:None)
    events=[]
    def checkpoint(key,value):
        events.append(dict(kind="checkpoint",data=dict(key="need/"+key,value=value,value_sha256=j.digest(value))))
    result=port.execute(request,guard=lambda:None,checkpoint=checkpoint)
    assert len(api.dispatches)==1
    assert len(events)==5
    calls=list(api.calls)
    assert port.verify_checkpoints(request,result,events,"need")==result
    assert api.calls==calls
    with pytest.raises(j.Blocked,match="RESEARCH_ARCHIVE_EXISTS"):
        port.execute(request,guard=lambda:None,checkpoint=checkpoint)
    assert api.calls==calls
    assert len(api.dispatches)==1


def test_installed_research_archive_rejects_unexpected_members():
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        z.writestr("../trace.json",b"{}")
    with pytest.raises(evidence.ContractError,match="ZIP_MEMBERS"):
        evidence.read_zip(buf.getvalue())
    with pytest.raises(evidence.ContractError,match="NONCANONICAL_EVIDENCE"):
        evidence.parse_exact(b'{"b":2, "a":1}')
    with pytest.raises(evidence.ContractError,match="INVALID_JSON"):
        evidence.parse_exact(b'{"a":1,"a":2}\n')


def test_research_effect_import_without_tools():
    code = """
import sys
class NoHistoricalTools:
    def find_spec(self, fullname, *args):
        if fullname == 'tools' or fullname.startswith('tools.'):
            raise ImportError(fullname)
sys.meta_path.insert(0, NoHistoricalTools())
from codexia_manual_agent.standalone_host import research_ports, research_evidence
assert research_evidence.parse_exact(b'{}\\n') == {}
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
"""
    result=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr

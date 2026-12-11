"""Pinned PR76 verification and transport: no real network, auth or dispatch."""
import base64
import io
import json
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError

import pytest

from codexia_manual_agent.standalone_host import research_deployment as d
from codexia_manual_agent.standalone_host import research_transport as t
from codexia_manual_agent.standalone_host import research_science as science
from codexia_manual_agent.standalone_host import research_preparation as prep
from codexia_manual_agent.standalone_host import program_authority as j
from tools import dw89_deployment_v1 as historical
from tools import dw92d_research_deployment_v1 as legacy
from tools import dw92b_research_ports_v1 as legacy_ports
from test_dw92b_preparation import protocol


def full_deployment():
    pub=d.publication()
    pins=d.pins_for(pub)
    return dict(head=d.MERGE,workflow_id=d.AUDIT_ID,workflow_sha256=d.sha(d.workflow(pins)),
                tree=pub["plan"]["tree"],pins=pins,pr=76,audit_run=d.AUDIT_RUN,
                ci_run=d.CI_RUN,audit_archive=dict(d.AUDIT_META),audit_sha256="a"*64)


def test_pinned_publication_and_audit_oracle_parity():
    fixtures=Path(__file__).parent.parent/"tools"/"fixtures"
    pub=d.publication()
    assert pub==json.loads((fixtures/"dw89-publication-pr76.json").read_bytes())
    assert d.sha((fixtures/"dw89-short.yml").read_bytes())==d.TEMPLATE_SHA
    assert d.PRIOR==historical.PRIOR
    assert d.PINS==historical.previous.PINS
    pins=d.pins_for(pub)
    wf=d.workflow(pins)
    assert wf==historical.workflow(pins)
    assert dict(sha256=d.sha(wf),blob=d.blob(wf),size=len(wf))==pub["plan"]["files"][d.WORKFLOW]
    selector=science.policy_selection
    assert d.scoring_fixture()==historical.entry.scoring_fixture()
    assert science.policy_selection is selector
    assert legacy.validate is d.validate and legacy_ports.PinnedDw89Transport is t.PinnedDw89Transport
    assert d.validate(full_deployment())==full_deployment()
    with pytest.raises(j.Blocked,match="RESEARCH_DEPLOYMENT_PIN"):
        d.validate(dict(full_deployment(),head=d.HEAD))


def test_payload_requires_exact_bytes(monkeypatch):
    # Synthetic manifest tests the complete byte-check mechanism. The actual
    # approved publication and workflow are independently checked above.
    path=".github/dw89-short/tools/example.py"
    raw=b"print(1)\n"
    def record(data):
        return dict(sha256=d.sha(data),blob=d.blob(data),size=len(data))
    pins={**d.PRIOR,path:d.sha(raw)}
    wf=d.workflow(pins)
    files={path:raw,d.WORKFLOW:wf}
    pub=dict(plan=dict(files={p:record(v) for p,v in files.items()}))
    monkeypatch.setattr(d,"publication",lambda:pub)
    assert d.verify_payload(files)==pins
    with pytest.raises(j.Blocked,match="PUBLICATION_FILE_HASH"):
        d.verify_payload(dict(files,**{path:b"print(2)\n"}))
    with pytest.raises(j.Blocked,match="PAYLOAD_PATHS"):
        d.verify_payload({path:raw})


def test_verified_refuses_moved_main_before_file_read(monkeypatch):
    api=d.api_for(offline=True)
    pub=d.publication()
    calls=[]
    def get(path):
        calls.append(path)
        if path=="":
            return dict(id=d.w.REPO_ID,full_name=d.REPO,default_branch="main",private=False,archived=False)
        if path=="/pulls/76":
            return dict(head=dict(sha=d.HEAD,ref=d.BRANCH,repo=dict(id=d.w.REPO_ID)),
                        base=dict(ref="main",repo=dict(id=d.w.REPO_ID)),commits=1,
                        changed_files=len(pub["plan"]["files"]),merged=True,state="closed",
                        merge_commit_sha=d.MERGE)
        pytest.fail("unexpected read: "+path)
    monkeypatch.setattr(api,"get",get)
    monkeypatch.setattr(api,"actor",lambda:d.w.ACTOR)
    monkeypatch.setattr(api,"head",lambda:"9"*40)
    with pytest.raises(j.Blocked,match="MERGE_NOT_EXACT"):
        d.verified(api)
    assert calls==["","","/pulls/76"]


def test_offline_api_and_typed_transport_do_not_use_network(monkeypatch):
    monkeypatch.setattr(d,"token_from_gh",lambda:pytest.fail("offline read credential"))
    api=d.api_for(offline=True)
    with pytest.raises(j.Blocked,match="HOST_RECOVERY_EXTERNAL_EFFECT_DENIED"):
        api.get("")
    full=full_deployment()
    transport=t.PinnedDw89Transport(api,full)
    assert isinstance(transport,t.ResearchTransport)
    with pytest.raises(j.Blocked,match="RESEARCH_LIVE_API"):
        t.PinnedDw89Transport(object(),full)
    monkeypatch.setattr(d,"verified",lambda api:dict(full,tree="0"*40))
    with pytest.raises(j.Blocked,match="RESEARCH_LIVE_DEPLOYMENT_CHANGED"):
        transport.preflight()
    monkeypatch.setattr(d,"verified",lambda api:full)
    assert transport.preflight()==transport.scope
    plan=prep.compile_protocol("d"*64,0,protocol())
    with pytest.raises(j.Blocked,match="HOST_RECOVERY_EXTERNAL_EFFECT_DENIED"):
        transport.dispatch_once("a"*64,plan,2000000000)


def test_artifact_redirect_never_forwards_authorization(monkeypatch):
    api=d.API("fixture-not-a-credential")
    calls=[]
    target="https://example.blob.core.windows.net/test/artifact?sig=fixture"
    def open_(url,headers):
        calls.append((url,dict(headers)))
        if len(calls)==1:
            raise HTTPError(url,302,"redirect",{"Location":target},io.BytesIO())
        assert url==target
        return io.BytesIO(b"artifact")
    monkeypatch.setattr(api,"_open",open_)
    assert api.archive(1)==b"artifact"
    assert "Authorization" in calls[0][1]
    assert calls[1][1]=={"User-Agent":"codexia-ar-diag-01"}


def test_pinned_transport_import_without_tools():
    code = """
import sys
class NoHistoricalTools:
    def find_spec(self, fullname, *args):
        if fullname == 'tools' or fullname.startswith('tools.'):
            raise ImportError(fullname)
sys.meta_path.insert(0, NoHistoricalTools())
from codexia_manual_agent.standalone_host import research_deployment, research_transport
assert research_deployment.publication()['pr']==76
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
"""
    result=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr

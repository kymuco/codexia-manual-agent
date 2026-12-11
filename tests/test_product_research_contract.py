"""Local research projection must preserve the frozen remote contract."""
import subprocess
import sys
from uuid import uuid4

import pytest
from codexia_manual_agent.standalone_host import research_preparation as prep
from codexia_manual_agent.standalone_host import research_protocol as science
from codexia_manual_agent.standalone_host import research_identity as identity
from codexia_manual_agent.standalone_host import research_pack as pack
from codexia_manual_agent.standalone_host import reviewed_pack_contract as common
from codexia_manual_agent.standalone_host import program_authority as j
from tools import dw89_short_protocol_v1 as remote, dw89_short_runner_v1 as remote_runner
from tools import dw92b_preparation_pack_v1 as historical_prep
from tools import dw92b_research_pack_v1 as legacy, dw92b_research_ports_v1 as ports
from tools import dw92b_dynamic_work_v1 as dynamic
from test_dw92b_preparation import protocol
from test_dw92b_research import SCOPE, archive_for


def test_local_protocol_and_scoring_match_remote():
    proposal=protocol()
    for cycle in (0,1):
        plan=prep.compile_protocol("a"*64,cycle,proposal)
        expected=remote.compile_proposal(proposal,predecessor="a"*64,cycle=cycle)
        assert plan==expected
        assert science.c.canonical(plan)==remote.c.canonical(expected)
    wid=str(uuid4())
    params=dict(work_id=wid,profile_sha256="b"*64,plan=plan,trace_sha256="c"*64)
    ident=identity.expected_identity(params,SCOPE,1)
    raw=archive_for(plan,ident)
    import hashlib
    meta=dict(id=5,sha256=hashlib.sha256(raw).hexdigest(),size=len(raw))
    files=ports.previous.read_zip(raw)
    trace=ports.workflow.parse_exact(files["trace.json"])
    online=ports.workflow.parse_exact(files["online.json"])
    score=science.score(plan,trace)
    assert science.c.canonical(score)==remote.c.canonical(remote.score(plan,trace))
    assert prep.verify_online(plan,trace,online)==remote_runner.verify_online(plan,trace,online)
    value=ports.verify_archive(params,SCOPE,1,meta,raw)
    assert identity.verify_summary(params,SCOPE,value)==value
    assert score["assessment"]==value["assessment"]
    online[0]["decisions"][0][1]=not online[0]["decisions"][0][1]
    with pytest.raises(j.Blocked,match="ONLINE_DECISION_MISMATCH"):
        prep.verify_online(plan,trace,online)


def test_installed_research_pack_preserves_constraints():
    p=pack.Profile.create("Evaluate preservation.","a"*64,SCOPE)
    historical=historical_prep.Profile.create("research",p.purpose,dict(predecessor_sha256=p.predecessor_sha256,cycle=0))
    assert p.manifest["protocol_constraints"]==historical.manifest["protocol_constraints"]
    assert pack.Profile.restore(p.manifest)==p
    provider=pack.Provider(p)
    assert isinstance(provider,common.ReviewedProvider)
    assert not isinstance(provider,dynamic.Provider)
    assert legacy.Provider is pack.Provider
    assert provider.get(provider.provider_ref) is provider
    for stage,role in zip(common.STAGES,provider.roles):
        assert provider.resolve(role)==pack.INSTRUCTIONS[stage]
    assert pack.replay(p,str(uuid4()),[],[])==(common.role_next("plan",0),set())


def test_research_contract_import_without_tools():
    code = """
import sys
class NoHistoricalTools:
    def find_spec(self, fullname, *args):
        if fullname == 'tools' or fullname.startswith('tools.'):
            raise ImportError(fullname)
sys.meta_path.insert(0, NoHistoricalTools())
from codexia_manual_agent.standalone_host import research_pack, research_preparation
assert research_preparation.protocol_constraints()['model_steps']==49152
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
"""
    result=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr

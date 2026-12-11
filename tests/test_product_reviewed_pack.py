"""Reviewed Development Packs use installed contracts, not a fixture Provider."""
import subprocess
import sys
from uuid import uuid4

import pytest

from codexia_manual_agent.standalone_host import development_pack as dev
from codexia_manual_agent.standalone_host import adaptive_development_pack as adaptive
from codexia_manual_agent.standalone_host import reviewed_pack_contract as common
from codexia_manual_agent.standalone_host import program_authority as j
from tools import dw92b_execution_pack_v1 as legacy
from tools import dw92b_adaptive_pack_v1 as legacy_adaptive
from tools import dw92b_dynamic_work_v1 as dynamic, dw92a_iterative_work_v1 as fixture
from test_dw92b_execution import Api, xp


def test_installed_reviewed_contract_identities():
    for old,new in ((legacy,dev),(legacy_adaptive,adaptive)):
        for name in ("Profile","Provider","Criterion","replay","material","decode",
                     "completion_basis","ACTION","PUBLISH","CI","SEAL"):
            assert getattr(old,name) is getattr(new,name)
        assert issubclass(new.Provider,common.ReviewedProvider)
        assert not issubclass(new.Provider,dynamic.Provider)
        assert not issubclass(new.Provider,fixture.Provider)
    for name in ("STAGES","FORMAT_ERRORS","role_next","attention","evidence","trace_of"):
        assert getattr(dynamic,name) is getattr(common,name)


@pytest.mark.parametrize("module,kwargs",[(dev,{}),(adaptive,{"repair_steps":(("test (3.11)","Tests"),)})])
def test_installed_provider_resolves_exact_bindings(module,kwargs):
    api=Api()
    profile=module.Profile.create("Correct square.",api.basis,xp(),**kwargs)
    provider=module.Provider(profile)
    assert module.Profile.restore(profile.manifest)==profile
    assert provider.get(provider.provider_ref) is provider
    assert provider.codexia_workflow_implementation(provider.binding.to_dict()) is provider
    for stage,role in zip(common.STAGES,provider.roles):
        assert provider.resolve(role)==module.INSTRUCTIONS[stage]
    with pytest.raises(j.Blocked,match="UNKNOWN_PROVIDER"):
        provider.get("other")
    with pytest.raises(j.Blocked,match="UNKNOWN_ROLE"):
        provider.resolve(None)
    with pytest.raises(j.Blocked,match="WORKFLOW_CHANGED"):
        provider.codexia_workflow_implementation({})
    assert module.replay(profile,str(uuid4()),[],[])==(common.role_next("plan",0),set())
    assert provider.codexia_completion_criterion(provider.binding.to_dict()).binding==provider.binding


def test_reviewed_development_pack_import_without_tools():
    code = """
import sys
class NoHistoricalTools:
    def find_spec(self, fullname, *args):
        if fullname == 'tools' or fullname.startswith('tools.'):
            raise ImportError(fullname)
sys.meta_path.insert(0, NoHistoricalTools())
from codexia_manual_agent.standalone_host import development_pack, adaptive_development_pack, reviewed_pack_contract
assert issubclass(development_pack.Provider, reviewed_pack_contract.ReviewedProvider)
assert issubclass(adaptive_development_pack.Provider, reviewed_pack_contract.ReviewedProvider)
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
"""
    result=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr

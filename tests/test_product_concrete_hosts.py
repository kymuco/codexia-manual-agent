"""Concrete product hosts use installed contracts and explicit recovery dependencies."""
import subprocess
import sys
from types import SimpleNamespace as NS

import pytest

from codexia_manual_agent.standalone_host import development_host, adaptive_development_host, research_host
from codexia_manual_agent.standalone_host import reviewed_host, program_authority as j
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.work_core import WorkState
import test_dw92b_execution as development_fixture
import test_dw92b_adaptive as adaptive_fixture
import test_dw92b_research as research_fixture
from test_dw92b_preparation import finish


@pytest.mark.parametrize("installed,fixture,mode",[
    (development_host,development_fixture,"normal"),
    (adaptive_development_host,adaptive_fixture,"repair"),
    (research_host,research_fixture,"normal"),
])
def test_installed_concrete_host_completion(tmp_path,monkeypatch,installed,fixture,mode):
    legacy=fixture.h
    assert issubclass(legacy.Host,installed.Host)
    assert legacy.config_for is installed.config_for
    for name in ("execute_capability","verify_effect","configuration","ledger_path"):
        assert getattr(legacy.Host,name) is getattr(installed.Host,name)
    monkeypatch.setattr(legacy,"Host",installed.Host)
    host,transport,api=fixture.make(tmp_path,mode)
    assert type(host) is installed.Host
    assert isinstance(host,reviewed_host.ReviewedWorkHost)
    assert host.contract is installed.p
    assert finish(host)["reason"]=="yielded"
    assert host.store.snapshot(host.wid).state is WorkState.COMPLETED
    assert project_work_completion(host.store.events(host.wid))
    assert host.journal.events()[-1]["kind"]=="stop"


def test_installed_host_requires_explicit_saved_turn_reader():
    method=reviewed_host.ReviewedWorkHost.recover_saved_turn
    pending,grant,store,result=object(),object(),object(),object()
    for mode in ("fixture-transport","supervisor-live"):
        owner=NS(scope={"mode":mode})
        assert method(owner,pending,grant) is None
    owner=NS(scope={"mode":"cwa-unified-live"},store=store)
    with pytest.raises(j.Blocked,match="REVIEWED_SAVED_TURN_READER_REQUIRED"):
        method(owner,pending,grant)
    calls=[]
    def read(*args):
        calls.append(args)
        return result
    owner.saved_turn_reader=read
    assert method(owner,pending,grant) is result
    assert calls==[(store,pending,grant)]


def test_concrete_hosts_import_without_historical_tools():
    code = """
import sys
class NoHistoricalTools:
    def find_spec(self, fullname, *args):
        if fullname == 'tools' or fullname.startswith('tools.'):
            raise ImportError(fullname)
sys.meta_path.insert(0, NoHistoricalTools())
from codexia_manual_agent.standalone_host import development_host, adaptive_development_host, research_host, reviewed_host
for m in (development_host,adaptive_development_host,research_host):
    assert issubclass(m.Host,reviewed_host.ReviewedWorkHost)
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
"""
    result=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr

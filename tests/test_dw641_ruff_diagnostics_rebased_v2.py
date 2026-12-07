"""DW6.4.1 CI diagnostics rebase: preserve prior pytest support and add Ruff F401.

All test subprocesses are fakes; no remote calls or writes.
"""
from types import SimpleNamespace
from unittest.mock import Mock
import subprocess
import pytest
from pathlib import Path
from tools import dw6_ci_repair_v1 as repair

REPO = "kymuco/adaptive-reservoir"
F401 = (
    "Python 3.12\tRun Ruff\t2026-11-22T10:08:31.2098027Z "
    "F401 [*] `dataclasses.asdict` imported but unused\n"
    "Python 3.12\tRun Ruff\t2026-11-22T10:08:31.2098495Z "
    "  --> src/adaptive_reservoir/benchmarks/tdnr_report.py:16:25\n"
    "Python 3.12\tRun Ruff\t2026-11-22T10:08:31.2102245Z "
    "Found 1 error.\n"
)

def fake(stdout, code=0):
    return Mock(return_value=SimpleNamespace(stdout=stdout, returncode=code))

def test_pr65_f401_exact_and_fixed_gh_command():
    x=fake(F401)
    assert repair._lint_diagnostics(repo=REPO,run_ids=[45010942756],executor=x) == 'F401 tdnr_report.py:16:25'
    assert x.call_args.args[0] == ['gh','run','view','45010942756','--repo',REPO,'--log-failed']
    assert x.call_args.kwargs['timeout']==45

def test_repeat_jobs_deduplicated():
    assert repair._lint_diagnostics(repo=REPO,run_ids=[1],executor=fake(F401*3)) == 'F401 tdnr_report.py:16:25'

def test_sim_preserved_and_multiple_rule_families():
    raw='SIM105 issue\n --> src/a.py:3:2\nI001 issue\n --> src/b.py:5:1\nRUF100 issue\n --> tests/test_c.py:7:1\n'
    assert repair._lint_diagnostics(repo=REPO,run_ids=[1],executor=fake(raw)) == 'SIM105 a.py:3:2; I001 b.py:5:1; RUF100 test_c.py:7:1'

def test_no_location_fails_closed():
    with pytest.raises(repair.RepairStop,match='NO_SPECIFIC_CI_DIAGNOSTICS_IN_CI_LOG'):
        repair._lint_diagnostics(repo=REPO,run_ids=[1],executor=fake('F401 appeared without source location'))

def test_location_not_from_previous_line():
    with pytest.raises(repair.RepairStop,match='NO_SPECIFIC_CI_DIAGNOSTICS_IN_CI_LOG'):
        repair._lint_diagnostics(repo=REPO,run_ids=[1],executor=fake(' --> src/a.py:1:1\nF401 warning'))

def test_pytest_failure_still_recognized():
    raw='Run tests FAILED tests/benchmarks/test_tdnr_report.py::test_case - ValueError: wrong result\n'
    assert 'test_tdnr_report.py::test_case' in repair._lint_diagnostics(repo=REPO,run_ids=[1],executor=fake(raw))

def test_pytest_priority_when_both_types_present():
    raw=F401+'Run tests FAILED tests/test_issue.py::test_x - AssertionError: expected 1\n'
    out=repair._lint_diagnostics(repo=REPO,run_ids=[1],executor=fake(raw))
    assert out.startswith('FAILED test_issue.py::test_x')

def test_ruff_unrelated_line_does_not_override_pytest():
    raw='Run tests F401 unrelated text\nRun tests FAILED tests/test_issue.py::test_x - AssertionError: fail\n'
    assert 'FAILED test_issue.py::test_x' in repair._lint_diagnostics(repo=REPO,run_ids=[1],executor=fake(raw))

def test_no_false_success_transport_error():
    with pytest.raises(repair.RepairStop,match='FAILED_CI_LOG_UNAVAILABLE'):
        repair._lint_diagnostics(repo=REPO,run_ids=[1],executor=fake(F401,code=1))

def test_no_false_success_timeout():
    x=Mock(side_effect=subprocess.TimeoutExpired(cmd='gh',timeout=45))
    with pytest.raises(repair.RepairStop,match='FAILED_CI_LOG_UNAVAILABLE'):
        repair._lint_diagnostics(repo=REPO,run_ids=[1],executor=x)

@pytest.mark.parametrize('ids',[[],[0],[True],[-2],['1']])
def test_invalid_ids(ids):
    with pytest.raises(repair.RepairStop,match='INVALID_FAILED_RUN_IDS'):
        repair._lint_diagnostics(repo=REPO,run_ids=ids,executor=fake(F401))

def test_max_two_runs_and_bounded_output():
    raw=''.join(f'F{400+n} message\n --> src/f{n}.py:{n+1}:1\n' for n in range(10))
    x=fake(raw)
    out=repair._lint_diagnostics(repo=REPO,run_ids=[1,2,3],executor=x)
    assert x.call_count==2 and len(out)<=190 and out.count('; ')==3

def test_previous_pytest_fix_remains():
    s=Path(repair.__file__).read_text(encoding='utf-8')
    assert 'pytest_items or lint or fallback' in s
    assert 'CI failures: ' in s
    assert 'NO_SPECIFIC_CI_DIAGNOSTICS_IN_CI_LOG' in s

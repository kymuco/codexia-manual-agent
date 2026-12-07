"""Safety and regression tests for DW6.3.1 CI diagnostic handoff."""
from __future__ import annotations
from types import SimpleNamespace
from pathlib import Path
import pytest
from tools import dw6_ci_repair_v1 as r

REPO = 'kymuco/adaptive-reservoir'

def fake_stdout(raw, rc=0, calls=None):
    def run(cmd, **kwargs):
        if calls is not None:
            calls.append(cmd)
        assert cmd[0:3] == ['gh', 'run', 'view']
        assert cmd[4:] == ['--repo', REPO, '--log-failed']
        assert kwargs['check'] is False
        assert kwargs['timeout'] == 45
        return SimpleNamespace(returncode=rc, stdout=raw)
    return run

def test_ruff_legacy_parsing_preserved():
    raw = '''Python 3.10 Run Ruff SIM102 Use a single `if`
Python 3.10 Run Ruff --> src/adaptive_reservoir/benchmarks/tdnr_statistics.py:217:9
Python 3.11 Run Ruff SIM300 Yoda condition
Python 3.11 Run Ruff --> tests/benchmarks/test_tdnr_statistics.py:73:12
Python 3.12 Run Ruff SIM300 Yoda condition
Python 3.12 Run Ruff --> tests/benchmarks/test_tdnr_statistics.py:74:12'''
    calls=[]
    result = r._lint_diagnostics(repo=REPO,run_ids=[44904990640],executor=fake_stdout(raw,calls=calls))
    assert 'SIM102 tdnr_statistics.py:217:9' in result
    assert 'SIM300 test_tdnr_statistics.py:73:12' in result
    assert 'SIM300 test_tdnr_statistics.py:74:12' in result
    assert len(calls)==1

def test_pytest_summary_deduplicated_across_jobs():
    raw = '''Python 3.10 Run tests 2026-11-21 FAILED tests/benchmarks/test_tdnr_statistics.py::test_noise_sweep_integration_with_small_stream - TypeError: non-string argument
Python 3.11 Run tests 2026-11-21 FAILED tests/benchmarks/test_tdnr_statistics.py::test_noise_sweep_integration_with_small_stream - TypeError: non-string argument
Python 3.12 Run tests 2026-11-21 FAILED tests/benchmarks/test_tdnr_statistics.py::test_noise_sweep_integration_with_small_stream - TypeError: non-string argument'''
    msg=r._lint_diagnostics(repo=REPO,run_ids=[44908255340],executor=fake_stdout(raw))
    assert msg.count('FAILED')==1
    assert 'test_noise_sweep_integration_with_small_stream' in msg
    assert 'TypeError' in msg
    assert len(msg)<=190

def test_pytest_multiple_failure_identifiers():
    raw='''Run tests FAILED tests/test_one.py::test_a - AssertionError: expected 3
Run tests FAILED tests/test_two.py::test_b - ValueError: foo'''
    msg=r._lint_diagnostics(repo=REPO,run_ids=[9],executor=fake_stdout(raw))
    assert 'test_one.py::test_a' in msg and 'test_two.py::test_b' in msg

def test_pytest_collection_failure():
    raw='Run tests ERROR collecting tests/benchmarks/test_tdnr_statistics.py\nRun tests E ModuleNotFoundError: No module named foo'
    msg=r._lint_diagnostics(repo=REPO,run_ids=[9],executor=fake_stdout(raw))
    assert 'ERROR collecting test_tdnr_statistics.py' in msg

def test_pytest_fallback_exception_without_summary():
    raw='''Run tests ... traceback
Run tests E   AssertionError: violated contract
Run tests E   AssertionError: violated contract'''
    msg=r._lint_diagnostics(repo=REPO,run_ids=[9],executor=fake_stdout(raw))
    assert msg=='AssertionError: violated contract'

def test_absence_of_diagnostics_fails_closed():
    with pytest.raises(r.RepairStop, match='NO_SPECIFIC_CI_DIAGNOSTICS'):
        r._lint_diagnostics(repo=REPO,run_ids=[9],executor=fake_stdout('Run tests exited with code 1'))

def test_unavailable_log_fails_closed():
    with pytest.raises(r.RepairStop, match='FAILED_CI_LOG_UNAVAILABLE'):
        r._lint_diagnostics(repo=REPO,run_ids=[9],executor=fake_stdout('',rc=1))

def test_bounds_and_fixed_command():
    raw=('Run tests FAILED tests/test_foo.py::test_long_name - AssertionError: '+('x'*1000)+'\n')*10
    calls=[]
    msg=r._lint_diagnostics(repo=REPO,run_ids=[9,10,11],executor=fake_stdout(raw,calls=calls))
    assert len(msg)<=190 and len(calls)==2
    assert all(c[4:] == ['--repo',REPO,'--log-failed'] for c in calls)

def test_task_label_is_ci_not_ruff_and_keeps_base():
    src=Path(r.__file__).read_text(encoding='utf-8')
    assert 'f"CI failures: "' in src
    assert 'f"Ruff failures: "' not in src

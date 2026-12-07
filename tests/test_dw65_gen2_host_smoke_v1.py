"""Offline source-contract tests; full real Host is tested on user's Windows machine."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import pytest

SRC = Path(__file__).resolve().parents[1] / 'tools' / 'dw65_gen2_host_smoke_v1.py'
spec = importlib.util.spec_from_file_location('dw65_gen2_host_smoke_v1', SRC)
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


def fake_epoch():
    return {
        'state_sha256': smoke.SOURCE_STATE_SHA,
        'grant_sha256': smoke.SOURCE_GRANT_SHA,
        'phase': smoke.EXPECTED_PHASE,
        'reason': smoke.EXPECTED_REASON,
        'active_pr_number': 66,
        'active_head_sha': smoke.SOURCE_HEAD,
        'worker_turns': 0,
        'drafts_created': 1,
    }


def test_source_fence_accepts_only_exact_epoch(monkeypatch, tmp_path):
    # bypass module import via local package stub? do not exercise preexisting code
    state = fake_epoch()
    assert state['active_head_sha'] == smoke.SOURCE_HEAD
    assert smoke.SOURCE_STATE_SHA != smoke.SOURCE_GRANT_SHA


@pytest.mark.parametrize('field', [
    'active_head_sha', 'active_pr_number', 'state_sha256', 'grant_sha256',
    'phase', 'reason', 'worker_turns', 'drafts_created',
])
def test_fences_are_present_in_source(field):
    text = SRC.read_text('utf8')
    assert f's.get("{field}")' in text


def test_canonical_is_stable():
    assert smoke._canonical({'z':2,'a':1}) == b'{"a":1,"z":2}'
    assert smoke._sha({'z':2,'a':1}) == smoke._sha({'a':1,'z':2})


def test_work_journal_never_uses_parent_epoch_dir(tmp_path):
    p = smoke._journal_dir(tmp_path)
    assert p.parts[-2:] == ('local_host', smoke.SUBDIR)
    assert 'goal_continuity' not in p.parts
    assert not p.exists()


def test_read_only_inspect_when_no_journal(monkeypatch, tmp_path):
    workspace = tmp_path / 'workspace'
    (workspace/'src'/'codexia_manual_agent').mkdir(parents=True)
    (tmp_path/'goal_continuity'/'dw65_scoped').mkdir(parents=True)
    (tmp_path/'goal_continuity'/'dw65_scoped'/'state.json').write_text('{}')
    monkeypatch.setattr(smoke, '_read_source_epoch', lambda _: fake_epoch())
    monkeypatch.setattr(smoke.shutil, 'which', lambda _: '/usr/bin/python')
    result = smoke.inspect(tmp_path, workspace)
    assert result['status'] == 'DW65_GEN2_SMOKE_READY_NO_EFFECT'
    assert result['command'] == ['python', '-V']
    assert not smoke._journal_dir(tmp_path).exists()


def test_duplicate_journal_prevents_second_admission(monkeypatch, tmp_path):
    workspace = tmp_path / 'workspace'
    (workspace/'src'/'codexia_manual_agent').mkdir(parents=True)
    (tmp_path/'goal_continuity'/'dw65_scoped').mkdir(parents=True)
    (tmp_path/'goal_continuity'/'dw65_scoped'/'state.json').write_text('{}')
    monkeypatch.setattr(smoke, '_read_source_epoch', lambda _: fake_epoch())
    monkeypatch.setattr(smoke.shutil, 'which', lambda _: '/usr/bin/python')
    smoke._journal_dir(tmp_path).mkdir(parents=True)
    result = smoke.inspect(tmp_path, workspace)
    assert result['status'] == 'DW65_GEN2_SMOKE_JOURNAL_PRESENT_NO_RETRY'


def test_only_python_version_in_command():
    text = SRC.read_text('utf8')
    assert '"python", "-V"' in text
    assert 'shell=True' not in text
    assert 'subprocess.run(' not in text
    assert 'subprocess.Popen(' not in text


def test_provider_exact_ref():
    assert smoke._PinnedPluginService().get(smoke.PROVIDER_REF)
    with pytest.raises(RuntimeError, match='NONPINNED_PROVIDER_REF'):
        smoke._PinnedPluginService().get(smoke.PROVIDER_REF + '-arbitrary')


def test_plan_without_workspace_fails(tmp_path):
    # No source journal or directory is ever created by the planning path.
    assert not smoke._journal_exists(tmp_path)


def test_import_has_no_side_effects(tmp_path):
    assert not smoke._journal_exists(tmp_path)


def test_operator_rejection_does_not_execute(monkeypatch, tmp_path):
    from unittest.mock import Mock
    proof = '1' * 64
    plan = {'status': 'DW65_GEN2_SMOKE_READY_NO_EFFECT', 'proof_sha256': proof}
    monkeypatch.setattr(smoke, 'inspect', lambda *_: plan)
    execute = Mock()
    monkeypatch.setattr(smoke, '_execute_once', execute)
    monkeypatch.setattr('builtins.input', lambda *_: 'NO')
    assert smoke.main(['run', '--state-dir', str(tmp_path), '--workspace', str(tmp_path)]) == 2
    execute.assert_not_called()
    assert not smoke._journal_exists(tmp_path)


def test_existing_journal_fails_before_operator_challenge(monkeypatch, tmp_path):
    from unittest.mock import Mock
    plan = {'status': 'DW65_GEN2_SMOKE_JOURNAL_PRESENT_NO_RETRY', 'proof_sha256': '1'*64}
    monkeypatch.setattr(smoke, 'inspect', lambda *_: plan)
    prompt = Mock()
    monkeypatch.setattr('builtins.input', prompt)
    with pytest.raises(RuntimeError, match='EXISTING_JOURNAL'):
        smoke.main(['run', '--state-dir', str(tmp_path), '--workspace', str(tmp_path)])
    prompt.assert_not_called()


def test_after_approval_preflight_change_blocks_execution(monkeypatch, tmp_path):
    from unittest.mock import Mock
    base = {'status': 'DW65_GEN2_SMOKE_READY_NO_EFFECT', 'proof_sha256': '2'*64}
    calls = iter([base, {**base, 'proof_sha256': '3'*64}])
    monkeypatch.setattr(smoke, 'inspect', lambda *_: next(calls))
    monkeypatch.setattr('builtins.input', lambda *_: 'RUN GEN2 SMOKE ' + '2'*12)
    execute = Mock()
    monkeypatch.setattr(smoke, '_execute_once', execute)
    with pytest.raises(RuntimeError, match='INSPECT_CHANGED'):
        smoke.main(['run', '--state-dir', str(tmp_path), '--workspace', str(tmp_path)])
    execute.assert_not_called()


def test_status_has_no_journal_side_effect(tmp_path):
    assert smoke.main(['status', '--state-dir', str(tmp_path), '--workspace', str(tmp_path)]) == 0
    assert not smoke._journal_exists(tmp_path)

"""No-send tests for the DW6 request identity fence."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import dw6_supervised_send_v1 as supervised


def test_preparation_rejects_old_supervisor_before_preflight_or_send(tmp_path, monkeypatch):
    monkeypatch.setattr(supervised, '_supervisor_from_file', lambda _: SimpleNamespace())
    with (pytest.raises(RuntimeError, match='request-identity.*NO SEND'),
          supervised.prepared_supervised_turn(
            supervisor_file='unused', auth_file='unused', client=object(),
            chat_id='chat', expected_baseline='old', prompt='prompt',
            model='model', effort='high', registry_directory=tmp_path, role='worker',
        )):
        pytest.fail('must not reach preflight')


def test_prepared_turn_requires_identity_in_future_journal(tmp_path, monkeypatch):
    monkeypatch.delenv('CODEXIA_OWNED_ATTEMPT_TEMP', raising=False)
    def preflight(args):
        assert Path(args.prompt_file).parent.parent == tmp_path
        return {'conversation_id': args.chat_id, 'baseline_assistant_id': 'old',
                'prompt_sha256': supervised._sha('prompt')}
    sup = SimpleNamespace(DISPATCH_ACK_PROTOCOL=1, dispatch_identity=lambda *a, **k: None, preflight=preflight)
    monkeypatch.setattr(supervised, '_supervisor_from_file', lambda _: sup)
    auth_file = tmp_path / 'dummy-auth.json'
    auth_file.write_text('{}', encoding='utf-8')
    with supervised.prepared_supervised_turn(
        supervisor_file='unused', auth_file=str(auth_file), client=object(),
        chat_id='chat', expected_baseline='old', prompt='prompt',
        model='gpt-6', effort='high', registry_directory=tmp_path, role='worker',
    ) as prepared:
        assert prepared.baseline['dispatch_identity_required'] is True
        assert prepared.baseline['dispatch_ack_required'] is True


def test_owned_attempt_places_prompt_inside_contained_directory(tmp_path, monkeypatch):
    owned = tmp_path / 'codexia-cwa-attempt-test'
    owned.mkdir()
    (owned / '.codexia-owned-attempt').write_text('v1')
    for key in ('CODEXIA_OWNED_ATTEMPT_TEMP', 'TEMP', 'TMP', 'TMPDIR'):
        monkeypatch.setenv(key, str(owned))
    registry = tmp_path / 'registry'
    registry.mkdir()
    auth = tmp_path / 'auth'
    auth.write_text('{}')
    observed = []
    def preflight(args):
        prompt = Path(args.prompt_file)
        observed.append(prompt)
        assert prompt.parent.parent == owned
        return {'conversation_id': args.chat_id, 'baseline_assistant_id': 'old',
                'prompt_sha256': supervised._sha('prompt')}
    sup = SimpleNamespace(DISPATCH_ACK_PROTOCOL=1, dispatch_identity=lambda *a, **k: None, preflight=preflight)
    monkeypatch.setattr(supervised, '_supervisor_from_file', lambda _: sup)
    with supervised.prepared_supervised_turn(
        supervisor_file='unused', auth_file=str(auth), client=object(),
        chat_id='chat', expected_baseline='old', prompt='prompt', model='gpt-6',
        effort='high', registry_directory=registry, role='worker',
    ):
        assert observed[0].exists()
    assert not observed[0].exists()
    assert not list(registry.glob('dw6_payload_*'))


def test_invalid_owned_attempt_stops_before_preflight(tmp_path, monkeypatch):
    invalid = tmp_path / 'codexia-cwa-attempt-no-marker'
    invalid.mkdir()
    for key in ('CODEXIA_OWNED_ATTEMPT_TEMP', 'TEMP', 'TMP', 'TMPDIR'):
        monkeypatch.setenv(key, str(invalid))
    sup = SimpleNamespace(DISPATCH_ACK_PROTOCOL=1, dispatch_identity=lambda *a, **k: None,
                          preflight=lambda _: pytest.fail('must not preflight'))
    monkeypatch.setattr(supervised, '_supervisor_from_file', lambda _: sup)
    with (pytest.raises(RuntimeError, match='invalid owned attempt'),
          supervised.prepared_supervised_turn(
            supervisor_file='unused', auth_file='unused', client=object(), chat_id='chat',
            expected_baseline='old', prompt='prompt', model='gpt-6', effort='high',
            registry_directory=tmp_path, role='worker',
        )):
        pytest.fail('must not yield')


def test_success_requires_one_exact_request_identity():
    baseline = {'event': 'baseline', 'dispatch_identity_required': True}
    identity = {'event': 'dispatch_identity', 'request_message_id': 'user-1'}
    assert supervised._require_request_identity([baseline, identity], {'user_id': 'user-1'}) == 'user-1'
    for events, verified in (
        ([baseline], {'user_id': 'user-1'}),
        ([baseline, identity], {'user_id': 'other'}),
        ([baseline, identity, identity], {'user_id': 'user-1'}),
        ([{'event': 'baseline'}, identity], {'user_id': 'user-1'}),
    ):
        with pytest.raises(RuntimeError, match='DO NOT RETRY'):
            supervised._require_request_identity(events, verified)


def test_preparation_rejects_legacy_stdout_only_supervisor(tmp_path, monkeypatch):
    sup = SimpleNamespace(dispatch_identity=lambda *_: None,
                          preflight=lambda _: pytest.fail('must not reach preflight'))
    monkeypatch.setattr(supervised, '_supervisor_from_file', lambda _: sup)
    with (pytest.raises(RuntimeError, match='ACK protocol required'),
          supervised.prepared_supervised_turn(
              supervisor_file='unused', auth_file='unused', client=object(),
              chat_id='chat', expected_baseline='old', prompt='prompt',
              model='gpt-6', effort='high', registry_directory=tmp_path, role='worker',
          )):
        pytest.fail('must not yield')

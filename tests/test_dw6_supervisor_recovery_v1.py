"""Read-only verification of Supervisor evidence; no reconciliation authority."""
import json
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_dw5_observed_controller_send_reconcile_v1 import (  # noqa: F401
    scenario, PROJECT, WORKER_CONV, CONTROLLER_CONV, PREDECESSOR, REQUEST, RESPONSE,
)
from tools.dw6_supervisor_recovery_v1 import inspect, recover, _sha


@pytest.fixture
def observed(scenario):
    path, chat, messages, _ = scenario
    journal = path.parent / 'dw6_supervised_journals' / 'controller' / (_sha(CONTROLLER_CONV + '|' + PREDECESSOR) + '.jsonl')
    journal.parent.mkdir(parents=True)
    events = [
        {'event':'baseline', 'conversation_id':CONTROLLER_CONV, 'baseline_assistant_id':PREDECESSOR, 'dispatch_identity_required':True, 'prompt_sha256':_sha(messages['request'].text)},
        {'event':'dw6_external_fence_committed', 'chat_id':CONTROLLER_CONV, 'baseline_assistant_id':PREDECESSOR, 'prompt_sha256':_sha(messages['request'].text)},
        {'event':'dispatch_identity', 'request_message_id':REQUEST},
        {'event':'summary', 'result':'VERIFIED', 'assistant_id':RESPONSE, 'verification':{'state':'verified','user_id':REQUEST,'assistant_id':RESPONSE,'finish_reason':'stop','response_digest':_sha(messages['response'].text)}},
    ]
    journal.write_text(''.join(json.dumps(e)+'\n' for e in events), encoding='utf8')
    class Reader:
        def get_messages(self, conversation, **kwargs):
            if conversation == WORKER_CONV:
                return [messages['worker']]
            assert conversation == CONTROLLER_CONV
            return [messages['predecessor'], messages['request'], messages['response']]
    return path, journal, messages, events, Reader()


def test_verified_evidence_is_read_only(observed):
    path, journal, _, _, client = observed
    before = path.read_bytes(), journal.read_bytes()
    result = inspect(registry=path, project=PROJECT, journal=journal, client=client)
    assert result['decision'] == 'no_commands'
    assert result['admission'] == 'DISABLED'
    assert (path.read_bytes(), journal.read_bytes()) == before


def test_inspector_closes_sqlite_handle(observed):
    path, journal, _, _, client = observed
    clone_root = path.parent / 'close-test'
    clone_root.mkdir()
    clone = clone_root / 'store.sqlite3'
    with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(clone)) as target:
        source.backup(target)
    clone_journal = clone_root / 'dw6_supervised_journals' / 'controller' / journal.name
    clone_journal.parent.mkdir(parents=True)
    clone_journal.write_bytes(journal.read_bytes())
    inspect(registry=clone, project=PROJECT, journal=clone_journal, client=client)
    renamed = clone.with_suffix('.renamed')
    clone.rename(renamed)
    renamed.rename(clone)


@pytest.mark.parametrize('fault', ['request', 'final', 'head', 'duplicate_identity', 'response_digest', 'wrong_journal'])
def test_ambiguous_evidence_fails_closed(observed, fault, tmp_path):
    path, journal, messages, events, client = observed
    if fault == 'request': messages['request'].text += ' changed'
    if fault == 'final': messages['response'].finish_reason = None
    if fault == 'head': messages['predecessor'].message_id = 'other'
    if fault == 'duplicate_identity': events.insert(3, events[2])
    if fault == 'response_digest': events[-1]['verification']['response_digest'] = '0' * 64
    journal.write_text(''.join(json.dumps(e)+'\n' for e in events), encoding='utf8')
    if fault == 'wrong_journal':
        other = tmp_path / 'other.jsonl'; other.write_bytes(journal.read_bytes()); journal = other
    before = path.read_bytes()
    with pytest.raises(ValueError):
        inspect(registry=path, project=PROJECT, journal=journal, client=client)
    assert path.read_bytes() == before


def approve(prompt):
    return prompt.removeprefix('Type ').removesuffix(': ')


def test_recovery_is_atomic_and_cannot_replay(observed):
    path, journal, _, _, client = observed
    result = recover(registry=path, project=PROJECT, journal=journal, client=client, confirm=approve)
    assert result['status'] == 'CONTROLLER_RECOVERED_NO_SEND'
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT phase,controller_message_id FROM dw5_controller_turn_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1', (PROJECT,)).fetchone() == ('ready', RESPONSE)
        assert db.execute('SELECT count(*) FROM dw6_controller_recovery_audit_v1').fetchone()[0] == 1
        late = db.execute("UPDATE dw5_controller_turn_v1 SET controller_message_id=?, phase='controller_known' WHERE project=? AND predecessor_message_id=? AND phase='send_admitted'", (RESPONSE, PROJECT, PREDECESSOR))
        assert late.rowcount == 0
        with pytest.raises(sqlite3.IntegrityError):
            db.execute('INSERT INTO dw5_controller_turn_v1 VALUES (?,?,?,?,?,?)', ('other', 'other', 'w', 'x', RESPONSE, 'ready'))
    with pytest.raises(ValueError):
        recover(registry=path, project=PROJECT, journal=journal, client=client, confirm=approve)


def test_live_writer_wins_before_recheck(observed):
    path, journal, _, _, client = observed
    def competing_writer(prompt):
        with sqlite3.connect(path) as db:
            db.execute("UPDATE dw5_controller_turn_v1 SET phase='controller_known', controller_message_id=? WHERE project=? AND phase='send_admitted'", (RESPONSE, PROJECT))
        return approve(prompt)
    with pytest.raises(ValueError):
        recover(registry=path, project=PROJECT, journal=journal, client=client, confirm=competing_writer)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM sqlite_master WHERE name='dw6_controller_recovery_audit_v1'").fetchone()[0] == 0


def test_two_recoveries_one_wins(observed):
    path, journal, _, _, client = observed
    gate = threading.Barrier(2)
    outcomes = []
    def run():
        def confirm(prompt):
            gate.wait(timeout=5)
            return approve(prompt)
        try:
            recover(registry=path, project=PROJECT, journal=journal, client=client, confirm=confirm)
            outcomes.append('recovered')
        except (ValueError, sqlite3.IntegrityError):
            outcomes.append('blocked')
    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads: thread.start()
    for thread in threads: thread.join(timeout=10)
    assert sorted(outcomes) == ['blocked', 'recovered']


def test_wrong_existing_index_rolls_back(observed):
    path, journal, _, _, client = observed
    with sqlite3.connect(path) as db:
        db.execute('CREATE INDEX dw6_unique_controller_result_v1 ON dw5_controller_turn_v1(project)')
    with pytest.raises(ValueError, match='uniqueness index differs'):
        recover(registry=path, project=PROJECT, journal=journal, client=client, confirm=approve)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT phase FROM dw5_controller_turn_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1", (PROJECT,)).fetchone() == ('send_admitted',)


def process_config(observed, tmp_path, mode):
    path, journal, messages, _, _ = observed
    config = {'registry': str(path), 'journal': str(journal), 'project': PROJECT,
              'worker_conversation': WORKER_CONV, 'controller_conversation': CONTROLLER_CONV,
              'predecessor': PREDECESSOR, 'response': RESPONSE, 'mode': mode,
              'messages': {name: vars(value) for name, value in messages.items()},
              'paused': str(tmp_path/'paused'), 'resume': str(tmp_path/'resume'),
              'started': str(tmp_path/'writer-started'), 'connected': str(tmp_path/'writer-connected'),
              'result': str(tmp_path/'writer-result')}
    config_path = tmp_path / (mode + '.json')
    config_path.write_text(json.dumps(config), encoding='utf-8')
    return config, config_path


def launch_helper(config_path):
    helper = Path(__file__).with_name('dw6_recovery_process_helper.py')
    return subprocess.Popen([sys.executable, '-B', str(helper), str(config_path)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@pytest.mark.parametrize(('mode', 'exit_code', 'committed'), [
    ('crash_before_audit', 71, False),
    ('crash_after_audit', 72, False),
    ('crash_after_update', 73, False),
    ('crash_after_commit', 74, True),
])
def test_real_process_crash_reopens_atomically(observed, tmp_path, mode, exit_code, committed):
    path, journal, _, _, client = observed
    _, config_path = process_config(observed, tmp_path, mode)
    process = launch_helper(config_path)
    assert process.wait(timeout=20) == exit_code
    with closing(sqlite3.connect(path)) as db:
        row = db.execute('SELECT phase,controller_message_id FROM dw5_controller_turn_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1', (PROJECT,)).fetchone()
        table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dw6_controller_recovery_audit_v1'").fetchone()
        audit_count = db.execute('SELECT count(*) FROM dw6_controller_recovery_audit_v1').fetchone()[0] if table else 0
    assert row == (('ready', RESPONSE) if committed else ('send_admitted', None))
    assert audit_count == (1 if committed else 0)
    if committed:
        with pytest.raises(ValueError):
            recover(registry=path, project=PROJECT, journal=journal, client=client, confirm=approve)
    else:
        assert recover(registry=path, project=PROJECT, journal=journal, client=client, confirm=approve)['status'] == 'CONTROLLER_RECOVERED_NO_SEND'


def test_competing_process_waits_for_admission_transaction(observed, tmp_path):
    config, recovery_config = process_config(observed, tmp_path, 'pause_after_authority')
    writer_config = tmp_path / 'writer.json'
    writer_config.write_text(json.dumps({**config, 'mode':'writer'}), encoding='utf-8')
    recovery_process = launch_helper(recovery_config)
    writer_process = None
    try:
        deadline = time.monotonic() + 10
        while not Path(config['paused']).exists() and time.monotonic() < deadline:
            assert recovery_process.poll() is None
            time.sleep(0.01)
        assert Path(config['paused']).exists()
        writer_process = launch_helper(writer_config)
        while not Path(config['connected']).exists() and time.monotonic() < deadline:
            assert writer_process.poll() is None
            time.sleep(0.01)
        assert Path(config['connected']).exists()
        with pytest.raises(subprocess.TimeoutExpired):
            writer_process.wait(timeout=0.3)
        assert not Path(config['result']).exists()
        Path(config['resume']).write_text('resume', encoding='utf-8')
        assert recovery_process.wait(timeout=10) == 0
        assert writer_process.wait(timeout=10) == 0
        assert Path(config['result']).read_text(encoding='utf-8') == '0'
    finally:
        for process in (writer_process, recovery_process):
            if process and process.poll() is None:
                process.kill()
                process.wait(timeout=5)


def test_competing_process_commits_first_recovery_fails(observed, tmp_path):
    path, journal, _, _, client = observed
    _, writer_config = process_config(observed, tmp_path, 'writer')
    writer = launch_helper(writer_config)
    assert writer.wait(timeout=10) == 0
    with pytest.raises(ValueError):
        recover(registry=path, project=PROJECT, journal=journal, client=client, confirm=approve)
    with closing(sqlite3.connect(path)) as db:
        row = db.execute('SELECT phase,controller_message_id FROM dw5_controller_turn_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1', (PROJECT,)).fetchone()
        assert row == ('controller_known', RESPONSE)
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name='dw6_controller_recovery_audit_v1'").fetchone() is None

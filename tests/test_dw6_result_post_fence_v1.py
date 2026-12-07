"""Exercise the real supervised adapter against temporary SQLite and fake transport.
No credentials, real CWA, shell commands or live WorkStore are used.
"""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace as NS

import pytest

from tools import dw6_supervised_send_v1 as adapter

WORK = 'synthetic-work'
CHAT = 'synthetic-chat'
BASE = 'synthetic-baseline'
PROMPT = 'synthetic shell result'
SHA = adapter._sha(PROMPT)
PAYLOAD = {'conversation_id': CHAT, 'source_message_id': BASE, 'text_sha256': SHA}


@pytest.fixture
def bound(tmp_path):
    path = tmp_path / 'work.sqlite3'
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE g2_work_v1(work_id TEXT PRIMARY KEY)')
        db.execute('CREATE TABLE g2_work_event_v1(event_id TEXT,work_id TEXT,sequence INTEGER,kind TEXT,payload_json TEXT,event_digest TEXT)')
        db.execute('INSERT INTO g2_work_v1 VALUES (?)', (WORK,))
        db.execute('INSERT INTO g2_work_event_v1 VALUES (?,?,?,?,?,?)',
                   ('event', WORK, 1, 'external.shell-result-handoff', json.dumps(PAYLOAD), 'a'*64))
    handoff = NS(work_id=WORK, kind='external.shell-result-handoff', payload=PAYLOAD,
                 event_id='event', event_digest='a'*64, sequence=1)
    baseline = {'conversation_id':CHAT, 'baseline_assistant_id':BASE,
                'prompt_sha256':SHA, 'dispatch_identity_required':True, 'dispatch_ack_required':True}
    turn = adapter.PreparedTurn(supervisor=NS(), args=NS(chat_id=CHAT), baseline=baseline,
                                expected_baseline=BASE, expected_prompt_sha=SHA, role='result_post')
    return path, handoff, turn


def test_exact_post_handoff_bound_read_only(bound):
    path, handoff, turn = bound
    before = path.read_bytes()
    assert turn.bind_post_fence(store_path=path, work_id=WORK, handoff=handoff) is turn
    turn._assert_admitted()
    assert path.read_bytes() == before


@pytest.mark.parametrize('sql', [
    "DELETE FROM g2_work_event_v1",
    "DELETE FROM g2_work_v1",
    "UPDATE g2_work_event_v1 SET event_digest='other'",
    "UPDATE g2_work_event_v1 SET payload_json='{}'",
    "UPDATE g2_work_event_v1 SET kind='external.shell-result-readback'",
    "UPDATE g2_work_event_v1 SET sequence=2",
    "INSERT INTO g2_work_event_v1 VALUES ('new','synthetic-work',2,'external.shell-result-handoff','{}','other')",
    "INSERT INTO g2_work_event_v1 VALUES ('new','synthetic-work',2,'external.shell-result-readback','{}','other')",
    "INSERT INTO g2_work_event_v1 VALUES ('new','synthetic-work',2,'work.cancelled','{}','other')",
])
def test_changed_or_missing_work_head_stops_before_spawn(bound, sql):
    path, handoff, turn = bound
    turn.bind_post_fence(store_path=path, work_id=WORK, handoff=handoff)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(sql)
    # No fake Supervisor methods exist; must reject even before journal creation.
    with pytest.raises(RuntimeError, match='NO SEND'):
        turn.execute(object())
    with pytest.raises(RuntimeError, match='single-use'):
        turn.execute(object())


@pytest.mark.parametrize('field,value', [('work_id','other'), ('kind','other'), ('payload',{})])
def test_wrong_handoff_rejected(bound, field, value):
    path, handoff, turn = bound
    setattr(handoff, field, value)
    with pytest.raises(RuntimeError, match='NO SEND'):
        turn.bind_post_fence(store_path=path, work_id=WORK, handoff=handoff)


def test_role_cannot_be_substituted(bound):
    path, handoff, turn = bound
    with pytest.raises(ValueError, match='invalid durable fence role'):
        turn.bind_fence(role='worker', registry=path, project='x', controller_id='c', worker_id=BASE, worker_sha256=SHA)
    turn.role = 'worker'
    with pytest.raises(RuntimeError, match='NO SEND'):
        turn.bind_post_fence(store_path=path, work_id=WORK, handoff=handoff)


def test_missing_fence_cannot_send(bound):
    _, _, turn = bound
    with pytest.raises(RuntimeError, match='missing explicit'):
        turn.execute(object())

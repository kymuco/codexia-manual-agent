"""Disposable journal fixtures and SQLite, no provider calls."""
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from tools.dw6_journal_evidence_v1 import final_summary
from tools.dw6_supervisor_bridge_v1 import controller_watch_frontier, validate_controller_journal

BASE = {'event':'baseline','conversation_id':'controller-chat','baseline_assistant_id':'current-controller'}
TIMEOUT = {'event':'summary','result':'UNRESOLVED_TIMEOUT'}
SESSION = 'a'*32
WATCH = {'event':'read_only_resumed','watch_session_id':SESSION,'model_sends':0}
FINAL = {'event':'summary','watch_session_id':SESSION,'model_sends':0,'result':'VERIFIED',
         'assistant_id':'answer','verification':{'state':'verified','user_id':'user','assistant_id':'answer','response_digest':'a'*64,'finish_reason':'stop'}}


def test_old_timeout_followed_by_verified_watch():
    assert final_summary([BASE,TIMEOUT,WATCH,FINAL]) == FINAL
    assert final_summary([BASE,WATCH,FINAL]) == FINAL  # crash before send summary
    assert final_summary([BASE,TIMEOUT]) == TIMEOUT


@pytest.mark.parametrize('events', [
    [BASE,TIMEOUT,FINAL],
    [BASE,TIMEOUT,WATCH,FINAL,FINAL],
    [BASE,TIMEOUT,WATCH],
    [BASE,TIMEOUT,WATCH,{'event':'read_only_resumed','watch_session_id':'b'*32,'model_sends':0},FINAL],
    [BASE,{'event':'summary','result':'BLOCKED_UNRELATED_OR_UNVERIFIABLE'},WATCH,FINAL],
    [BASE,TIMEOUT,WATCH,{'event':'dispatch_identity','request_message_id':'other'},FINAL],
    [BASE,TIMEOUT,WATCH,{**FINAL,'model_sends':1}],
    [BASE,TIMEOUT,WATCH,FINAL,{'event':'read_only_resumed','watch_session_id':'b'*32,'model_sends':0},
        {**FINAL,'watch_session_id':'b'*32,'assistant_id':'different'}],
])
def test_ambiguous_watch_evidence_is_not_admitted(events):
    with pytest.raises(ValueError): final_summary(events)


def test_controller_watch_uses_latest_admitted_turn(tmp_path):
    registry = tmp_path/'registry.sqlite3'
    with closing(sqlite3.connect(registry)) as db, db:
        db.execute('CREATE TABLE dw5_project_binding_v1 (project,phase,controller_conversation,controller_message_id)')
        db.execute('INSERT INTO dw5_project_binding_v1 VALUES (?,?,?,?)',('p','ready','controller-chat','bootstrap-controller'))
        db.execute('CREATE TABLE dw5_controller_turn_v1 (project,predecessor_message_id,worker_message_id,worker_sha256,controller_message_id,phase)')
        db.execute('INSERT INTO dw5_controller_turn_v1 VALUES (?,?,?,?,?,?)',('p','bootstrap-controller','worker-old','1'*64,'current-controller','ready'))
        db.execute('INSERT INTO dw5_controller_turn_v1 VALUES (?,?,?,?,?,?)',('p','current-controller','worker-new','2'*64,None,'send_admitted'))
    before=registry.read_bytes()
    f=controller_watch_frontier(registry=str(registry),project='p')
    assert f['bound_message_id']=='current-controller' and f['worker_id']=='worker-new'
    path=Path(f['journal_path']);path.parent.mkdir(parents=True)
    base={**BASE,'prompt_sha256':'3'*64,'dispatch_identity_required':True,'dispatch_ack_required':True}
    fence={'event':'dw6_external_fence_committed','chat_id':'controller-chat','baseline_assistant_id':'current-controller','prompt_sha256':'3'*64}
    identity={'event':'dispatch_identity','conversation_id':'controller-chat','parent_message_id':'current-controller','request_message_id':'new-user','dispatch_ack_protocol':1}
    path.write_text('\n'.join(map(json.dumps,[base,fence,identity]))+'\n')
    assert validate_controller_journal(str(path),f)[1]=='new-user'
    other=tmp_path/'unbound.jsonl';other.write_bytes(path.read_bytes())
    with pytest.raises(ValueError): validate_controller_journal(str(other),f)
    identity['parent_message_id']='bootstrap-controller'
    path.write_text('\n'.join(map(json.dumps,[base,fence,identity]))+'\n')
    with pytest.raises(ValueError): validate_controller_journal(str(path),f)
    assert registry.read_bytes()==before


def test_bounded_history_expands_only_for_missing_predecessor():
    from types import SimpleNamespace
    from tools.dw6_journal_evidence_v1 import bounded_messages
    calls=[]
    old=SimpleNamespace(message_id='predecessor')
    new=SimpleNamespace(message_id='answer')
    class Reader:
        def get_messages(self, chat, *, limit, include_empty):
            assert chat=='chat' and include_empty
            calls.append(limit)
            return [new] if limit==10 else [old,new]
    assert bounded_messages(Reader(),'chat','predecessor')==[old,new]
    assert calls==[10,40]
    class Duplicate:
        def get_messages(self, *args, **kw): return [old,old,new]
    with pytest.raises(ValueError,match='repeated'): bounded_messages(Duplicate(),'chat','predecessor')

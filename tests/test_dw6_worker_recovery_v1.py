"""Synthetic Worker recovery tests: no network and no model sends."""
import json
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools.dw_codexia_project_bootstrap_v1 import DW5ProjectRegistry
from tools.dw6_worker_continuation_v1 import WorkerContinuationStore, continuation_frontier, _prompt, _sha
from tools.dw6_worker_recovery_v1 import inspect, recover


@pytest.fixture(params=['send_admitted', 'worker_known'])
def scenario(tmp_path, request):
    path = tmp_path/'registry.sqlite3'; registry = DW5ProjectRegistry(path)
    with registry._open() as db:
        db.execute("INSERT INTO dw5_project_binding_v1 VALUES (?,?,?,?,?,?,?,?,?)",
                   ('lab','test/repo',str(tmp_path),'worker-chat','old-worker',_sha('old text'),'controller-chat','controller-id','ready'))
    store = WorkerContinuationStore(registry)
    store.arm(project='lab', controller_message_id='controller-id', controller_sha256=_sha('controller text'),
              worker_message_id='old-worker', worker_sha256=_sha('old text'), task='Bounded test task')
    store.transition(project='lab', controller_message_id='controller-id', from_phase='armed', to_phase='send_admitted')
    if request.param == 'worker_known':
        store.transition(project='lab', controller_message_id='controller-id', from_phase='send_admitted', to_phase='worker_known', result_id='answer-id')
    grant = dict(store.latest('lab')); binding = registry.require_ready('lab'); prompt = _prompt(binding=binding, record=grant)
    messages = {'controller':SimpleNamespace(role='assistant',message_id='controller-id',text='controller text'),
                'predecessor':SimpleNamespace(role='assistant',message_id='old-worker',text='old text'),
                'request':SimpleNamespace(role='user',message_id='request-id',text=prompt),
                'answer':SimpleNamespace(role='assistant',message_id='answer-id',text='completed answer',finish_reason='stop')}
    events = [{'event':'baseline','conversation_id':'worker-chat','baseline_assistant_id':'old-worker','dispatch_identity_required':True,'prompt_sha256':_sha(prompt)},
              {'event':'dw6_external_fence_committed','chat_id':'worker-chat','baseline_assistant_id':'old-worker','prompt_sha256':_sha(prompt)},
              {'event':'dispatch_identity','request_message_id':'request-id'},
              {'event':'summary','result':'VERIFIED','assistant_id':'answer-id','verification':{'state':'verified','user_id':'request-id','assistant_id':'answer-id','finish_reason':'stop','response_digest':_sha('completed answer')}}]
    journal=tmp_path/'dw6_supervised_journals'/'worker'/(_sha('worker-chat|old-worker')+'.jsonl');journal.parent.mkdir(parents=True)
    def write(): journal.write_text(''.join(json.dumps(e)+'\n' for e in events),encoding='utf8')
    write()
    class Reader:
        def get_messages(self, cid, **kwargs):
            if cid == 'controller-chat': return [messages['controller']]
            assert cid == 'worker-chat'
            return [messages[k] for k in ('predecessor','request','answer')]
    return path,journal,messages,events,write,Reader(),request.param


def approve(prompt): return prompt.removeprefix('Type ').removesuffix(': ')


def test_recover_exact_worker_once(scenario):
    path,journal,_,_,_,client,_ = scenario
    assert inspect(registry=path,project='lab',journal=journal,client=client)['admission'] == 'DISABLED'
    assert recover(registry=path,project='lab',journal=journal,client=client,confirm=approve)['status'] == 'WORKER_RECOVERED_NO_SEND'
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT phase,result_worker_message_id FROM dw6_worker_continuation_v1').fetchone() == ('verified','answer-id')
        assert db.execute('SELECT count(*) FROM dw6_worker_recovery_audit_v1').fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO dw6_worker_continuation_v1 VALUES (?,?,?,?,?,?,?,?,?)",
                       ('other','controller-2','a','worker-2','b','task','c','verified','answer-id'))
    state={'project':'lab','next_action':'interpret','work_id':None,'controller_message_id':'controller-id',
           'worker_message_id':'answer-id','worker_advanced':True,'controller_phase':'ready'}
    assert continuation_frontier(state,DW5ProjectRegistry(path)) == {}
    with pytest.raises(ValueError): recover(registry=path,project='lab',journal=journal,client=client,confirm=approve)


@pytest.mark.parametrize('fault', ['controller', 'predecessor', 'request', 'response', 'finish', 'identity', 'task', 'known_id'])
def test_uncertain_worker_evidence_is_never_admitted(scenario,fault):
    path,journal,messages,events,write,client,phase = scenario
    if fault == 'controller': messages['controller'].text += 'changed'
    if fault == 'predecessor': messages['predecessor'].message_id = 'other'
    if fault == 'request': messages['request'].text += 'changed'
    if fault == 'response': messages['answer'].text += 'changed'
    if fault == 'finish': messages['answer'].finish_reason = None
    if fault == 'identity': events[2]['request_message_id'] = 'other'; write()
    if fault == 'task':
        with closing(sqlite3.connect(path)) as db:
            with db: db.execute("UPDATE dw6_worker_continuation_v1 SET task='changed'")
    if fault == 'known_id':
        if phase != 'worker_known': pytest.skip('identity applies to worker_known')
        with closing(sqlite3.connect(path)) as db:
            with db: db.execute("UPDATE dw6_worker_continuation_v1 SET result_worker_message_id='other'")
    with pytest.raises(ValueError): recover(registry=path,project='lab',journal=journal,client=client,confirm=approve)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT phase FROM dw6_worker_continuation_v1').fetchone()[0] == phase
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='dw6_worker_recovery_audit_v1'").fetchone()


def test_concurrent_normal_writer_wins_without_recovery(scenario):
    path,journal,_,_,_,client,phase = scenario
    def competing(prompt):
        with closing(sqlite3.connect(path)) as db:
            with db: db.execute("UPDATE dw6_worker_continuation_v1 SET phase='verified',result_worker_message_id='answer-id'")
        return approve(prompt)
    with pytest.raises(ValueError): recover(registry=path,project='lab',journal=journal,client=client,confirm=competing)
    with closing(sqlite3.connect(path)) as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='dw6_worker_recovery_audit_v1'").fetchone()


def test_two_worker_recoveries_do_not_duplicate(scenario):
    path,journal,_,_,_,client,_=scenario
    barrier=threading.Barrier(2);outcomes=[]
    def run():
        def confirm(prompt):
            barrier.wait(timeout=5)
            return approve(prompt)
        try:
            recover(registry=path,project='lab',journal=journal,client=client,confirm=confirm)
            outcomes.append('recovered')
        except (ValueError,sqlite3.IntegrityError):
            outcomes.append('blocked')
    threads=[threading.Thread(target=run) for _ in range(2)]
    for thread in threads: thread.start()
    for thread in threads: thread.join(timeout=10)
    assert sorted(outcomes)==['blocked','recovered']


@pytest.mark.parametrize(('mode','exit_code','committed'), [
    ('before_audit',71,False), ('after_audit',72,False),
    ('after_update',73,False), ('after_commit',74,True),
])
def test_worker_recovery_process_crash(scenario,tmp_path,mode,exit_code,committed):
    path,journal,messages,_,_,client,phase = scenario
    config={'registry':str(path),'journal':str(journal),'mode':mode,
            'messages':{key:vars(value) for key,value in messages.items()}}
    config_path=tmp_path/'crash-config.json';config_path.write_text(json.dumps(config),encoding='utf8')
    helper=Path(__file__).with_name('dw6_worker_recovery_process_helper.py')
    process=subprocess.run([sys.executable,'-B',str(helper),str(config_path)],capture_output=True,timeout=15)
    assert process.returncode == exit_code
    with closing(sqlite3.connect(path)) as db:
        row=db.execute('SELECT phase,result_worker_message_id FROM dw6_worker_continuation_v1').fetchone()
        table=db.execute("SELECT 1 FROM sqlite_master WHERE name='dw6_worker_recovery_audit_v1'").fetchone()
        count=db.execute('SELECT count(*) FROM dw6_worker_recovery_audit_v1').fetchone()[0] if table else 0
    assert row == (('verified','answer-id') if committed else (phase,'answer-id' if phase == 'worker_known' else None))
    assert count == (1 if committed else 0)
    if committed:
        with pytest.raises(ValueError): recover(registry=path,project='lab',journal=journal,client=client,confirm=approve)
    else:
        assert recover(registry=path,project='lab',journal=journal,client=client,confirm=approve)['status']=='WORKER_RECOVERED_NO_SEND'

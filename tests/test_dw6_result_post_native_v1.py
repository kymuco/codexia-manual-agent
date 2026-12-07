"""Native WorkStore + actual DW6 post path, synthetic observations and CWA.
Approval/capability projection is stubbed here; real approval is tested elsewhere.
This test intentionally requires the full local Codexia source tree.
"""
from contextlib import closing
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from codexia_manual_agent.work_core import SqliteWorkStore, Work, WorkEvent, WorkIngressBinding
from tools import dw6_supervised_send_v1 as adapter
from tools import dw_codexia_shell_plan_v1 as shell
from tools import dw6_governed_work_loop_v1 as dw6


def sha(s): return hashlib.sha256(s.encode('utf-8')).hexdigest()


class Journal:
    def __init__(self, path, *, create):
        assert create
        self.file = Path(path).open('x', encoding='utf-8')
    def record(self, kind, **fields):
        self.file.write(json.dumps({'event': kind, **fields})+'\n')
        self.file.flush()
    def close(self): self.file.close()


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.delenv('CODEXIA_OWNED_ATTEMPT_TEMP', raising=False)
    work = Work.create(objective='synthetic candidate', ingress=WorkIngressBinding.create(
        source_namespace='synthetic.phase-b', source_id=str(uuid4()), payload_digest='a'*64))
    store = SqliteWorkStore(tmp_path / 'work.sqlite3')
    store.create(work)
    wid = work.work_id
    chat, ctl, base, cid = [str(uuid4()) for _ in range(4)]
    worker_text, controller_text = 'synthetic worker', 'synthetic controller'
    dec = NS(source=NS(conversation_id=chat, source_message_id=base, source_sha256=sha(worker_text),
                     project='synthetic', repo='synthetic/example'),
             controller_conversation_id=ctl, controller_message_id=cid,
             controller_sha256=sha(controller_text), plan=NS(digest='f'*64))
    cap = NS(state=NS(value='succeeded'), outcome=NS(to_dict=lambda: {'observation':{'execution':{}}}))
    monkeypatch.setattr(shell, '_decision', lambda *_: dec)
    monkeypatch.setattr(shell, '_approved', lambda *_: None)
    monkeypatch.setattr(shell, '_caps', lambda *_: [cap])
    msg = shell._result_message(dec, [cap], wid)
    digest = sha(msg)
    monkeypatch.setattr('builtins.input', lambda _: 'POST '+digest[:12])
    auth = tmp_path / 'synthetic-auth.json'; auth.write_text('{}', encoding='utf-8')
    base_node = NS(message_id=base, role='assistant', text=worker_text, finish_reason='stop')
    ctl_node = NS(message_id=cid, role='assistant', text=controller_text, finish_reason='stop')
    user = NS(message_id=str(uuid4()), role='user', text=msg, finish_reason=None)
    reply = NS(message_id=str(uuid4()), role='assistant', text='synthetic verified result', finish_reason='stop')
    c = NS(store=store, wid=wid, chat=chat, dec=dec, auth=str(auth), msg=msg, digest=digest,
           sends=0, mode='ok', latest=[base_node], reply=reply, user=user)
    def append_other():
        head = store.snapshot(wid)
        other = WorkEvent.create(work_id=wid, sequence=head.revision+1, previous_event_digest=head.last_event_digest,
                                 kind='synthetic.concurrent-entry', payload={})
        store.append(wid, expected_revision=head.revision, event=other)
    def get_messages(conversation, *, limit=1, **kwargs):
        return ([ctl_node] if conversation == ctl else c.latest)[-limit:]
    def bad_send(*args, **kwargs): pytest.fail('direct CWA send bypassed Supervisor')
    c.client = NS(get_messages=get_messages, send=bad_send)
    def preflight(args):
        assert Path(args.prompt_file).read_text(encoding='utf-8') == msg
        if c.mode == 'preflight_fail': raise TimeoutError('fake read failed')
        if c.mode == 'before_admission_drift': append_other()
        return {'conversation_id':chat, 'baseline_assistant_id':base, 'prompt_sha256':digest}
    def start_sender(args, prompt_sha, baseline):
        assert prompt_sha == digest and baseline == base
        events = store.events(wid)
        assert events[-1].kind == shell._POST_HANDOFF
        assert dict(events[-1].payload) == {'conversation_id':chat,'source_message_id':base,'text_sha256':digest}
        c.sends += 1
        return NS(pid=123, poll=lambda:0)
    def observer(args, journal, baseline, *, process):
        journal.record('dispatch_identity', request_message_id=user.message_id, conversation_id=chat,
                       parent_message_id=base, dispatch_ack_protocol=1)
        if c.mode == 'timeout':
            journal.record('summary',result='UNRESOLVED_TIMEOUT'); return 2
        c.latest.extend([user,reply])
        journal.record('summary', result='VERIFIED', assistant_id=reply.message_id,
                       verification={'state':'verified','finish_reason':'stop','user_id':user.message_id,
                                     'assistant_id':reply.message_id,'response_digest':sha(reply.text)})
        if c.mode == 'after_send_drift': append_other()
        if c.mode == 'wrong_reply': c.latest[-1] = NS(message_id=reply.message_id, role='assistant',text='other',finish_reason='stop')
        return 0
    sup = NS(DISPATCH_ACK_PROTOCOL=1, dispatch_identity=lambda:None, preflight=preflight,
             Journal=Journal, start_sender=start_sender, run_observer=observer,
             terminate_tree=lambda *a, **k: None)
    monkeypatch.setattr(adapter, '_supervisor_from_file', lambda _:sup)
    c.run = lambda: shell._post(store,wid,c.client,'gpt-6',supervisor_file='synthetic-supervisor',auth_file=c.auth)
    c.kinds = lambda: [e.kind for e in store.events(wid)]
    return c


def test_verified_post_advances_exact_handoff(case):
    c=case
    out=c.run()
    assert out['status']=='SAME_WORKER_CHAT_READBACK_VERIFIED'
    assert c.sends==1 and c.kinds()==[shell._POST_HANDOFF,shell._POST_RECEIPT]
    journal=next((Path(c.store.path).parent/'dw6_supervised_journals'/'result_post').glob('*.jsonl'))
    audit=[json.loads(x) for x in journal.read_text(encoding='utf-8').splitlines()]
    ev=next(x for x in audit if x['event']=='dw6_external_fence_committed')
    handoff=c.store.events(c.wid)[0]
    assert ev['handoff_event_id']==handoff.event_id and ev['handoff_event_digest']==handoff.event_digest
    assert dw6.choose_action(controller_phase='ready',controller_matches=True,worker_advanced=True,
                             controller_decision='commands',work={'post_handoff':True,'post_receipt':True})=='interpret'
    with pytest.raises(ValueError,match='already handed off'): c.run()
    assert c.sends==1


@pytest.mark.parametrize('mode', ['timeout','wrong_reply','after_send_drift'])
def test_ambiguous_post_keeps_fence_and_blocks_replay(case,mode):
    c=case;c.mode=mode
    with pytest.raises(Exception): c.run()
    assert c.sends==1 and c.kinds().count(shell._POST_HANDOFF)==1 and shell._POST_RECEIPT not in c.kinds()
    assert dw6.choose_action(controller_phase='ready',controller_matches=True,worker_advanced=False,
                             controller_decision='commands',work={'post_handoff':True,'post_receipt':False})=='blocked_ambiguous_post'
    # Fresh WorkStore instance: the fence survives interpreter restart.
    reopened=SqliteWorkStore(c.store.path)
    with pytest.raises(ValueError,match='already handed off'):
        shell._post(reopened,c.wid,c.client,'gpt-6',supervisor_file='synthetic',auth_file=c.auth)
    assert c.sends==1


@pytest.mark.parametrize('mode',['preflight_fail','before_admission_drift'])
def test_pre_admission_failure_has_zero_sends(case,mode):
    c=case;c.mode=mode
    with pytest.raises(Exception): c.run()
    assert c.sends==0 and shell._POST_HANDOFF not in c.kinds()


def test_confirmation_denied_never_admits(case,monkeypatch):
    monkeypatch.setattr('builtins.input',lambda _: 'NO')
    with pytest.raises(ValueError, match='declined'): case.run()
    assert case.sends==0 and case.kinds()==[]


def test_dw6_passes_supervisor_to_post(case,monkeypatch):
    c=case
    result=dw6.advance(state={'next_action':'await_post','work_id':c.wid,'project':'synthetic'},
                      registry=None,client=c.client,store_path=str(c.store.path),requested='post',
                      model='gpt-6',reasoning_effort='high',reason=None,
                      supervisor_file='synthetic-supervisor',auth_file=c.auth)
    assert result['status']=='SAME_WORKER_CHAT_READBACK_VERIFIED' and c.sends==1


def test_owned_post_wraps_once_without_runtime_access(tmp_path, monkeypatch):
    import codexia_manual_agent.execution.cwa_owned_temp as owned
    calls=[]
    def fake_launch(cmd, **kwargs):
        calls.append((cmd,kwargs)); return NS(timed_out=False,exit_code=17)
    monkeypatch.setattr(owned,'run_owned_attempt',fake_launch)
    assert dw6.main(['advance','--project','synthetic','--auth-file','fake',
                      '--post','--supervisor-file','fake-supervisor',
                      '--owned-temp-root',str(tmp_path),'--owned-timeout','120']) == 17
    assert len(calls)==1 and '--post' in calls[0][0] and '--supervisor-file' in calls[0][0]
    assert not any(x.startswith('--owned-') for x in calls[0][0])

import sqlite3
from dataclasses import replace
import pytest
from test_dw87b_program_cognition_host import env
from test_dw87b_program_conversation import setup
from tools import dw87c_continuous_runtime_v1 as rt
from tools import dw87b_program_cognition_host_v1 as m

def runtime(env,**kw):
    a,plan,base,scope,sent,op=setup(env,**kw)
    (env.store.path.parent/'runtime-control').mkdir()
    return a,sent,lambda:rt.Runtime(op())

@pytest.mark.parametrize('decision',['approve','reject'])
def test_live_shape_two_children_and_terminal(env,decision):
    a,sent,op=runtime(env,decision=decision)
    result=op().run(); assert result['reason']=='review_rejected_stop'
    assert result['send_admissions']==4 and len(result['result']['path'])==2
    assert a.status()['revoked'] and result['work_completion'] is False
    assert op().run()==result and len(sent)==4
    assert op().status()['stop']==result

def test_budget_stop(env):
    a,sent,op=runtime(env,budget=2)
    v=op().run(); assert v['reason']=='budget_exhausted' and v['send_admissions']==2 and a.status()['revoked']

def test_lost_send_is_not_retry(env):
    def lost(*args): raise OSError('unknown')
    a,sent,op=runtime(env,bad_turn=lost)
    v=op().run(); assert v['reason']=='recovery_required' and v['send_admissions']==1
    assert op().run()==v and len(sent)==1

def test_expired_no_send(env,monkeypatch):
    a,sent,op=runtime(env); monkeypatch.setattr(m.time,'time',lambda:a.scope.expires_unix+1)
    assert op().run()['reason']=='expired_before_run' and not sent and a.status()['revoked']

def test_operator_revoke(env):
    a,sent,op=runtime(env); v=op().revoke(); assert op().run()==v and not sent and a.status()['revoked']

def test_previous_revocation(env):
    a,sent,op=runtime(env); a.revoke(); assert op().run()['reason']=='revoked_before_run' and not sent

def test_terminal_tamper(env):
    a,sent,op=runtime(env); op().revoke()
    with sqlite3.connect(a.path) as db: db.execute("UPDATE runtime_stop SET material='{}'")
    with pytest.raises(m.ProgramDenied,match='STOP_DIGEST_CHANGED'): op().run()
    assert not sent

def test_resume_between_children(env):
    a,sent,op=runtime(env); p=op().program; assert p.drive(max_steps=8)['reason']=='bound_exhausted' and len(sent)==2
    out=op().run(); assert len(out['result']['path'])==2 and len(sent)==4 and a.status()['revoked']

def test_no_progress(env,monkeypatch):
    a,sent,op=runtime(env); r=op(); monkeypatch.setattr(r.program,'drive',lambda **kw:{'reason':'bound_exhausted','path':[]})
    assert r.run()['reason']=='no_progress' and a.status()['revoked']

def test_stop_atomic(env):
    a,sent,op=runtime(env)
    with sqlite3.connect(a.path) as db:
        db.execute("CREATE TRIGGER stop_abort BEFORE UPDATE OF revoked ON program BEGIN SELECT RAISE(ABORT,'crash'); END")
    with pytest.raises(sqlite3.IntegrityError): op().revoke()
    assert not a.status()['revoked'] and op().status()['stop'] is None
    with sqlite3.connect(a.path) as db: db.execute('DROP TRIGGER stop_abort')
    assert op().revoke()['grant_revoked']

from tools import dw87c_research_live_v1 as live
from tools import dw87b_program_conversation_v1 as conv, dw87b_program_continuation_v1 as cont
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
from uuid import uuid4
import json

@pytest.fixture
def live_env(env, tmp_path, monkeypatch):
    base=env.ps[0].scope
    settings={'auth_file':'fake','supervisor_file':'fake','supervisor_sha256':'f'*64}
    monkeypatch.setattr(live,'source_material',lambda root,script:(base,settings,'historical synthetic source'))
    monkeypatch.setattr(live.rt,'check_live_settings',lambda settings:None)
    script=tmp_path/'mock.py'; script.touch(); root=tmp_path/live.ROOT
    sess=live.prepare(root,script); assert not (root/'approval.json').exists()
    sess2,store,base2,plan,scope=live.load(root); assert sess2==json.loads((root/'session.json').read_text()) and sess2['session_digest']==sess['session_digest'] and base2==base
    return root,sess2,store,base,plan,scope

@pytest.mark.parametrize('first,branch',[('approve','followup'),('reject','revision')])
def test_live_adapter_exact_native_request(live_env, monkeypatch,first,branch):
    root,sess,store,base,plan,scope=live_env
    a=conv.Authority.admit(store,scope,approved_digest=scope.digest,plan=plan,base=base)
    sent=[]
    monkeypatch.setattr(live.rt.LazyHistory,'get',lambda self:object())
    class FakeSupervisor:
        def __init__(self,*,store,request,authority,client,supervisor_file,auth_file): self.request=request; self.authority=authority
        def send_once(self,g,prompt):
            from codexia_manual_agent.standalone_host.persistent_cognition import render_prompt
            assert render_prompt(self.request)==prompt; g.verify_request(self.request)
            x=json.loads(json.loads(prompt)['context']); k=x['continuation']['slot_id']; sent.append((g,k,x))
            e=x['evidence']['evidence_sha256']; co=x['continuation_sha256']
            if g.role_id==cont.WORKER:
                value=dict(evidence_sha256=e,continuation_sha256=co,assessment='tradeoff',findings=[dict(comparison_id='x',mean_direction='lower')],interpretation='observed',limitations='synthetic',next_hypothesis='test')
            else: value=dict(evidence_sha256=e,continuation_sha256=co,worker_sha256=m.sha(x['worker_output']),decision=first if k=='synthesis' else 'approve',rationale='review')
            raw=m.canonical(value)
            return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),str(uuid4()),m.sha(prompt),m.sha(raw),raw,'stop')
    monkeypatch.setattr(live.transport,'SupervisorCognitionTransport',FakeSupervisor)
    result=live.build_runtime(a,plan,base,sess['transport']).run()
    assert result['reason']=='review_approved_stop' and result['send_admissions']==4
    assert [k for _,k,_ in sent]==['synthesis','synthesis',branch,branch]
    for i in range(2): assert sent[i+2][0].parent_message_id==result['result']['path'][0]['receipts'][i]['assistant_message_id']
    assert sent[2][2]['continuation']['prior']==result['result']['path'][0]
    live.export(root,result); live.export(root,result)
    assert live.rt.read_json(root/'program-stop.json')==result
    assert live.build_runtime(conv.Authority(store,scope),plan,base,sess['transport']).run()==result and len(sent)==4

def test_live_session_rehash_scope_change(live_env):
    root,sess,_,_,_,_=live_env; sess['program_scope']['max_sends']=6; sess['session_digest']=m.sha(m.canonical({k:v for k,v in sess.items() if k!='session_digest'})); (root/'session.json').write_text(m.canonical(sess))
    with pytest.raises(m.ProgramDenied,match='LIVE_SCOPE_CHANGED'): live.load(root)

def test_live_prepare_not_repeated(live_env):
    root,sess,*_=live_env
    with pytest.raises(m.ProgramDenied,match='LIVE_ROOT_ALREADY_EXISTS'): live.prepare(root,sess['recovery_script'])

def test_cli_exact_approval(live_env,monkeypatch):
    root,sess,store,_,_,scope=live_env
    monkeypatch.setattr('sys.argv',['live','start','--root',str(root)])
    monkeypatch.setattr('builtins.input',lambda _: 'RUN '+sess['session_digest'][:12])
    with pytest.raises(m.ProgramDenied,match='EXACT_RUNTIME_APPROVAL_REQUIRED'): live.main()
    assert not (root/'approval.json').exists() and not conv.Authority.ledger_path(store,scope.parent_id).exists()

def test_cli_single_approval_and_terminal_resume(live_env,monkeypatch):
    root,sess,store,_,_,scope=live_env
    # Use the real CLI lifecycle with an already expired-by-transport stop;
    # fake Supervisor raises before returning a VerifiedTurn.
    called=[]
    class Fail:
        def __init__(self,*args,**kwargs): pass
        def send_once(self,g,p): called.append(g.request_id); raise OSError('unknown')
    monkeypatch.setattr(live.rt.LazyHistory,'get',lambda self:object())
    monkeypatch.setattr(live.transport,'SupervisorCognitionTransport',Fail)
    monkeypatch.setattr('sys.argv',['live','start','--root',str(root)])
    monkeypatch.setattr('builtins.input',lambda _: 'RUN '+sess['session_digest'])
    live.main(); v=live.rt.read_json(root/'program-stop.json'); assert v['reason']=='recovery_required' and len(called)==1
    assert conv.Authority(store,scope).status()['revoked']
    with pytest.raises(m.ProgramDenied,match='LIVE_START_NOT_AVAILABLE'): live.main()
    monkeypatch.setattr('sys.argv',['live','resume','--root',str(root),'--previous-owner-stopped']); live.main()
    assert len(called)==1 and live.rt.read_json(root/'program-stop.json')==v

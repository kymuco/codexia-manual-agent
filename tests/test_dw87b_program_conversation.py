from dataclasses import replace
import json, sqlite3
from uuid import uuid4
import pytest
from test_dw87b_program_cognition_host import env
from tools import dw87b_program_cognition_host_v1 as m, dw87b_program_progression_v1 as r, dw87b_program_continuation_v1 as c, dw87b_program_conversation_v1 as d
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn, SingleTurnCognitionAuthority as Ledger
from codexia_manual_agent.delegation_core import project_delegations

def setup(env,*,decision='reject',linear=False,budget=4,bad_turn=None):
    base=env.ps[0].scope
    stages=(r.Stage('0',on_reject='1'),r.Stage('1',on_reject='2'),r.Stage('2')) if linear else (r.Stage('0',on_approve='2',on_reject='1'),r.Stage('1'),r.Stage('2'))
    plan=c.Plan(c.evidence_digest(base),'0',stages)
    providers={k:c.Provider(base,plan,k) for k in ('0','1','2')}
    slots=tuple(replace(sl,pack_digest=providers[sl.slot_id].pack.binding_digest,workflow_digest=providers[sl.slot_id].binding.binding_digest,turns=tuple(m.TurnSlot(b.binding_digest,'chat-'+str(j),'initial-'+str(j) if sl.slot_id=='0' else d.marker(sl.slot_id)) for j,b in enumerate(providers[sl.slot_id].roles))) for sl in env.slots)
    scope=replace(env.scope,basis_digest=d.basis(plan),slots=slots,max_sends=budget)
    a=d.Authority.admit(env.store,scope,approved_digest=scope.digest,plan=plan,base=base)
    sent=[]; ts={}
    class T:
        def __init__(self,k,role): self.k,self.role=k,role
        def send_once(self,g,prompt):
            x=json.loads(json.loads(prompt)['context']); sent.append((self.k,self.role,g,x))
            e=x['evidence']['evidence_sha256']; cont=x['continuation_sha256']
            if self.role==c.WORKER:
                v=dict(evidence_sha256=e,continuation_sha256=cont,assessment='tradeoff',findings=[dict(comparison_id='x',mean_direction='lower')],interpretation='new '+str(len(sent)),limitations='synthetic',next_hypothesis='test')
            else:
                v=dict(evidence_sha256=e,continuation_sha256=cont,worker_sha256=m.sha(x['worker_output']),decision=decision if self.k=='0' else 'reject',rationale='actual review '+str(len(sent)))
            raw=m.canonical(v); turn=VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),str(uuid4()),m.sha(prompt),m.sha(raw),raw,'stop')
            return bad_turn(self.k,self.role,turn,sent) if bad_turn else turn
    for k,p in providers.items(): ts[k]={b.binding_digest:T(k,b.role_id) for b in p.roles}
    def open_(): return d.Program(d.Authority(env.store,scope),plan,scope=base,transports=ts)
    return a,plan,base,scope,sent,open_

@pytest.mark.parametrize('decision,branch',[('approve','2'),('reject','1')])
def test_dynamic_anchors(env,decision,branch):
    a,_,_,_,sent,open_=setup(env,decision=decision)
    out=open_().drive(); first,second=out['path']
    assert [x[0] for x in sent]==['0','0',branch,branch]
    for i in range(2):
        assert sent[i][2].parent_message_id=='initial-'+str(i)
        assert sent[i+2][2].parent_message_id==first['receipts'][i]['assistant_message_id']
        assert sent[i+2][2].conversation_id==sent[i][2].conversation_id
        assert sent[i+2][3]['continuation']['prior']==first
        assert second['receipts'][i]['parent_message_id']==sent[i+2][2].parent_message_id
    before=a.status(); assert open_().drive()['path']==out['path'] and len(sent)==4 and a.status()==before

def test_three_stages(env):
    a,_,_,_,sent,open_=setup(env,linear=True,budget=6)
    path=open_().drive()['path']; assert len(path)==3 and len(sent)==6
    for i in (1,2):
        for j in (0,1): assert sent[2*i+j][2].parent_message_id==path[i-1]['receipts'][j]['assistant_message_id']
    assert a.status()['send_admissions']==6

def test_restart_between_stages(env):
    _,_,_,_,sent,open_=setup(env); assert open_().drive(max_steps=8)['reason']=='bound_exhausted'
    assert len(sent)==2; out=open_().drive(); assert len(sent)==4
    assert sent[2][2].parent_message_id==out['path'][0]['receipts'][0]['assistant_message_id']

@pytest.mark.parametrize('native',[True,False])
def test_rehash_not_provenance(env,native):
    a,_,_,_,sent,open_=setup(env); open_().drive(max_steps=8); req=sent[0][2].request_id
    if native:
        with sqlite3.connect(Ledger.ledger_path(env.store,req)) as db:
            raw=db.execute('SELECT receipt_json FROM single_turn').fetchone()[0]; value=json.loads(raw); value['turn']['assistant_message_id']=str(uuid4()); new=m.canonical(value)
            db.execute('UPDATE single_turn SET receipt_json=?,receipt_digest=?',(new,m.sha(new)))
    else:
        with sqlite3.connect(a.path) as db:
            v=json.loads(db.execute('SELECT turn_json FROM conversation_identity WHERE request_id=?',(req,)).fetchone()[0]); v['assistant_message_id']=str(uuid4()); raw=m.canonical(v); db.execute('UPDATE conversation_identity SET turn_json=?,turn_digest=? WHERE request_id=?',(raw,m.sha(raw),req))
    with pytest.raises(m.ProgramDenied,match='CONVERSATION_IDENTITY_CHANGED'): open_().drive()
    assert len(sent)==2

def test_wrong_readback_parent(env):
    _,_,_,_,sent,open_=setup(env,bad_turn=lambda k,r,t,s:replace(t,parent_message_id='bad'))
    with pytest.raises(RuntimeError,match='CognitionPort failed'): open_().drive()
    assert open_().drive()['reason']=='recovery_required' and len(sent)==1

def test_unknown_send(env):
    def lost(*args): raise RuntimeError('unknown send')
    a,_,_,_,sent,open_=setup(env,bad_turn=lost)
    with pytest.raises(RuntimeError,match='CognitionPort failed'): open_().drive()
    assert open_().drive()['reason']=='recovery_required' and len(sent)==1 and a.status()['send_admissions']==1

def test_reused_old_message(env):
    def reused(k,r,t,s): return replace(t,assistant_message_id='initial-0') if k=='1' and r==c.WORKER else t
    a,_,_,_,sent,open_=setup(env,bad_turn=reused)
    with pytest.raises(RuntimeError,match='CognitionPort failed'): open_().drive()
    assert open_().drive()['reason']=='recovery_required' and len(sent)==3

def test_scope_wrong_chat_or_marker(env):
    a,plan,base,scope,sent,open_=setup(env)
    sl=scope.slots[1]; t=sl.turns[0]
    for changed,match in [(replace(t,conversation='other-chat'),'CHAT_SCOPE'),(replace(t,parent_message='manual-id'),'DYNAMIC_MARKER')]:
        bad=replace(scope,slots=(scope.slots[0],replace(sl,turns=(changed,sl.turns[1])),scope.slots[2]))
        with pytest.raises(m.ProgramDenied,match=match): d.validate_scope(bad,plan,base)
    assert not sent

def test_revoke_and_budget(env):
    a,_,_,_,sent,open_=setup(env,budget=2); result=open_().drive(); assert result['reason']=='budget_exhausted' and len(sent)==2
    a.revoke()
    with pytest.raises(m.ProgramDenied,match='PROGRAM_REVOKED'): open_().drive()
    assert len(sent)==2

def test_missing_pin_stops_before_descendant(env):
    a,_,_,_,sent,open_=setup(env); open_().drive(max_steps=8)
    with sqlite3.connect(a.path) as db: db.execute('DELETE FROM conversation_identity WHERE request_id=?',(sent[1][2].request_id,))
    with pytest.raises(m.ProgramDenied,match='CONVERSATION_IDENTITY_CHANGED'): open_().drive()
    assert len(sent)==2 and len(project_delegations(env.store.events(env.parent.work_id)))==1

def test_no_second_approval(env):
    a,plan,base,scope,sent,open_=setup(env)
    changed=replace(scope,max_sends=6)
    with pytest.raises(FileExistsError): d.Authority.admit(env.store,changed,approved_digest=changed.digest,plan=plan,base=base)
    assert not sent

def test_partial_initialization_denies_send(env):
    a,_,_,_,sent,open_=setup(env)
    with sqlite3.connect(a.path) as db: db.execute('DROP TABLE conversation_identity')
    with pytest.raises(sqlite3.OperationalError,match='conversation_identity'): open_().drive()
    assert not sent and a.status()['send_admissions']==0

def test_inflight_receipt_after_revoke(env):
    holder={}
    def revoke(k,r,t,s): holder['a'].revoke(); return t
    a,_,_,_,sent,open_=setup(env,bad_turn=revoke); holder['a']=a
    with pytest.raises(m.ProgramDenied,match='PROGRAM_REVOKED'): open_().drive()
    assert len(sent)==1 and a.status()['send_admissions']==1
    with sqlite3.connect(a.path) as db: assert db.execute('SELECT count(*) FROM conversation_identity').fetchone()==(1,)
    with sqlite3.connect(Ledger.ledger_path(env.store,sent[0][2].request_id)) as db: assert db.execute('SELECT receipt_json FROM single_turn').fetchone()[0] is not None
    with pytest.raises(m.ProgramDenied,match='PROGRAM_REVOKED'): open_().drive()
    assert len(sent)==1

def test_pin_crash_does_not_resend(env,monkeypatch):
    a,_,_,_,sent,open_=setup(env)
    from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnCognitionAuthority
    original=SingleTurnCognitionAuthority.record_verified
    def fail(*args,**kwargs): raise RuntimeError('crash before native receipt')
    monkeypatch.setattr(SingleTurnCognitionAuthority,'record_verified',fail)
    with pytest.raises(RuntimeError,match='CognitionPort failed'): open_().drive()
    monkeypatch.setattr(SingleTurnCognitionAuthority,'record_verified',original)
    assert open_().drive()['reason']=='recovery_required' and len(sent)==1
    with sqlite3.connect(a.path) as db: assert db.execute('SELECT count(*) FROM conversation_identity').fetchone()==(1,)

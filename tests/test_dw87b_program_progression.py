from dataclasses import replace
from uuid import uuid4
import sqlite3
import pytest
from test_dw87b_program_cognition_host import env
from tools import dw87b_program_cognition_host_v1 as m, dw87b_program_progression_v1 as r
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn, SingleTurnCognitionAuthority
from codexia_manual_agent.delegation_core import Delegation, DelegationAdmission, project_delegations
from codexia_manual_agent.role_core import project_role_runs
from codexia_manual_agent.work_core import WorkState


def setup(env, *, decisions=('reject','reject','approve'), budget=6, lost=False, invalid=False):
    stages=(r.Stage('0',on_approve='2',on_reject='1'),r.Stage('1'),r.Stage('2'))
    plan=r.Plan(m.sha('synthetic evidence'),'0',stages)
    scope=replace(env.scope,basis_digest=plan.digest,max_sends=budget)
    a=env.admit(scope); sent=[]; ts={}; ps={}
    class T:
        def __init__(self,k,raw): self.k,self.raw=k,raw
        def send_once(self,g,prompt):
            sent.append((self.k,g.request_id))
            if lost: raise RuntimeError('unknown send')
            return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),str(uuid4()),m.sha(prompt),m.sha(self.raw),self.raw,'stop')
    for stage in stages:
        k=stage.slot_id; i=int(k); p=env.ps[i]; ps[k]=p
        w=m.canonical(dict(evidence_sha256=p.scope.value['evidence_sha256'],assessment='tradeoff',findings=[dict(comparison_id='x',mean_direction='lower')],interpretation='synthetic',limitations='synthetic',next_hypothesis='synthetic'))
        if invalid and k=='0': w='{}'
        c=m.canonical(dict(evidence_sha256=p.scope.value['evidence_sha256'],worker_sha256=m.sha(w),decision=decisions[i],rationale='synthetic review'))
        ts[k]={role.binding_digest:T(k,raw) for role,raw in zip(p.roles,(w,c))}
    def open_(): return r.ProgramProgression(m.ProgramAuthority(env.store,scope),plan,providers=ps,transports=ts)
    return a,plan,ps,ts,sent,open_

@pytest.mark.parametrize('decision,branch,stop',[('reject','1','review_rejected_stop'),('approve','2','review_approved_stop')])
def test_conditional_branch(env,decision,branch,stop):
    a,_,_,_,sent,open_=setup(env,decisions=(decision,'reject','approve'))
    result=open_().drive()
    assert result['reason']==stop and [x['slot_id'] for x in result['path']]==['0',branch]
    assert [x[0] for x in sent]==['0','0',branch,branch]
    assert a.status()['allocated_sends']==a.status()['send_admissions']==4
    assert all(len(x['receipts'])==2 for x in result['path'])
    assert len(project_delegations(env.store.events(env.parent.work_id)))==2
    assert env.store.snapshot(env.parent.work_id).state is WorkState.ACTIVE
    assert not result['work_completion'] and not result['capability_authorized']
    before=a.status(); parent=env.store.events(env.parent.work_id)
    assert open_().drive()['path']==result['path'] and len(sent)==4 and a.status()==before and env.store.events(env.parent.work_id)==parent

def test_budget(env):
    a,_,_,_,sent,open_=setup(env,budget=2)
    result=open_().drive()
    assert result['reason']=='budget_exhausted' and result['next_slot']=='1' and len(sent)==2
    assert len(project_delegations(env.store.events(env.parent.work_id)))==1
    assert open_().drive()['reason']=='budget_exhausted' and len(sent)==2

def test_unknown(env):
    a,_,_,_,sent,open_=setup(env,lost=True)
    with pytest.raises(RuntimeError,match='CognitionPort failed after durable CognitionHandoff admission') as exc: open_().drive()
    assert str(exc.value.__cause__)=='unknown send'
    assert len(sent)==1 and open_().drive()['reason']=='recovery_required' and len(sent)==1
    assert len(project_delegations(env.store.events(env.parent.work_id)))==1

def test_invalid(env):
    a,_,_,_,sent,open_=setup(env,invalid=True)
    from tools.dw86_research_evidence_v1 import EvidenceError
    for _ in range(2):
        with pytest.raises(EvidenceError,match='SYNTHESIS_WORKER_FIELDS'): open_().drive()
    assert len(sent)==1 and len(project_delegations(env.store.events(env.parent.work_id)))==1

def test_tampered_receipt(env):
    a,_,_,_,sent,open_=setup(env,budget=2)
    result=open_().drive(); wid=result['path'][0]['work_id']; req=project_role_runs(env.store.events(wid))[1].request_id
    with sqlite3.connect(SingleTurnCognitionAuthority.ledger_path(env.store,req)) as db:
        db.execute('UPDATE single_turn SET receipt_digest=?',('0'*64,))
    with pytest.raises(RuntimeError,match='RECEIPT_INTEGRITY_FAILED'): open_().drive()
    assert len(sent)==2

def test_partial_child(env,monkeypatch):
    a,_,_,_,sent,open_=setup(env)
    def fail(*args,**kwargs): raise OSError('allocation interruption')
    with monkeypatch.context() as mp:
        mp.setattr(m.ProgramAuthority,'admit_child',fail)
        with pytest.raises(OSError,match='allocation interruption'): open_().drive()
    assert not sent and len(project_delegations(env.store.events(env.parent.work_id)))==1
    assert open_().drive()['reason']=='review_rejected_stop' and len(sent)==4
    assert len(project_delegations(env.store.events(env.parent.work_id)))==2

def test_plan_digest(env):
    a,plan,ps,ts,_,_=setup(env)
    altered=replace(plan,stages=(r.Stage('0',on_approve='1',on_reject='2'),r.Stage('1'),r.Stage('2')))
    with pytest.raises(m.ProgramDenied,match='PLAN_NOT_AUTHORIZED'): r.ProgramProgression(a,altered,providers=ps,transports=ts)

@pytest.mark.parametrize('stages',[(r.Stage('0',on_reject='0'),),(r.Stage('0'),r.Stage('1')),(r.Stage('0',on_reject='1',on_approve='1'),r.Stage('1')),(r.Stage('0',on_reject='missing'),)])
def test_invalid_graph(stages):
    with pytest.raises(m.ProgramDenied): r.Plan(m.sha('source'),'0',stages)

def test_unexpected_child(env):
    a,_,_,_,sent,open_=setup(env); env.child(0)
    with pytest.raises(m.ProgramDenied,match='PLAN_UNEXPECTED_CHILD'): open_().drive()
    assert not sent

def test_wrong_branch(env):
    a,_,_,_,sent,open_=setup(env); runner=open_(); did,wid=runner._ids('2')
    DelegationAdmission(env.store).admit(Delegation.create(parent=env.store.snapshot(env.parent.work_id),child_objective=env.slots[2].objective,delegation_id=did,child_work_id=wid))
    with pytest.raises(m.ProgramDenied,match='PLAN_UNREACHED_CHILD'): runner.drive()
    assert not sent

def test_revocation(env):
    a,_,_,_,sent,open_=setup(env); a.revoke()
    with pytest.raises(m.ProgramDenied,match='PROGRAM_REVOKED'): open_().drive()
    assert not sent and not project_delegations(env.store.events(env.parent.work_id))

def test_changed_provider(env):
    a,plan,ps,ts,sent,_=setup(env); ps['0']=ps['1']
    with pytest.raises(m.ProgramDenied,match='PLAN_PROVIDER_CHANGED'): r.ProgramProgression(a,plan,providers=ps,transports=ts)
    assert not sent

def test_step_bound_resume(env):
    a,_,_,_,sent,open_=setup(env)
    first=open_().drive(max_steps=8)
    assert first['reason']=='bound_exhausted' and first['steps_used']<=8
    result=open_().drive(max_steps=64)
    assert result['reason']=='review_rejected_stop' and len(sent)==4
    assert len(set(req for _,req in sent))==4


def test_program_turn_reservation_tamper(env):
    a,_,_,_,sent,open_=setup(env,budget=2)
    open_().drive()
    with sqlite3.connect(a.path) as db:
        db.execute('UPDATE turn SET send_admitted=0')
    with pytest.raises(m.ProgramDenied,match='PLAN_SEND_NOT_ADMITTED'): open_().drive()
    assert len(sent)==2


def test_expiry(env,monkeypatch):
    a,_,_,_,sent,open_=setup(env)
    monkeypatch.setattr(m.time,'time',lambda:a.scope.expires_unix+1)
    with pytest.raises(m.ProgramDenied,match='PROGRAM_EXPIRED'): open_().drive()
    assert not sent

from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
import time
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore, Work, WorkIngressBinding
from codexia_manual_agent.workflow_core import WorkflowAdmission, WorkflowRun
from codexia_manual_agent.pack_core import PackAdmission, PackWorkflowBinding
from codexia_manual_agent.delegation_core import Delegation, DelegationAdmission
from codexia_manual_agent.role_core import project_role_runs, project_cognition_handoffs
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn, SingleTurnCognitionAuthority
from tools import dw87b_program_cognition_host_v1 as m, dw86_research_synthesis_v1 as s

@pytest.fixture
def env(tmp_path):
    store=SqliteWorkStore(tmp_path/'work.sqlite3')
    parent=Work.create(objective='Synthetic program',ingress=WorkIngressBinding.create(source_namespace='standalone.api',source_id='test',payload_digest=m.sha('test')))
    store.create(parent)
    def provider(i):
        return s.SynthesisProvider(s.SynthesisScope(m.canonical(dict(source={'grant_revoked':True},evidence_sha256=m.sha(str(i)),validator_id='test',comparisons={'x':{'mean_direction':'lower'}},required_ids=['x'],expected_assessment='tradeoff',limitations=['synthetic'],aggregation='test',protocol={}))))
    ps=[provider(i) for i in range(3)]
    slots=tuple(m.ChildSlot(str(i),'Synthesis '+str(i),p.pack.binding_digest,p.binding.binding_digest,tuple(m.TurnSlot(r.binding_digest,'chat-'+str(i)+'-'+str(j),'parent-'+str(i)+'-'+str(j)) for j,r in enumerate(p.roles))) for i,p in enumerate(ps))
    scope=m.CognitionProgram(parent.work_id,parent.work_digest,str(store.path.resolve()),m.sha('synthetic basis'),int(time.time())+600,4,slots)
    def child(i,owned=True,objective=None):
        p=ps[i]; rel=Delegation.create(parent=store.snapshot(parent.work_id),child_objective=objective or slots[i].objective)
        if owned: DelegationAdmission(store).admit(rel)
        else: store.create(rel.child_work)
        wid=rel.child_work.work_id
        run=WorkflowAdmission(store).admit_start(WorkflowRun.create(snapshot=store.snapshot(wid),binding=p.binding))
        PackAdmission(store).admit_workflow_binding(PackWorkflowBinding.create(workflow=run,snapshot=store.snapshot(wid),pack=p.pack))
        return wid
    def admit(sc=scope): return m.ProgramAuthority.admit(store,sc,approved_digest=sc.digest)
    def host(auth,i,wid,*,lost=False,invalid=False,after=None):
        p=ps[i]; sends=[]
        worker=m.canonical(dict(evidence_sha256=p.scope.value['evidence_sha256'],assessment='tradeoff',findings=[dict(comparison_id='x',mean_direction='lower')],interpretation='synthetic',limitations='synthetic',next_hypothesis='synthetic'))
        if invalid: worker='{}'
        review=m.canonical(dict(evidence_sha256=p.scope.value['evidence_sha256'],worker_sha256=m.sha(worker),decision='reject',rationale='synthetic review'))
        class T:
            def __init__(self,raw): self.raw=raw
            def send_once(self,g,prompt):
                sends.append(g)
                if after: after()
                if lost: raise RuntimeError('unknown send')
                return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),str(uuid4()),m.sha(prompt),m.sha(self.raw),self.raw,'stop')
        h=m.ProgramCognitionHost(auth,str(i),wid,p,s.SynthesisContext(store,wid,p),transports={r.binding_digest:T(raw) for r,raw in zip(p.roles,(worker,review))})
        return h,sends
    return SimpleNamespace(store=store,parent=parent,ps=ps,slots=slots,scope=scope,child=child,admit=admit,host=host)

def test_two_real_packs_share_budget(env):
    a=env.admit(); w=[env.child(i) for i in range(3)]
    for i in range(2):
        a.admit_child(str(i),w[i],env.ps[i]); h,sends=env.host(a,i,w[i]); assert h.drive(max_steps=64)['reason']=='quiescent'; assert len(sends)==2
        assert s.reviewed_result(env.store,w[i],env.ps[i])['review_approved'] is False
        assert not project_capability_needs(env.store.events(w[i])); before=env.store.events(w[i]); assert h.drive(max_steps=64)['reason']=='quiescent' and env.store.events(w[i])==before and len(sends)==2
    assert a.status()['allocated_sends']==a.status()['send_admissions']==4
    with pytest.raises(m.ProgramDenied,match='BUDGET_EXHAUSTED'): a.admit_child('2',w[2],env.ps[2])

def test_unallocated_host_denied(env):
    a=env.admit(); h,sends=env.host(a,0,env.child(0))
    with pytest.raises(m.ProgramDenied,match='ALLOCATION_CHANGED'): h.drive(max_steps=64)
    assert not sends

def test_wrong_parent(env):
    a=env.admit()
    with pytest.raises(m.ProgramDenied,match='NOT_OWNED'): a.admit_child('0',env.child(0,False),env.ps[0])

def test_wrong_pack(env):
    a=env.admit()
    with pytest.raises(m.ProgramDenied,match='PACK_CHANGED'): a.admit_child('0',env.child(0),env.ps[1])

def test_wrong_objective(env):
    a=env.admit()
    with pytest.raises(m.ProgramDenied,match='CHILD_CHANGED'): a.admit_child('0',env.child(0,objective='different'),env.ps[0])

def test_duplicate_slot(env):
    a=env.admit(); w=env.child(0); a.admit_child('0',w,env.ps[0])
    with pytest.raises(m.ProgramDenied,match='ALREADY_RESERVED'): a.admit_child('0',env.child(0),env.ps[0])

def test_exact_approval(env):
    with pytest.raises(m.ProgramDenied,match='APPROVAL'): m.ProgramAuthority.admit(env.store,env.scope,approved_digest='0'*64)

def test_regrant_denied(env):
    env.admit()
    with pytest.raises(FileExistsError): env.admit(replace(env.scope,max_sends=6))

def test_reopen_and_revoke(env):
    a=env.admit(); w=env.child(0); a.admit_child('0',w,env.ps[0]); a.revoke(); b=m.ProgramAuthority(SqliteWorkStore(env.store.path),env.scope); assert b.status()['revoked']
    h,sends=env.host(b,0,w)
    with pytest.raises(m.ProgramDenied,match='REVOKED'): h.drive(max_steps=64)
    assert not sends

def test_expiry(env,monkeypatch):
    a=env.admit(); w=env.child(0); a.admit_child('0',w,env.ps[0]); monkeypatch.setattr(time,'time',lambda:env.scope.expires_unix+1)
    h,sends=env.host(a,0,w)
    with pytest.raises(m.ProgramDenied,match='EXPIRED'): h.drive(max_steps=64)
    assert not sends

def test_unknown_send_not_replayed(env):
    a=env.admit(); w=env.child(0); a.admit_child('0',w,env.ps[0]); h,sends=env.host(a,0,w,lost=True)
    with pytest.raises(RuntimeError): h.drive(max_steps=64)
    assert len(sends)==1 and a.status()['send_admissions']==1
    h2,sends2=env.host(m.ProgramAuthority(env.store,env.scope),0,w)
    assert h2.drive(max_steps=64)['reason']=='recovery_required' and not sends2

def test_revoke_during_inflight_receipt_preserved(env):
    a=env.admit(); w=env.child(0); a.admit_child('0',w,env.ps[0]); h,sends=env.host(a,0,w,after=a.revoke)
    with pytest.raises(m.ProgramDenied,match='REVOKED'): h.drive(max_steps=64)
    assert len(sends)==1 and len(project_role_runs(env.store.events(w)))==1
    assert project_role_runs(env.store.events(w))[0].state.value=='completed' and a.status()['revoked']

def test_revoke_before_send(env,monkeypatch):
    a=env.admit(); w=env.child(0); a.admit_child('0',w,env.ps[0]); h,sends=env.host(a,0,w)
    original=SingleTurnCognitionAuthority.assert_reserved
    def check(self,*args): original(self,*args); a.revoke()
    monkeypatch.setattr(SingleTurnCognitionAuthority,'assert_reserved',check)
    with pytest.raises(RuntimeError): h.drive(max_steps=64)
    assert not sends and a.status()['send_admissions']==0 and a.status()['allocated_sends']==2

def test_reservation_crash_no_new_turn(env,monkeypatch):
    a=env.admit(); w=env.child(0); a.admit_child('0',w,env.ps[0]); h,sends=env.host(a,0,w)
    def crash(*args,**kw): raise OSError('before native ledger')
    monkeypatch.setattr(SingleTurnCognitionAuthority,'admit',crash)
    with pytest.raises(OSError): h.drive(max_steps=64)
    with pytest.raises(m.ProgramDenied,match='ALREADY_RESERVED_NO_REPLAY'): h.drive(max_steps=64)
    assert not sends and len(a.status()['turns'])==1

def test_invalid_worker_no_controller(env):
    a=env.admit(); w=env.child(0); a.admit_child('0',w,env.ps[0]); h,sends=env.host(a,0,w,invalid=True)
    from tools.dw86_research_evidence_v1 import EvidenceError
    with pytest.raises(EvidenceError,match='SYNTHESIS_WORKER_FIELDS'): h.drive(max_steps=64)
    assert len(sends)==1 and a.status()['send_admissions']==1

def test_concurrent_last_allocation(env):
    a=env.admit(replace(env.scope,max_sends=2)); w=[env.child(i) for i in range(2)]
    def go(i):
        try: a.admit_child(str(i),w[i],env.ps[i]); return 'ok'
        except m.ProgramDenied as e:return str(e)
    with ThreadPoolExecutor(2) as pool: result=list(pool.map(go,range(2)))
    assert sorted(result)==['PROGRAM_BUDGET_EXHAUSTED','ok']

def test_anchor_reuse_denied(env):
    slot=replace(env.slots[1],turns=env.slots[0].turns)
    with pytest.raises(m.ProgramDenied,match='REUSED_CONVERSATION_ANCHOR'): replace(env.scope,slots=(env.slots[0],slot))

def test_capability_pack_denied(env):
    from tools import dw84_delegated_probe_pack_v1 as p
    from test_dw83c_workflow_dispatch import PARAMS
    provider=p.ProbeProvider(p.ProbeScope(p.canonical([PARAMS]),'result',max_observations=3))
    slot=m.ChildSlot('probe','probe',provider.pack.binding_digest,provider.binding.binding_digest,tuple(m.TurnSlot(r.binding_digest,'chat-'+str(i),'parent-'+str(i)) for i,r in enumerate(provider.roles)))
    a=env.admit(replace(env.scope,slots=(slot,)))
    rel=Delegation.create(parent=env.store.snapshot(env.parent.work_id),child_objective='probe'); DelegationAdmission(env.store).admit(rel); wid=rel.child_work.work_id
    run=WorkflowAdmission(env.store).admit_start(WorkflowRun.create(snapshot=env.store.snapshot(wid),binding=provider.binding)); PackAdmission(env.store).admit_workflow_binding(PackWorkflowBinding.create(workflow=run,snapshot=env.store.snapshot(wid),pack=provider.pack))
    with pytest.raises(m.ProgramDenied,match='CAPABILITY_PACK_DENIED'): a.admit_child('probe',wid,provider)

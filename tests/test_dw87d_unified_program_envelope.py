from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
import json,time
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore,Work,WorkIngressBinding
from codexia_manual_agent.delegation_core import Delegation,DelegationAdmission
from codexia_manual_agent.workflow_core import WorkflowAdmission,WorkflowRun
from codexia_manual_agent.pack_core import PackAdmission,PackWorkflowBinding
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
from tools import dw87d_unified_program_envelope_v1 as m
from tools import dw87b_program_cognition_host_v1 as c,dw87b_program_conversation_v1 as v,dw87b_program_continuation_v1 as cont,dw87b_program_progression_v1 as prog,dw86_research_synthesis_v1 as syn,dw87d_program_effect_authority_v1 as e,dw84_unified_research_v1 as u
import test_dw84_unified_research as fixture
import test_dw83b_github_publication as publication
import test_dw83b_github_repair as repair

@pytest.fixture
def env(tmp_path,monkeypatch):
    for mod in (fixture,publication,repair): monkeypatch.setattr(mod,'REPO','owner/test')
    path=tmp_path/'fake'; path.mkdir()
    f=fixture.setup.__wrapped__(path,monkeypatch,SimpleNamespace(param=True))
    store=SqliteWorkStore(tmp_path/'mixed.sqlite3')
    root=Work.create(objective='Synthetic mixed program',ingress=WorkIngressBinding.create(source_namespace='standalone.api',source_id='mixed',payload_digest=c.sha('test'))); store.create(root)
    def child(parent,objective):
        link=Delegation.create(parent=store.snapshot(parent),child_objective=objective); DelegationAdmission(store).admit(link); return link.child_work
    cp=child(root.work_id,'Cognition subprogram'); ep=child(root.work_id,'Effects subprogram'); w=child(ep.work_id,'Effect child'); p=f.provider
    run=WorkflowAdmission(store).admit_start(WorkflowRun.create(snapshot=store.snapshot(w.work_id),binding=p.binding)); PackAdmission(store).admit_workflow_binding(PackWorkflowBinding.create(workflow=run,snapshot=store.snapshot(w.work_id),pack=p.pack))
    now=int(time.time()); g=u.UnifiedGrant.for_work(store,w.work_id,p,worker_conversation=str(uuid4()),worker_parent=str(uuid4()),controller_conversation=str(uuid4()),controller_parent=str(uuid4()),max_observations=8,expires_unix=now+600)
    effects=e.EffectEnvelope(ep.work_id,ep.work_digest,str(store.path.resolve()),p.pack.binding_digest,now+600,1,2,8,8,2,1,1,(g,),c.sha('fixture only'))
    base=syn.SynthesisScope(c.canonical(dict(source={'grant_revoked':True},evidence_sha256=c.sha('base'),validator_id='test',comparisons={'x':{'mean_direction':'lower'}},required_ids=['x'],expected_assessment='tradeoff',limitations=['synthetic'],aggregation='test',protocol={})))
    plan=cont.Plan(cont.evidence_digest(base),'a',(prog.Stage('a',on_approve='b'),prog.Stage('b')))
    providers={k:cont.Provider(base,plan,k) for k in ('a','b')}
    slots=tuple(c.ChildSlot(k,'Cognition '+k,q.pack.binding_digest,q.binding.binding_digest,tuple(c.TurnSlot(b.binding_digest,'chat-'+str(i),'initial-'+str(i) if k=='a' else v.marker(k)) for i,b in enumerate(q.roles))) for k,q in providers.items())
    cognition=c.CognitionProgram(cp.work_id,cp.work_digest,str(store.path.resolve()),v.basis(plan),now+600,4,slots)
    scope=m.Envelope(root.work_id,root.work_digest,now+600,12,cognition,effects)
    sent=[]
    class T:
        def __init__(self,k,role): self.k,self.role=k,role
        def send_once(self,grant,prompt):
            x=json.loads(json.loads(prompt)['context']); sent.append((self.k,self.role,grant,x))
            val=dict(evidence_sha256=x['evidence']['evidence_sha256'],continuation_sha256=x['continuation_sha256'])
            if self.role==cont.WORKER: val.update(assessment='tradeoff',findings=[dict(comparison_id='x',mean_direction='lower')],interpretation='fixture',limitations='synthetic',next_hypothesis='test')
            else: val.update(worker_sha256=c.sha(x['worker_output']),decision='approve',rationale='fixture')
            raw=c.canonical(val); return VerifiedTurn(grant.conversation_id,grant.parent_message_id,str(uuid4()),str(uuid4()),c.sha(prompt),c.sha(raw),raw,'stop')
    ts={k:{b.binding_digest:T(k,b.role_id) for b in q.roles} for k,q in providers.items()}
    def admit(s=scope): return m.Authority.admit(store,s,approved_digest=s.digest,plan=plan,base=base)
    def program(a): return a.cognition_program(plan,base=base,transports=ts)
    return SimpleNamespace(store=store,root=root,cp=cp,ep=ep,scope=scope,plan=plan,base=base,f=f,g=g,p=p,sent=sent,ts=ts,admit=admit,program=program,child=child)

def test_exact_digest_and_no_regrant(env):
    with pytest.raises(e.ProgramStop,match='EXACT_APPROVAL'): m.Authority.admit(env.store,env.scope,approved_digest='0'*64,plan=env.plan,base=env.base)
    a=env.admit(); assert a.status()['state']=='ready' and a.status()['partitioned_model_sends']==12
    with pytest.raises(e.ProgramStop,match='SUBLEDGER_ALREADY_EXISTS'): env.admit()
    assert not env.f.sends and not env.sent

@pytest.mark.parametrize('change,code',[('budget','MODEL_BUDGET'),('expiry','EXPIRY'),('root','ROOT_SCOPE'),('chat','CHAT_OVERLAP')])
def test_scope_limits(env,change,code):
    s=env.scope
    with pytest.raises(e.ProgramStop,match=code):
        if change=='budget': replace(s,max_model_sends=11)
        elif change=='expiry': replace(s,expires_unix=s.expires_unix-1)
        elif change=='root': replace(s,root_id=s.cognition.parent_id)
        else:
            old=s.cognition.slots[0]; t=replace(old.turns[0],conversation=env.g.worker_conversation)
            replace(s,cognition=replace(s.cognition,slots=(replace(old,turns=(t,old.turns[1])),s.cognition.slots[1])))

def test_unowned_subprogram_denied(env):
    foreign=env.child(env.root.work_id,'unexpected child')
    with pytest.raises(e.ProgramStop,match='OWNERSHIP_CHANGED'): env.admit()
    assert not m.Authority.ledger_path(env.store,env.scope).exists()

def test_preexisting_subgrant_denied(env):
    e.EffectAuthority.admit(env.store,env.scope.effects,approved_digest=env.scope.effects.digest).revoke()
    with pytest.raises(e.ProgramStop,match='SUBLEDGER_ALREADY_EXISTS'): env.admit()

def test_partial_initialization_stops(env,monkeypatch):
    def fail(*args,**kwargs): raise OSError('injected crash')
    monkeypatch.setattr(e.EffectAuthority,'admit',fail)
    with pytest.raises(OSError): env.admit()
    a=m.Authority(env.store,env.scope); assert a.status()['state']=='initializing'
    for branch in ('effects','cognition'):
        with pytest.raises(e.ProgramStop,match='INITIALIZING'): a.check(branch)
    with pytest.raises(e.ProgramStop,match='SUBLEDGER_ALREADY_EXISTS'): env.admit()
    assert a.revoke()=={'cognition':'revoked','effects':'absent'}

def test_revoke_persists_and_denies_existing_routes(env):
    a=env.admit(); b=a.effect_child(env.p,env.g,admit=True); program=env.program(a)
    assert a.revoke()=={'cognition':'revoked','effects':'revoked'}
    opened=m.Authority(SqliteWorkStore(env.store.path),env.scope); assert opened.status()['state']=='revoked'
    with pytest.raises(RuntimeError): b._gate()
    with pytest.raises(RuntimeError): program.drive()
    assert not env.sent and not env.f.sends

def test_master_revoke_precedes_cleanup(env,monkeypatch):
    a=env.admit(); b=a.effect_child(env.p,env.g,admit=True); program=env.program(a)
    def fail(*args): raise OSError('cleanup unavailable')
    monkeypatch.setattr(v.Authority,'revoke',fail)
    with pytest.raises(OSError): a.revoke()
    assert a.status()['state']=='revoked' and not b.program.status()['revoked']
    with pytest.raises(e.ProgramStop,match='ENVELOPE_REVOKED'): b._gate()
    with pytest.raises(RuntimeError): program.drive()
    assert not env.sent and not env.f.sends

def test_master_gate_before_effect_send(env,monkeypatch):
    a=env.admit(); b=a.effect_child(env.p,env.g,admit=True)
    original=u.UnifiedAuthority._check
    def check(self,*args):
        original(self,*args)
        with a._tx() as db: db.execute("UPDATE envelope SET state='revoked'")
    monkeypatch.setattr(u.UnifiedAuthority,'_check',check)
    with pytest.raises(RuntimeError): env.f.drive(b)
    assert not env.f.sends

def test_expiry_and_root_mutation(env,monkeypatch):
    a=env.admit(); env.child(env.root.work_id,'unexpected')
    with pytest.raises(e.ProgramStop,match='OWNERSHIP_CHANGED'): a.check('cognition')
    # Expiry with clean root is covered separately.

def test_expiry(env,monkeypatch):
    a=env.admit(); b=a.effect_child(env.p,env.g,admit=True)
    monkeypatch.setattr(time,'time',lambda:env.scope.expires_unix+1)
    with pytest.raises(e.ProgramStop,match='EXPIRED'): a.check('cognition')
    with pytest.raises(RuntimeError,match='EXPIRED'): b._gate()

def test_full_both_branches_one_approval(env):
    a=env.admit(); out=env.program(a).drive(); assert out['reason']=='review_approved_stop' and len(env.sent)==4
    assert env.sent[2][2].parent_message_id==out['path'][0]['receipts'][0]['assistant_message_id']
    b=a.effect_child(env.p,env.g,admit=True); assert env.f.drive(b)['reason']=='quiescent'
    assert len(env.f.sends)==8 and [x.posts for x in env.f.dispatches]==[1,1]
    a.close_effects(); evidence=a.effect_evidence(env.p,env.g); assert len(evidence['reports'])==2 and evidence['execution_authorized'] is False
    assert a.status()['state']=='ready'; reopened=m.Authority(env.store,env.scope); assert env.program(reopened).drive()['path']==out['path'] and len(env.sent)==4
    assert reopened.revoke()=={'cognition':'revoked','effects':'revoked'}
    assert reopened.effect_evidence(env.p,env.g)==evidence and len(env.f.sends)==8

def test_master_gate_before_cognition_send(env,monkeypatch):
    a=env.admit(); program=env.program(a)
    original=v.Authority._admit_send
    def gate(self,*args):
        original(self,*args)
        # Model a crash after master revoke but before subordinate cleanup.
        with a._tx() as db: db.execute("UPDATE envelope SET state='revoked'")
    monkeypatch.setattr(v.Authority,'_admit_send',gate)
    with pytest.raises(RuntimeError): program.drive()
    assert not env.sent and program.a.status()['send_admissions']==1
    with pytest.raises(e.ProgramStop,match='ENVELOPE_REVOKED'): program.drive()
    assert not env.sent

def test_preexisting_native_effect_grant_denied(env):
    u.UnifiedAuthority.admit(env.store,env.p,env.g,approved_digest=env.g.digest)
    with pytest.raises(e.ProgramStop,match='NATIVE_GRANT_ALREADY_EXISTS'): env.admit()

def test_cognition_parent_not_fresh(env):
    env.child(env.cp.work_id,'old child')
    with pytest.raises(e.ProgramStop,match='COGNITION_NOT_FRESH'): env.admit()

def test_parallel_approval_only_one(env):
    def attempt(_):
        try: env.admit(); return 'admitted'
        except (e.ProgramStop,FileExistsError): return 'denied'
    with ThreadPoolExecutor(max_workers=2) as pool: out=list(pool.map(attempt,(0,1)))
    assert sorted(out)==['admitted','denied']

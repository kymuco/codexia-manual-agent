from dataclasses import replace
from uuid import uuid4
from inspect import getclosurevars
import json
import pytest
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
from tools import dw87d_mixed_runtime_v1 as m
from tools import dw87b_program_cognition_host_v1 as c
from tools import dw87b_program_conversation_v1 as v
from tools import dw87b_program_continuation_v1 as cont
from tools import dw87d_program_effect_authority_v1 as e
from test_dw87d_unified_program_envelope import env

@pytest.fixture
def mixed(env):
    post=env.child(env.root.work_id,'Post-effect synthesis subprogram')
    scope=m.Scope(env.scope,post.work_id,post.work_digest,tuple((str(uuid4()),str(uuid4())) for _ in range(2)),14)
    post_sent=[]
    class T:
        def __init__(self,role): self.role=role
        def send_once(self,g,prompt):
            x=json.loads(json.loads(prompt)['context']); post_sent.append(x)
            evidence=x['evidence']; val=dict(evidence_sha256=evidence['evidence_sha256'],continuation_sha256=x['continuation_sha256'])
            if self.role==cont.WORKER:
                val.update(assessment=evidence['expected_assessment'],findings=[dict(comparison_id=k,mean_direction=evidence['comparisons'][k]['mean_direction']) for k in evidence['required_ids']],interpretation='Fixture direction only',limitations='Not scientific evidence',next_hypothesis='No further execution')
            else: val.update(worker_sha256=c.sha(x['worker_output']),decision='approve',rationale='Fixture consistency only')
            raw=c.canonical(val); return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),str(uuid4()),c.sha(prompt),c.sha(raw),raw,'stop')
    # Role binding is independent of the dynamic synthesis material.
    provider=cont.Provider(env.base,env.plan,env.plan.entry)
    ts={b.binding_digest:T(b.role_id) for b in provider.roles}
    apis=getclosurevars(env.f.drive).nonlocals['apis']
    def make(s=scope,pre=env.ts,post_ts=ts):
        return m.Runtime(env.store,s,plan=env.plan,base=env.base,provider=env.p,pre_transports=pre,effect_transports=env.f.ts,apis=apis,post_transports=post_ts)
    return env,scope,make,post_sent

def test_full_mixed(mixed):
    env,scope,make,sent=mixed; r=make(); r.admit(scope.digest); out=r.run()
    assert out['reason']=='post_review_approved_stop',out.get('error')
    assert len(env.sent)==4 and len(env.f.sends)==8 and len(sent)==2
    assert [x.posts for x in env.f.dispatches]==[1,1]
    evidence=out['results']['effect_evidence']; material=sent[0]['evidence']; assert material['source']['bridge']==evidence
    assert material['source']['pre_review']==out['results']['pre']['path'][-1]
    assert material['comparisons']['fixture/second/measurement/first']['first']==18
    assert material['comparisons']['fixture/second/measurement/first']['second']==19
    assert out['results']['post']['path'][0]['proposal']['findings'][0]['mean_direction']=='higher'
    assert r.status()['phase']=='revoked' and r.status()['post_scope_digest']
    assert make().run()==out and len(sent)==2 and len(env.f.sends)==8 and len(env.sent)==4
    assert v.Authority(env.store,scope.initial.cognition).status()['revoked']
    assert e.EffectAuthority(env.store,scope.initial.effects).status()['revoked']
    with r._tx() as db: row=r._load(db)
    assert v.Authority(env.store,r._post_scope(row[3])).status()['revoked']

def test_reject_no_effect(mixed):
    env,scope,make,sent=mixed
    class Reject:
        def __init__(self,t): self.t=t
        def send_once(self,g,prompt):
            t=self.t.send_once(g,prompt); value=json.loads(t.response_text); value['decision']='reject'; raw=c.canonical(value)
            return replace(t,response_text=raw,response_sha256=c.sha(raw))
    ts={k:{d:Reject(t) if t.role==cont.CONTROLLER else t for d,t in z.items()} for k,z in env.ts.items()}
    r=make(pre=ts); r.admit(scope.digest); out=r.run()
    assert out['reason']=='pre_not_approved_stop',out.get('error')
    assert len(env.sent)==2 and not env.f.sends and not sent
    assert not e.EffectAuthority(env.store,scope.initial.effects).status()['allocations']

def test_invalid_approval_and_budget(mixed):
    env,scope,make,sent=mixed
    with pytest.raises(e.ProgramStop,match='MODEL_BUDGET'): replace(scope,max_model_sends=13)
    with pytest.raises(e.ProgramStop,match='CHAT_OVERLAP'): replace(scope,post_chats=((scope.initial.cognition.slots[0].turns[0].conversation,'initial'),scope.post_chats[1]))
    r=make()
    with pytest.raises(e.ProgramStop,match='EXACT_APPROVAL'): r.admit('0'*64)
    assert not r.path.exists()
    r.admit(scope.digest)
    with pytest.raises(e.ProgramStop,match='PRIOR_AUTHORITY'): make().admit(scope.digest)

def test_interrupted_no_replay(mixed):
    env,scope,make,sent=mixed; r=make(); r.admit(scope.digest); r._advance('ready','pre')
    out=make().run(); assert out['reason']=='interrupted_or_uninitialized_no_replay' and out['master_revoked']
    assert make().run()==out and not env.sent and not env.f.sends and not sent

def test_wrong_phase_and_tampered_stop(mixed):
    env,scope,make,sent=mixed; r=make(); r.admit(scope.digest)
    with pytest.raises(e.ProgramStop,match='PHASE_DENIED'): r._gate('effect')
    r._advance('ready','pre'); r.run()
    with r._tx() as db: db.execute("UPDATE mixed SET stop='{}'")
    with pytest.raises(e.ProgramStop,match='STOP_DIGEST'): make().run()

def test_missing_reports_no_post(mixed):
    env,scope,make,sent=mixed; env.f.mode.first='success'; env.f.mode.choices=[0,None]
    r=make(); r.admit(scope.digest); out=r.run()
    assert out['reason']=='recovery_required_no_replay' and out['error']['code']=='MIXED_TWO_MATCHED_REPORTS_REQUIRED',out
    assert len(env.f.dispatches)==1 and not sent and r.status()['phase']=='revoked'

def test_operator_revoke_closes_derivative_admission(mixed):
    env,scope,make,sent=mixed; r=make(); r.admit(scope.digest); r._advance('ready','pre'); out=r.revoke()
    assert out['reason']=='operator_revoked' and out['master_revoked']
    with pytest.raises(e.ProgramStop,match='PHASE_DENIED'): r._local_admission('pre',lambda:pytest.fail('admission after revoke'))
    assert make().run()==out and not env.sent and not env.f.sends and not sent

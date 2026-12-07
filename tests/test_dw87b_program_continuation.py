from dataclasses import replace
from uuid import uuid4
import json
import sqlite3
import pytest
from test_dw87b_program_cognition_host import env
from tools import dw87b_program_cognition_host_v1 as m, dw87b_program_progression_v1 as r, dw87b_program_continuation_v1 as c
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn, SingleTurnCognitionAuthority
from codexia_manual_agent.delegation_core import project_delegations
from codexia_manual_agent.role_core import project_role_runs


def setup(env,*,decision='reject',budget=4,bad_echo=False,lost=False,invalid=False,linear=False):
    base=env.ps[0].scope
    stages=(r.Stage('0',on_reject='1'),r.Stage('1',on_reject='2'),r.Stage('2')) if linear else (r.Stage('0',on_approve='2',on_reject='1'),r.Stage('1'),r.Stage('2'))
    plan=c.Plan(c.evidence_digest(base),'0',stages)
    ps={k:c.Provider(base,plan,k) for k in ('0','1','2')}
    slots=tuple(replace(sl,pack_digest=ps[sl.slot_id].pack.binding_digest,workflow_digest=ps[sl.slot_id].binding.binding_digest,turns=tuple(replace(t,role_digest=b.binding_digest) for t,b in zip(sl.turns,ps[sl.slot_id].roles))) for sl in env.slots)
    scope=replace(env.scope,basis_digest=plan.digest,slots=slots,max_sends=budget)
    a=env.admit(scope); sent=[]; ts={}; prior_workers={}
    class T:
        def __init__(self,k,role): self.k,self.role=k,role
        def send_once(self,g,prompt):
            x=json.loads(json.loads(prompt)['context']); sent.append((self.k,self.role,x,g))
            if lost and self.k=='0': raise RuntimeError('unknown send')
            e=x['evidence']['evidence_sha256']; d=x['continuation_sha256']
            if self.role==c.WORKER:
                v=dict(evidence_sha256=e,continuation_sha256=d,assessment='tradeoff',findings=[dict(comparison_id='x',mean_direction='lower')],interpretation='new observed proposal '+str(len(sent)),limitations='synthetic',next_hypothesis='test hypothesis')
                if bad_echo and self.k!='0': v['continuation_sha256']='0'*64
                if invalid: v['findings']=[]
                raw=m.canonical(v); prior_workers[self.k]=raw
            else:
                assert x['worker_output']==prior_workers[self.k]
                raw=m.canonical(dict(evidence_sha256=e,continuation_sha256=d,worker_sha256=m.sha(x['worker_output']),decision=decision if self.k=='0' else 'reject',rationale='actual criticism '+str(len(sent))+' — do not expand authority'))
            return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),str(uuid4()),m.sha(prompt),m.sha(raw),raw,'stop')
    for k,p in ps.items(): ts[k]={b.binding_digest:T(k,b.role_id) for b in p.roles}
    def open_(): return c.ProgramContinuation(m.ProgramAuthority(env.store,scope),plan,scope=base,transports=ts)
    return a,plan,base,ps,ts,sent,open_

@pytest.mark.parametrize('decision,branch,mode',[('approve','2','followup'),('reject','1','revise')])
def test_exact_context_continuation(env,decision,branch,mode):
    a,plan,base,ps,ts,sent,open_=setup(env,decision=decision)
    result=open_().drive()
    assert result['reason']=='review_rejected_stop'
    first,second=result['path']; assert first['decision']==decision
    assert [x[0] for x in sent]==['0','0',branch,branch]
    for k,role,context,g in sent[2:]:
        assert context['continuation']['prior']==first
        assert context['continuation']['mode']==mode
        assert context['continuation_sha256']==second['continuation_sha256']
        assert context['evidence']==base.value
        assert m.sha(m.canonical(context['continuation']))==context['continuation_sha256']
        assert m.sha(m.canonical(context))==second['receipts'][0 if role==c.WORKER else 1]['context_sha256']
        assert g.prompt_sha256==second['receipts'][0 if role==c.WORKER else 1]['prompt_sha256']
    assert second['proposal']['continuation_sha256']==second['review']['continuation_sha256']
    assert a.status()['send_admissions']==4 and a.status()['allocated_sends']==4
    assert len(project_delegations(env.store.events(env.parent.work_id)))==2
    assert not result['capability_authorized'] and not result['work_completion']
    before=a.status(); events=env.store.events(env.parent.work_id)
    assert open_().drive()['path']==result['path'] and len(sent)==4
    assert a.status()==before and env.store.events(env.parent.work_id)==events


def test_resume_reconstructs_context(env):
    a,_,_,_,_,sent,open_=setup(env)
    first=open_().drive(max_steps=8)
    assert first['reason']=='bound_exhausted'
    result=open_().drive()
    assert len(sent)==4 and result['path'][0]==sent[2][2]['continuation']['prior']
    assert len({g.request_id for _,_,_,g in sent})==4


def test_tampered_predecessor_receipt_blocks_descendant(env):
    a,_,_,_,_,sent,open_=setup(env)
    first=open_().drive(max_steps=8)
    # Depending on the native step count, the entry review is available only
    # after a further bounded call. Eight steps admit at most the first pair.
    assert len(sent)==2
    wid=open_()._ids('0')[1]; req=project_role_runs(env.store.events(wid))[1].request_id
    with sqlite3.connect(SingleTurnCognitionAuthority.ledger_path(env.store,req)) as db:
        db.execute('UPDATE single_turn SET receipt_digest=?',('0'*64,))
    with pytest.raises(RuntimeError,match='RECEIPT_INTEGRITY_FAILED'): open_().drive()
    assert len(sent)==2 and len(project_delegations(env.store.events(env.parent.work_id)))==1


def test_wrong_echo_never_creates_review(env):
    a,_,_,_,_,sent,open_=setup(env,bad_echo=True)
    with pytest.raises(m.ProgramDenied,match='CONTINUATION_RESPONSE_BINDING'): open_().drive()
    assert len(sent)==3 and sent[-1][:2]==('1',c.WORKER)
    with pytest.raises(m.ProgramDenied,match='CONTINUATION_RESPONSE_BINDING'): open_().drive()
    assert len(sent)==3


def test_budget_stops_before_second_child(env):
    a,_,_,_,_,sent,open_=setup(env,budget=2)
    out=open_().drive(); assert out['reason']=='budget_exhausted' and out['next_slot']=='1'
    assert len(sent)==2 and len(project_delegations(env.store.events(env.parent.work_id)))==1


def test_unknown_send_not_replayed(env):
    a,_,_,_,_,sent,open_=setup(env,lost=True)
    with pytest.raises(RuntimeError,match='CognitionPort failed'): open_().drive()
    assert open_().drive()['reason']=='recovery_required' and len(sent)==1


def test_invalid_response_not_reject(env):
    from tools.dw86_research_evidence_v1 import EvidenceError
    a,_,_,_,_,sent,open_=setup(env,invalid=True)
    with pytest.raises(EvidenceError,match='SYNTHESIS_FINDINGS'): open_().drive()
    assert len(sent)==1 and len(project_delegations(env.store.events(env.parent.work_id)))==1


def test_pack_stable_across_binding(env):
    a,_,_,ps,_,sent,open_=setup(env)
    first=open_().drive()['path'][0]
    bound=ps['1'].bound(first)
    assert bound.pack==ps['1'].pack and bound.binding==ps['1'].binding
    assert bound.material()['prior']==first
    with pytest.raises(m.ProgramDenied,match='CONTINUATION_EDGE_CHANGED'): ps['2'].bound(first)
    with pytest.raises(m.ProgramDenied,match='CONTINUATION_PRIOR_DIGEST'): ps['1'].bound({**first,'worker_raw':'changed'})


def test_unbound_context_denied(env):
    _,_,_,ps,_,sent,_=setup(env)
    with pytest.raises(m.ProgramDenied,match='CONTINUATION_UNBOUND'): ps['1'].material()
    with pytest.raises(m.ProgramDenied,match='CONTINUATION_PREDECESSOR_REQUIRED'): ps['1'].bound(None)
    assert not sent


def test_changed_base_denied(env):
    a,plan,_,_,ts,sent,_=setup(env)
    with pytest.raises(m.ProgramDenied,match='CONTINUATION_BASE_CHANGED'): c.ProgramContinuation(a,plan,scope=env.ps[1].scope,transports=ts)
    assert not sent


def test_changed_tree_denied(env):
    a,plan,base,_,ts,sent,_=setup(env)
    changed=replace(plan,stages=(r.Stage('0',on_approve='1',on_reject='2'),r.Stage('1'),r.Stage('2')))
    with pytest.raises(m.ProgramDenied,match='CONTINUATION_PLAN_NOT_AUTHORIZED'): c.ProgramContinuation(a,changed,scope=base,transports=ts)
    assert not sent


def test_revoke_before_next_stage(env):
    a,_,_,_,_,sent,open_=setup(env)
    open_().drive(max_steps=8); assert len(sent)==2
    a.revoke()
    with pytest.raises(m.ProgramDenied,match='PROGRAM_REVOKED'): open_().drive()
    assert len(sent)==2


def test_hash_is_not_provenance_existing_context(env):
    a,_,_,ps,_,sent,open_=setup(env)
    first,second=open_().drive()['path']
    fake={**first,'review':{**first['review'],'rationale':'edited'}}
    fake['result_sha256']=m.sha(m.canonical({k:v for k,v in fake.items() if k!='result_sha256'}))
    p=ps['1'].bound(fake)
    assert p.pack==ps['1'].pack
    ev=env.store.events(second['work_id']); projection=project_role_runs(ev)[0].run.context
    with pytest.raises(m.ProgramDenied,match='CONTINUATION_CONTEXT_DIGEST'): c.Context(env.store,second['work_id'],p).resolve(projection)
    assert open_().drive()['path'][0]==first and len(sent)==4


def test_three_stages_only_immediate_predecessor(env):
    a,_,base,_,_,sent,open_=setup(env,budget=6,linear=True)
    result=open_().drive(); assert result['reason']=='review_rejected_stop'
    path=result['path']; assert [x['slot_id'] for x in path]==['0','1','2']
    assert sent[2][2]['continuation']['prior']==path[0]
    assert sent[4][2]['continuation']['prior']==path[1]
    assert path[1]['continuation_sha256']==sent[2][2]['continuation_sha256']
    assert a.status()['send_admissions']==6 and open_().drive()['path']==path and len(sent)==6


def test_changed_context_grant_reservation_blocks_reopen(env):
    a,_,_,_,_,sent,open_=setup(env)
    first,second=open_().drive()['path']
    with sqlite3.connect(a.path) as db:
        db.execute('UPDATE turn SET request_digest=? WHERE request_id=?',('0'*64,first['receipts'][0]['request_id']))
    with pytest.raises(m.ProgramDenied,match='CONTINUATION_SEND_NOT_ADMITTED'): open_().drive()
    assert len(sent)==4

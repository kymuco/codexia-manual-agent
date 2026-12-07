"""DW9.2A deterministic acceptance host, NOT a production execution adapter.

Reuse DW89 Journal only for grant, reservations and receipts. Canonical Work
state, continuation and completion are exclusively existing Gen2 projections.
One trusted host owner; no network, subprocess, GitHub or model transport.
"""
from dataclasses import asdict
import time

from codexia_manual_agent.capability_core import (CapabilityHostBridge, CapabilityNeedState,
    CapabilityOutcome, project_capability_handoffs, project_capability_needs)
from codexia_manual_agent.evidence_core import EvidenceAdmission, project_evidence_refs
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.role_core import (CognitionOutcome, CognitionTransportBridge,
    RoleRunState, project_cognition_handoffs, project_role_runs)
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from codexia_manual_agent.workflow_core import project_workflow_runs
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from tools import dw84_host_composition_v1 as h
from tools import dw89_program_v1 as j
from tools import dw92a_iterative_work_v1 as p

PORT_ID='dw92a.fixture.cognition.v1'
HOST_ID='dw92a.fixture.capability.v1'


def decision(context):
    """A deterministic substitute for cognition; no claims of LLM autonomy."""
    c=j.strict(context,limit=100000); stage=c['stage']
    result=dict(context_sha256=p.sha(context))
    if stage=='plan':
        used={v['observation']['result'] for v in c['observations'] if v['operation']==p.OPERATIONS[p.ACTION]}
        choices=[k for k,v in c['profile']['expected'].items() if v not in used]
        j.require(bool(choices),'NO_FIXTURE_CANDIDATE')
        result.update(decision='choose',candidate=choices[0])
    elif stage=='critique': result['decision']='approve'
    elif stage=='interpret': result['decision']='valid'
    elif stage=='review': result['decision']='continue' if c['cycle']==0 else 'complete'
    else: raise j.Blocked('UNKNOWN_STAGE')
    return j.canonical(result)


def execute_fixture(profile,params):
    """Only in-memory fixture computation. The Pack has a separate frozen oracle."""
    source=profile.catalog[params['candidate']]
    if profile.kind=='research':
        result=0
        for value in source:
            result += value*value
    else:
        result=' '.join(source.lower().split())
    return dict(kind='fixture-action',parameters_sha256=j.digest(params),result=result)


class Host:
    def __init__(self,store,provider,wid,journal,*,cognition=decision,action=None,after_receipt=None):
        j.require(type(store) is SqliteWorkStore and type(provider) is p.Provider,'FIXTURE_HOST_REQUIRED')
        self.store,self.provider,self.wid,self.journal=store,provider,wid,journal
        self.cognition=cognition; self.action=action or (lambda params:execute_fixture(provider.profile,params))
        self.after_receipt=after_receipt or (lambda kind:None)
        j.require(journal.path.resolve()==self.ledger_path(store,wid),'FIXTURE_LEDGER_PATH_CHANGED')
        self.view()

    @staticmethod
    def ledger_path(store,wid):
        return store.path.resolve().with_name(store.path.name+'.dw92a-'+p.sha(wid)+'.sqlite3')

    @staticmethod
    def configuration(store,provider,wid,*,budget,created,expires):
        snap=store.snapshot(wid); ev=store.events(wid); workflows=project_workflow_runs(ev)
        j.require(len(workflows)==1 and project_workflow_pack_binding(ev,workflows[0].run.workflow_run_id).pack==provider.pack and snap.work.objective==provider.profile.objective,'FIXTURE_PACK_CHANGED')
        return dict(schema='codexia.dw89.program.v1',objective=snap.work.objective,
            basis_sha256=j.digest(dict(work=snap.work.work_digest,work_id=wid,pack=provider.pack.binding_digest,
                workflow=workflows[0].run.run_digest,store=str(store.path.resolve()),fixture_only=True)),
            registry=[dict(fixture_only=True,cognition=PORT_ID,capability=HOST_ID)],
            budget=asdict(budget),created=created,expires=expires)

    @classmethod
    def admit(cls,store,provider,wid,config,*,approved_digest,**kw):
        j.require(config==cls.configuration(store,provider,wid,budget=j.Budget(**config['budget']),created=config['created'],expires=config['expires']),'FIXTURE_GRANT_CHANGED')
        j.require(config['created']<=time.time()<config['expires'],'FIXTURE_GRANT_EXPIRED')
        ev=store.events(wid);j.require(store.snapshot(wid).state is WorkState.ACTIVE and not project_role_runs(ev) and not project_capability_needs(ev),'FIXTURE_GRANT_NOT_FRESH')
        journal=j.Journal(cls.ledger_path(store,wid),config,approval=approved_digest)
        return cls(store,provider,wid,journal,**kw)

    def view(self):
        snap=self.store.snapshot(self.wid); ev=self.store.events(self.wid)
        j.require(len(ev)==snap.revision and ev[-1].event_digest==snap.last_event_digest and self.store.snapshot(self.wid)==snap,'FIXTURE_FRONTIER_CHANGED')
        cfg=self.journal.config
        j.require(cfg==self.configuration(self.store,self.provider,self.wid,budget=j.Budget(**cfg['budget']),created=cfg['created'],expires=cfg['expires']),'FIXTURE_GRANT_CHANGED')
        return snap,ev

    def live(self):
        return self.journal.events()[-1]['kind']!='stop' and self.journal.config['created']<=time.time()<self.journal.config['expires']

    def revoke(self):
        return self.journal.stop('FIXTURE_REVOKED')

    def room(self,cost):
        used=self.journal.usage(); budget=asdict(self.journal.budget)
        return self.live() and all(used[k]+v<=budget[k] for k,v in cost.items())

    @staticmethod
    def request_data(hand):
        return dict(handoff=hand.to_dict())

    def receipt(self,key,hand,cost):
        """Read only. Never call Journal.effect to recover an ambiguous intent."""
        rows=self.journal.events()
        intents=[e['data'] for e in rows if e['kind']=='intent' and e['data']['key']==key]
        receipts=[e['data'] for e in rows if e['kind']=='receipt' and e['data']['key']==key]
        j.require(intents==[dict(key=key,request_sha256=j.digest(self.request_data(hand)),cost=cost)],'RECOVERY_INTENT_CHANGED')
        j.require(len(receipts)==1 and receipts[0]['raw_sha256']==j.digest(receipts[0]['raw']),'RECOVERY_RECEIPT_MISSING_OR_CHANGED')
        return receipts[0]['raw']

    def validate_frontier(self,hand):
        snap,ev=self.view();j.require(snap.state is WorkState.ACTIVE and snap.last_event_digest==hand.to_event().event_digest,'HANDOFF_FRONTIER_CHANGED')
        return ev

    def role_cost(self): return {'sends':1}
    def cap_cost(self,need): return {'dispatches':1,'steps':1,**({'cycles':1} if need.binding==p.ACTION else {})}

    def complete(self,request):
        hand=request.handoff;ev=self.validate_frontier(hand)
        j.require(hand.port_id==PORT_ID and hand in project_cognition_handoffs(ev),'ROLE_HANDOFF_CHANGED')
        req=request.request; roles=project_role_runs(ev)
        j.require(len(roles)>0 and roles[-1].request_id==req.request_id and roles[-1].request_digest==req.request_digest,'ROLE_REQUEST_CHANGED')
        raw=self.journal.effect(req.request_id,self.request_data(hand),self.role_cost(),lambda _:CognitionOutcome.succeeded(req,output_text=self.cognition(req.context)).to_dict(),lambda x:x)
        self.after_receipt('cognition')
        return CognitionOutcome.from_dict(raw)

    port_id=PORT_ID
    host_id=HOST_ID

    def submit(self,request):
        hand=request.handoff;ev=self.validate_frontier(hand);n=request.need;need=n.need
        j.require(hand.host_id==HOST_ID and hand in project_capability_handoffs(ev) and need.binding in p.OPERATIONS and need.operation==p.OPERATIONS[need.binding],'CAPABILITY_HANDOFF_CHANGED')
        roles=project_role_runs(ev); caps=project_capability_needs(ev);params=p.plain(need.parameters)
        j.require(caps[-1]==n,'CAPABILITY_NEED_CHANGED')
        cycle=params['cycle'];j.require(type(cycle) is int and cycle in (0,1),'CYCLE_SCOPE_CHANGED')
        rs=roles[cycle*4:]
        if need.binding==p.ACTION:
            j.require(len(rs)==2 and len(caps)==cycle*2+1 and params['plan']==p.role_ref(rs[0]) and params['critique']==p.role_ref(rs[1]),'ACTION_ROLE_BINDING_CHANGED')
            if params['answer'] is not None:
                from codexia_manual_agent.attention_core import project_attention_responses
                j.require(params['answer'] in [r.to_dict() for r in project_attention_responses(ev)],'ACTION_ANSWER_CHANGED')
            p.action_observation(self.provider.profile,params)
            observe=lambda:self.action(params)
        else:
            j.require(len(rs)==4 and len(caps)==cycle*2+2 and params['interpret']==p.role_ref(rs[2]) and params['review']==p.role_ref(rs[3]),'REVIEW_ROLE_BINDING_CHANGED')
            observe=lambda:p.review_observation(self.provider.profile,caps[-2],params)
        raw=self.journal.effect(need.need_id,self.request_data(hand),self.cap_cost(need),lambda _:CapabilityOutcome.succeeded(n,attempt_id='fixture:'+hand.handoff_id,attempt_digest=hand.handoff_digest,observation=observe()).to_dict(),lambda x:x)
        self.after_receipt('capability')
        return CapabilityOutcome.from_dict(raw)

    def recover(self):
        snap,ev=self.view();frontier=project_durable_work_yield(self.wid,store=self.store)
        if snap.state is not WorkState.ACTIVE or frontier.kind.value!='none':return False
        for role in project_role_runs(ev):
            if role.state is not RoleRunState.REQUESTED:continue
            hand=next((h for h in project_cognition_handoffs(ev) if h.request_id==role.request_id),None)
            if hand is None:continue
            self.validate_frontier(hand);j.require(hand.port_id==PORT_ID,'RECOVERY_PORT_CHANGED')
            out=CognitionOutcome.from_dict(self.receipt(role.request_id,hand,self.role_cost()))
            j.require(out.request_id==role.request_id and out.request_digest==role.request_digest,'RECOVERY_ROLE_CHANGED')
            CognitionTransportBridge(self.store).record_outcome(out,port_id=PORT_ID);return True
        for n in project_capability_needs(ev):
            if n.state is not CapabilityNeedState.PENDING:continue
            hand=next((h for h in project_capability_handoffs(ev) if h.need_id==n.need.need_id),None)
            if hand is None:continue
            self.validate_frontier(hand);j.require(hand.host_id==HOST_ID,'RECOVERY_HOST_CHANGED')
            out=CapabilityOutcome.from_dict(self.receipt(n.need.need_id,hand,self.cap_cost(n.need)))
            j.require(out.need_id==n.need.need_id and out.need_digest==n.need.need_digest and out.attempt_digest==hand.handoff_digest,'RECOVERY_CAPABILITY_CHANGED')
            CapabilityHostBridge(self.store).record_outcome(out,host_id=HOST_ID);return True
        return False

    def register_one(self):
        snap,ev=self.view()
        if snap.state is not WorkState.ACTIVE:return False
        refs=project_evidence_refs(ev)
        for n in project_capability_needs(ev):
            if n.state is not CapabilityNeedState.SUCCEEDED:continue
            ref=p.evidence(n)
            if ref in refs:continue
            hand=next((h for h in project_capability_handoffs(ev) if h.need_id==n.need.need_id),None)
            j.require(hand is not None and hand.host_id==HOST_ID,'EVIDENCE_HANDOFF_MISSING')
            out=CapabilityOutcome.from_dict(self.receipt(n.need.need_id,hand,self.cap_cost(n.need)))
            j.require(out==n.outcome and out.attempt_digest==hand.handoff_digest,'EVIDENCE_RECEIPT_CHANGED')
            params=p.plain(n.need.parameters)
            expected=p.action_observation(self.provider.profile,params) if n.need.binding==p.ACTION else p.review_observation(self.provider.profile,next(c for c in project_capability_needs(ev) if c.need.need_id==params['action']['need_id']),params)
            j.require(p.same(out.observation,expected),'FIXTURE_EVIDENCE_REJECTED')
            EvidenceAdmission(self.store).record(snap,ref);return True
        return False

    def composed(self):
        return h.ComposedWorkHost(store=self.store,selector=self.provider.selector,plugin_service=self.provider,instructions=self.provider,context=p.Context(self.store,self.wid,self.provider),
            cognition_routes=tuple(h.CognitionRoute(r,PORT_ID,lambda _: self if self.room(self.role_cost()) else None) for r in self.provider.roles),
            capability_routes=tuple(h.CapabilityRoute(b,op,HOST_ID,lambda n:self if self.room(self.cap_cost(n.need)) else None) for b,op in p.OPERATIONS.items()))

    def drive(self,*,max_steps):
        j.require(type(max_steps) is int and 1<=max_steps<=64,'INVALID_STEP_BOUND');used=0
        host=self.composed()
        def result(reason):return dict(reason=reason,steps_used=used,status=host.surface.status(self.wid))
        while used<max_steps:
            frontier=project_durable_work_yield(self.wid,store=self.store)
            if frontier.kind.value!='none':return result('yielded')
            if frontier.snapshot.state is not WorkState.ACTIVE:return result('terminal_non_yield')
            if self.recover():used+=1;continue
            if not self.live():return result('authority_inactive')
            if self.register_one():used+=1;continue
            out=host.drive(self.wid,max_steps=1);used+=out['steps_used']
            if out['reason']!='bound_exhausted':return result(out['reason'])
        return result('bound_exhausted')

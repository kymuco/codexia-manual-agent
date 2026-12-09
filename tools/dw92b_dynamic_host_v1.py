"""Bounded host for DW9.2B pinned Work; deterministic/injected cognition only.
No provider authentication, remote write, shell, or autonomous scheduling.
One trusted owner, as in DW9.2A. Ledger owns receipts, not Work progression.
"""
from dataclasses import asdict
from pathlib import Path
import time
from codexia_manual_agent.capability_core import (CapabilityHostBridge, CapabilityNeedState, CapabilityOutcome, project_capability_handoffs, project_capability_needs)
from codexia_manual_agent.evidence_core import EvidenceAdmission, project_evidence_refs
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.role_core import (CognitionOutcome, CognitionTransportBridge, RoleRunState, project_cognition_handoffs, project_role_runs)
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from codexia_manual_agent.workflow_core import project_workflow_runs
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from codexia_manual_agent.standalone_host.journaled_host import JournaledWorkHost
from tools import dw92a_iterative_work_v1 as old, dw92b_dynamic_work_v1 as p, dw92b_capabilities_v1 as cap, dw89_program_v1 as j, dw84_host_composition_v1 as h

PORT_ID='dw92b.injected.cognition.v1'
HOST_ID='dw92b.pinned.capability.v1'


def config_for(store,provider,wid,root,*,budget,created,expires):
    root=Path(root).resolve(strict=True);j.require(root.is_dir(),'ROOT_REQUIRED')
    snap=store.snapshot(wid);events=store.events(wid);runs=project_workflow_runs(events)
    j.require(len(runs)==1 and project_workflow_pack_binding(events,runs[0].run.workflow_run_id).pack==provider.pack and snap.work.objective==provider.profile.objective,'PACK_CHANGED')
    j.require(budget.cycles<=provider.profile.max_rounds and budget.sends<=32 and budget.dispatches<=5 and budget.steps<=5 and budget.repairs<=16,'HOST_BUDGET_LIMIT')
    return dict(schema='codexia.dw89.program.v1',objective=snap.work.objective,basis_sha256=j.digest(dict(work=snap.work.work_digest,pack=provider.pack.binding_digest,workflow=runs[0].run.run_digest,store=str(store.path.resolve()),root=str(root))),registry=[dict(cognition=PORT_ID,capability=HOST_ID,profile=provider.profile.manifest,root=str(root),read_compute_only=True)],budget=asdict(budget),created=created,expires=expires)


class Host(JournaledWorkHost):
    def __init__(self,store,provider,wid,journal,*,root,cognition,reader=cap.local_read,after_receipt=None):
        j.require(type(store) is SqliteWorkStore and type(provider) is p.Provider,'DYNAMIC_HOST_REQUIRED')
        self.store,self.provider,self.wid,self.journal=store,provider,wid,journal
        self.root=Path(root).resolve(strict=True);self.cognition=cognition;self.reader=reader
        self.after_receipt=after_receipt or (lambda kind:None)
        j.require(journal.path.resolve()==self.ledger_path(store,wid),'LEDGER_PATH_CHANGED');self.view()

    @staticmethod
    def ledger_path(store,wid):return store.path.resolve().with_name(store.path.name+'.dw92b-'+old.sha(wid)+'.sqlite3')
    def configuration(self,store,provider,wid,*,budget,created,expires):return config_for(store,provider,wid,self.root,budget=budget,created=created,expires=expires)
    @classmethod
    def admit(cls,store,provider,wid,config,*,approved_digest,root,**kw):
        j.require(config==config_for(store,provider,wid,root,budget=j.Budget(**config['budget']),created=config['created'],expires=config['expires']),'GRANT_CHANGED')
        j.require(config['created']<=time.time()<config['expires'],'GRANT_EXPIRED')
        ev=store.events(wid);j.require(store.snapshot(wid).state is WorkState.ACTIVE and not project_role_runs(ev) and not project_capability_needs(ev),'GRANT_NOT_FRESH')
        journal=j.Journal(cls.ledger_path(store,wid),config,approval=approved_digest)
        return cls(store,provider,wid,journal,root=root,**kw)

    port_id=PORT_ID
    host_id=HOST_ID
    def revoke(self):return self.journal.stop('DYNAMIC_REVOKED')

    def semantic_frontier(self,events):
        roles=[r for r in project_role_runs(events) if r.state is RoleRunState.COMPLETED]
        caps=[n for n in project_capability_needs(events) if n.state is CapabilityNeedState.SUCCEEDED]
        trace=p.trace_of(roles,caps)
        next_,covered=p.replay(self.provider.profile,self.wid,trace,caps)
        return next_,covered,trace,caps

    def role_cost(self):
        _,ev=self.view();next_,_,_,_=self.semantic_frontier(ev);j.require(next_['kind']=='role','ROLE_COST_FRONTIER')
        cost={'sends':1}
        if next_['repair'] is not None:cost['repairs']=1
        elif next_['stage']=='plan':cost['cycles']=1
        return cost
    def cap_cost(self,need):return {'dispatches':1,'steps':1}

    def complete(self,request):
        hand=request.handoff;ev=self.validate_frontier(hand);req=request.request
        roles=project_role_runs(ev);next_,covered,trace,_=self.semantic_frontier(ev)
        j.require(hand.port_id==PORT_ID and hand in project_cognition_handoffs(ev) and roles[-1].request_id==req.request_id and roles[-1].request_digest==req.request_digest,'ROLE_HANDOFF_CHANGED')
        j.require(next_['kind']=='role' and roles[-1].run.binding==self.provider.roles[p.STAGES.index(next_['stage'])] and req.context==p.material(self.provider.profile,self.wid,trace,next_,covered),'ROLE_CONTEXT_CHANGED')
        raw=self.journal.effect(req.request_id,self.request_data(hand),self.role_cost(),lambda _:CognitionOutcome.succeeded(req,output_text=self.cognition(req.context)).to_dict(),lambda x:x)
        self.after_receipt('cognition');return CognitionOutcome.from_dict(raw)

    def submit(self,request):
        hand=request.handoff;ev=self.validate_frontier(hand);n=request.need;need=n.need
        next_,_,_,_=self.semantic_frontier(ev)
        j.require(hand.host_id==HOST_ID and hand in project_capability_handoffs(ev) and project_capability_needs(ev)[-1]==n,'CAP_HANDOFF_CHANGED')
        j.require(next_['kind']=='capability' and need.binding==next_['binding'] and need.operation==p.OPERATIONS[need.binding] and old.same(need.parameters,next_['params']),'CAPABILITY_SCOPE_CHANGED')
        params=old.plain(need.parameters)
        def call(_):
            ids=dict(attempt_id='dw92b:'+hand.handoff_id,attempt_digest=hand.handoff_digest)
            try:
                if need.binding==p.ACTION:
                    spec=self.provider.profile.catalog[params['key']]
                    def guard():j.require(self.live(),'CAPABILITY_AUTHORITY_INACTIVE')
                    observation=cap.verify(spec,cap.execute(spec,self.root,reader=self.reader,before_attempt=guard))
                else:observation=p.seal_observation(params)
            except cap.ReadFailure as exc:
                return CapabilityOutcome.failed(n,error=str(exc),observation=exc.observation,**ids).to_dict()
            return CapabilityOutcome.succeeded(n,observation=observation,**ids).to_dict()
        raw=self.journal.effect(need.need_id,self.request_data(hand),self.cap_cost(need),call,lambda x:x)
        self.after_receipt('capability');return CapabilityOutcome.from_dict(raw)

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
            j.require(out.need_id==n.need.need_id and out.need_digest==n.need.need_digest and out.attempt_digest==hand.handoff_digest,'RECOVERY_CAP_CHANGED')
            CapabilityHostBridge(self.store).record_outcome(out,host_id=HOST_ID);return True
        return False

    def register_one(self):
        snap,ev=self.view()
        if snap.state is not WorkState.ACTIVE:return False
        refs=project_evidence_refs(ev)
        # Reconstruct all prior semantics before accepting any observation.
        self.semantic_frontier(ev)
        for n in project_capability_needs(ev):
            if n.state is not CapabilityNeedState.SUCCEEDED:continue
            ref=p.evidence(n)
            if ref in refs:continue
            hand=next((h for h in project_capability_handoffs(ev) if h.need_id==n.need.need_id),None)
            j.require(hand is not None and hand.host_id==HOST_ID,'EVIDENCE_HANDOFF_MISSING')
            out=CapabilityOutcome.from_dict(self.receipt(n.need.need_id,hand,self.cap_cost(n.need)))
            j.require(out==n.outcome and out.attempt_digest==hand.handoff_digest,'EVIDENCE_RECEIPT_CHANGED')
            EvidenceAdmission(self.store).record(snap,ref);return True
        return False

    def composed(self):
        return h.ComposedWorkHost(store=self.store,selector=self.provider.selector,plugin_service=self.provider,instructions=self.provider,context=old.Context(self.store,self.wid,self.provider),cognition_routes=tuple(h.CognitionRoute(r,PORT_ID,lambda _:self if self.room(self.role_cost()) else None) for r in self.provider.roles),capability_routes=tuple(h.CapabilityRoute(b,op,HOST_ID,lambda n:self if self.room(self.cap_cost(n.need)) else None) for b,op in p.OPERATIONS.items()))

    def drive(self,*,max_steps):
        result=super().drive(max_steps=max_steps)
        if self.store.snapshot(self.wid).state is WorkState.COMPLETED:self.revoke()
        return result

"""Compose the preparation Pack with existing native progression and receipts.
One trusted host owner. No external writes or candidate execution. No new
scheduler or independent Work lifecycle. The injected cognition port is trusted.
"""
from dataclasses import asdict
import json
from pathlib import Path
import time
from codexia_manual_agent.capability_core import CapabilityHostBridge,CapabilityNeedState,CapabilityOutcome,project_capability_handoffs,project_capability_needs
from codexia_manual_agent.evidence_core import EvidenceAdmission,project_evidence_refs
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.role_core import RoleRunState,project_role_runs
from codexia_manual_agent.work_core import SqliteWorkStore,WorkState
from codexia_manual_agent.workflow_core import project_workflow_runs
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from tools import dw92b_native_host_v1 as native, dw92b_dynamic_work_v1 as dynamic, dw92b_preparation_pack_v1 as p, dw92a_iterative_work_v1 as old, dw89_program_v1 as j, dw84_host_composition_v1 as h

HOST_ID='dw92b.preparation.capability.v1'
PORT_ID=native.PORT_ID


def config_for(store,provider,wid,scope,*,budget,created,expires):
    native.validate_scope(scope);j.require(type(provider) is p.Provider,'PREP_PROVIDER_REQUIRED')
    snap=store.snapshot(wid);ev=store.events(wid);runs=project_workflow_runs(ev)
    j.require(len(runs)==1 and project_workflow_pack_binding(ev,runs[0].run.workflow_run_id).pack==provider.pack and snap.work.objective==provider.profile.objective,'PREP_PACK_CHANGED')
    j.require(budget.cycles<=provider.profile.max_rounds and budget.sends<=16 and budget.dispatches<=3 and budget.steps<=3 and budget.repairs<=8,'PREP_BUDGET')
    return dict(schema='codexia.dw89.program.v1',objective=snap.work.objective,basis_sha256=j.digest(dict(work=snap.work.work_digest,pack=provider.pack.binding_digest,workflow=runs[0].run.run_digest,store=str(store.path.resolve()),scope=scope)),registry=[dict(cognition=PORT_ID,capability=HOST_ID,profile=provider.profile.manifest,scope=scope,preparation_only=True)],budget=asdict(budget),created=created,expires=expires)


class Host(native.NativeHost):
    host_id=HOST_ID
    def __init__(self,store,provider,wid,journal,*,scope,transport,latest,after_receipt=None,after_native_receipt=None):
        j.require(type(store) is SqliteWorkStore and type(provider) is p.Provider,'PREP_HOST_REQUIRED')
        self.store,self.provider,self.wid,self.journal=store,provider,wid,journal
        self.scope=json.loads(j.canonical(scope));self.transport=transport;self.latest=latest
        self.after_receipt=after_receipt or (lambda kind:None);self.after_native_receipt=after_native_receipt or (lambda:None)
        j.require(journal.path.resolve()==self.ledger_path(store,wid),'PREP_LEDGER_PATH');self.view()
    @staticmethod
    def ledger_path(store,wid):return store.path.resolve().with_name(store.path.name+'.dw92b-prep-'+old.sha(wid)+'.sqlite3')
    def configuration(self,store,provider,wid,*,budget,created,expires):return config_for(store,provider,wid,self.scope,budget=budget,created=created,expires=expires)
    @classmethod
    def admit_native(cls,store,provider,wid,config,*,approved_digest,scope,**kw):
        j.require(config==config_for(store,provider,wid,scope,budget=j.Budget(**config['budget']),created=config['created'],expires=config['expires']),'PREP_GRANT_CHANGED')
        j.require(config['created']<=time.time()<config['expires'],'PREP_GRANT_EXPIRED')
        ev=store.events(wid);j.require(store.snapshot(wid).state is WorkState.ACTIVE and not project_role_runs(ev) and not project_capability_needs(ev),'PREP_NOT_FRESH')
        journal=j.Journal(cls.ledger_path(store,wid),config,approval=approved_digest)
        return cls(store,provider,wid,journal,scope=scope,**kw)
    def revoke(self):return self.journal.stop('PREPARATION_REVOKED')
    def semantic_frontier(self,events):
        roles=[r for r in project_role_runs(events) if r.state is RoleRunState.COMPLETED];caps=[n for n in project_capability_needs(events) if n.state is CapabilityNeedState.SUCCEEDED]
        trace=dynamic.trace_of(roles,caps);next_,covered=p.replay(self.provider.profile,self.wid,trace,caps);return next_,covered,trace,caps
    def port_for(self,role):
        # Same exact reservation/fence protocol as NativeHost v1; only the
        # Pack-specific context comparison differs. Do not mutate historical v1.
        snap,ev=self.view();j.require(role.state is RoleRunState.REQUESTED and role in project_role_runs(ev) and snap.state is WorkState.ACTIVE,'NATIVE_REQUEST_FRONTIER')
        req,grant,anchor=self.exact_grant(role,ev);cost=native.request_cost(req)
        j.require(cost==self.role_cost() and self.room(cost),'NATIVE_SEND_BUDGET')
        next_,_,trace,_=self.semantic_frontier(ev)
        j.require(next_['kind']=='role' and role.run.binding==self.provider.roles[p.STAGES.index(next_['stage'])] and req.context==p.material(self.provider.profile,self.wid,trace,next_),'PREP_ROLE_CONTEXT_CHANGED')
        j.require(self.latest(anchor['conversation_id'])==anchor,'NATIVE_ANCHOR_CHANGED')
        path=native.Ledger.ledger_path(self.store,req.request_id);j.require(not path.exists(),'NATIVE_LEDGER_EXISTS_NO_REPLAY')
        mat=self.reservation_material(grant);expected=dict(reservation_sha256=grant.digest,external_outcome_verified=False)
        j.require(not any(x['kind']=='intent' and x['data']['key']==req.request_id for x in self.journal.events()),'NATIVE_RESERVATION_EXISTS_NO_REPLAY')
        raw=self.journal.effect(req.request_id,mat,cost,lambda _:expected,lambda x:x)
        j.require(raw==expected,'NATIVE_RESERVATION_RECEIPT');self.check_reservation(grant,req,active=True)
        ledger=native.Ledger.admit(path,self.store,grant,approved_digest=grant.digest);owner=self
        class Guard:
            def send_once(self,actual,prompt):
                j.require(actual==grant,'NATIVE_CHILD_CHANGED');owner.check_reservation(actual,req,active=True)
                j.require(owner.latest(anchor['conversation_id'])==anchor,'NATIVE_ANCHOR_CHANGED');owner.check_reservation(actual,req,active=True)
                return owner.transport.send_once(actual,prompt)
        class Port(native.PersistentCognitionPort):
            def complete(self,request):
                out=super().complete(request);owner.after_native_receipt();return out
        return Port(ledger,Guard())
    def submit(self,request):
        hand=request.handoff;ev=self.validate_frontier(hand);n=request.need;need=n.need
        next_,_,_,_=self.semantic_frontier(ev)
        j.require(hand.host_id==HOST_ID and hand in project_capability_handoffs(ev) and project_capability_needs(ev)[-1]==n,'PREP_HANDOFF_CHANGED')
        j.require(next_['kind']=='capability' and need.binding==next_['binding'] and need.operation==p.OPERATIONS[need.binding] and old.same(need.parameters,next_['params']),'PREP_NEED_CHANGED')
        params=old.plain(need.parameters)
        def call(_):
            j.require(self.live(),'PREP_AUTHORITY_INACTIVE');obs=p.observation(self.provider.profile,params) if need.binding==p.ACTION else p.seal(params)
            return CapabilityOutcome.succeeded(n,attempt_id='dw92b-prep:'+hand.handoff_id,attempt_digest=hand.handoff_digest,observation=obs).to_dict()
        raw=self.journal.effect(need.need_id,self.request_data(hand),self.cap_cost(need),call,lambda x:x)
        self.after_receipt('capability');return CapabilityOutcome.from_dict(raw)
    def recover(self):
        snap,ev=self.view();frontier=project_durable_work_yield(self.wid,store=self.store)
        if snap.state is not WorkState.ACTIVE or frontier.kind.value!='none':return False
        for n in project_capability_needs(ev):
            if n.state is not CapabilityNeedState.PENDING:continue
            hand=next((x for x in project_capability_handoffs(ev) if x.need_id==n.need.need_id),None)
            if hand is None:continue
            self.validate_frontier(hand);j.require(hand.host_id==HOST_ID,'PREP_RECOVERY_HOST')
            out=CapabilityOutcome.from_dict(self.receipt(n.need.need_id,hand,self.cap_cost(n.need)))
            j.require(out.need_id==n.need.need_id and out.need_digest==n.need.need_digest and out.attempt_digest==hand.handoff_digest,'PREP_RECOVERY_CHANGED')
            CapabilityHostBridge(self.store).record_outcome(out,host_id=HOST_ID);return True
        return super().recover()
    def register_one(self):
        snap,ev=self.view()
        if snap.state is not WorkState.ACTIVE:return False
        refs=project_evidence_refs(ev);self.semantic_frontier(ev)
        for n in project_capability_needs(ev):
            if n.state is not CapabilityNeedState.SUCCEEDED:continue
            ref=dynamic.evidence(n)
            if ref in refs:continue
            hand=next((x for x in project_capability_handoffs(ev) if x.need_id==n.need.need_id),None)
            j.require(hand is not None and hand.host_id==HOST_ID,'PREP_EVIDENCE_HANDOFF')
            out=CapabilityOutcome.from_dict(self.receipt(n.need.need_id,hand,self.cap_cost(n.need)))
            j.require(out==n.outcome and out.attempt_digest==hand.handoff_digest,'PREP_EVIDENCE_RECEIPT')
            EvidenceAdmission(self.store).record(snap,ref);return True
        return False
    def composed(self,roles=()):
        return h.ComposedWorkHost(store=self.store,selector=self.provider.selector,plugin_service=self.provider,instructions=self.provider,context=old.Context(self.store,self.wid,self.provider),cognition_routes=roles,capability_routes=tuple(h.CapabilityRoute(b,op,HOST_ID,lambda n:self if self.room(self.cap_cost(n.need)) else None) for b,op in p.OPERATIONS.items()))
    def drive(self,*,max_steps):
        out=super().drive(max_steps=max_steps)
        if out['reason']=='yielded' and project_durable_work_yield(self.wid,store=self.store).kind.value=='attention':
            self.revoke() # v1 attention is an explicit continuation/authority boundary.
        return out

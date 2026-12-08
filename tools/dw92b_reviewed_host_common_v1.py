"""Shared reviewed Work host mechanics, independent of the domain contract.

Transitional composition over the existing native host and program ledger.
No additional lifecycle, authority, or persisted state is introduced.
Concrete hosts own configuration, capability execution and evidence checks.
"""
import time
from codexia_manual_agent.capability_core import CapabilityHostBridge,CapabilityNeedState,CapabilityOutcome,project_capability_handoffs,project_capability_needs
from codexia_manual_agent.evidence_core import EvidenceAdmission,project_evidence_refs
from codexia_manual_agent.role_core import RoleRunState,project_role_runs
from codexia_manual_agent.work_core import WorkState
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from codexia_manual_agent.standalone_host import composition as h
from tools import dw92b_native_host_v1 as native, dw92b_dynamic_work_v1 as dynamic, dw92a_iterative_work_v1 as old, dw89_program_v1 as j


class ReviewedWorkHost(native.NativeHost):
    """Common reservation, dispatch, recovery and evidence admission."""

    def execute_capability(self,need,params,ev,guard,checkpoint):
        raise NotImplementedError

    def verify_effect(self,n,out):
        raise NotImplementedError

    def semantic_frontier(self,events):
        roles=[r for r in project_role_runs(events) if r.state is RoleRunState.COMPLETED];caps=[n for n in project_capability_needs(events) if n.state is CapabilityNeedState.SUCCEEDED]
        trace=dynamic.trace_of(roles,caps);next_,covered=self.contract.replay(self.provider.profile,self.wid,trace,caps);return next_,covered,trace,caps

    def port_for(self,role):
        # Same exact reservation/fence protocol as NativeHost v1; only the
        # Pack-specific context comparison differs. Do not mutate historical v1.
        snap,ev=self.view();j.require(role.state is RoleRunState.REQUESTED and role in project_role_runs(ev) and snap.state is WorkState.ACTIVE,'NATIVE_REQUEST_FRONTIER')
        req,grant,anchor=self.exact_grant(role,ev);cost=native.request_cost(req)
        j.require(cost==self.role_cost() and self.room(cost),'NATIVE_SEND_BUDGET')
        next_,_,trace,_=self.semantic_frontier(ev)
        j.require(next_['kind']=='role' and role.run.binding==self.provider.roles[self.contract.STAGES.index(next_['stage'])] and req.context==self.contract.material(self.provider.profile,self.wid,trace,next_),'EXEC_ROLE_CONTEXT_CHANGED')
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
        j.require(hand.host_id==self.host_id and hand in project_capability_handoffs(ev) and project_capability_needs(ev)[-1]==n,'EXEC_HANDOFF_CHANGED')
        j.require(next_['kind']=='capability' and need.binding==next_['binding'] and need.operation==self.contract.OPERATIONS[need.binding] and old.same(need.parameters,next_['params']),'EXEC_NEED_CHANGED')
        params=old.plain(need.parameters)
        frontier_digest=hand.to_event().event_digest
        def guard():
            snap=self.store.snapshot(self.wid);rows=self.journal.events()
            j.require(snap.state is WorkState.ACTIVE and snap.last_event_digest==frontier_digest,'EXEC_EFFECT_FRONTIER')
            j.require(rows[-1]['kind']!='stop' and self.journal.config['created']<=time.time()<self.journal.config['expires'],'EXEC_AUTHORITY_INACTIVE')
            expected=dict(key=need.need_id,request_sha256=j.digest(self.request_data(hand)),cost=self.cap_cost(need))
            intents=[e['data'] for e in rows if e['kind']=='intent' and e['data']['key']==need.need_id]
            receipts=[e for e in rows if e['kind']=='receipt' and e['data']['key']==need.need_id]
            j.require(intents==[expected] and not receipts,'EXEC_PARENT_INTENT')
        def checkpoint(key,value):
            guard();key=need.need_id+'/'+key
            j.require(not any(e['kind']=='checkpoint' and e['data']['key']==key for e in self.journal.events()),'EXEC_WRITE_NO_REPLAY')
            self.journal.checkpoint(key,value)
        def call(_):
            guard();obs=self.execute_capability(need,params,ev,guard,checkpoint)
            return CapabilityOutcome.succeeded(n,attempt_id='dw92b-exec:'+hand.handoff_id,attempt_digest=hand.handoff_digest,observation=obs).to_dict()
        raw=self.journal.effect(need.need_id,self.request_data(hand),self.cap_cost(need),call,lambda x:x)
        self.after_receipt('capability');return CapabilityOutcome.from_dict(raw)

    def recover(self):
        snap,ev=self.view();frontier=project_durable_work_yield(self.wid,store=self.store)
        if snap.state is not WorkState.ACTIVE or frontier.kind.value!='none':return False
        for n in project_capability_needs(ev):
            if n.state is not CapabilityNeedState.PENDING:continue
            hand=next((x for x in project_capability_handoffs(ev) if x.need_id==n.need.need_id),None)
            if hand is None:continue
            self.validate_frontier(hand);j.require(hand.host_id==self.host_id,'EXEC_RECOVERY_HOST')
            out=CapabilityOutcome.from_dict(self.receipt(n.need.need_id,hand,self.cap_cost(n.need)))
            j.require(out.need_id==n.need.need_id and out.need_digest==n.need.need_digest and out.attempt_digest==hand.handoff_digest,'EXEC_RECOVERY_CHANGED')
            CapabilityHostBridge(self.store).record_outcome(out,host_id=self.host_id);return True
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
            j.require(hand is not None and hand.host_id==self.host_id,'EXEC_EVIDENCE_HANDOFF')
            out=CapabilityOutcome.from_dict(self.receipt(n.need.need_id,hand,self.cap_cost(n.need)))
            j.require(out==n.outcome and out.attempt_digest==hand.handoff_digest,'EXEC_EVIDENCE_RECEIPT')
            self.verify_effect(n,out)
            EvidenceAdmission(self.store).record(snap,ref);return True
        return False

    def composed(self,roles=()):
        return h.ComposedWorkHost(store=self.store,selector=self.provider.selector,plugin_service=self.provider,instructions=self.provider,context=old.Context(self.store,self.wid,self.provider),cognition_routes=roles,capability_routes=tuple(h.CapabilityRoute(b,op,self.host_id,lambda n:self if self.room(self.cap_cost(n.need)) else None) for b,op in self.contract.OPERATIONS.items()))

    def drive(self,*,max_steps):
        out=super().drive(max_steps=max_steps)
        if out['reason']=='yielded' and project_durable_work_yield(self.wid,store=self.store).kind.value=='attention':
            self.revoke() # v1 attention is an explicit continuation/authority boundary.
        return out

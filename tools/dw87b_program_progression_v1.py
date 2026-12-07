"""Bounded conditional cognition progression over existing Gen2 and ProgramAuthority.

Trusted host inputs only. The plan binds a finite tree of already pinned Synthesis
Packs. No dynamic Pack construction, transport recovery, capability authority,
scientific gate, or WorkCompletion. Review decisions are not empirical evidence.
One owner of the program directory is required; legacy callers are not sandboxed.
"""
from dataclasses import asdict, dataclass
from uuid import UUID, uuid5
from tools import dw87b_program_cognition_host_v1 as m
from tools import dw86_research_synthesis_v1 as s
from tools.dw85_standalone_driver_v1 import owner
from codexia_manual_agent.delegation_core import Delegation, DelegationAdmission, project_delegations
from codexia_manual_agent.work_core import WorkState
from codexia_manual_agent.workflow_core import WorkflowRun, WorkflowAdmission, project_workflow_runs
from codexia_manual_agent.pack_core import PackAdmission, PackWorkflowBinding, project_workflow_pack_binding
from codexia_manual_agent.role_core import (CognitionRequest, CognitionPortRequest, RoleRunState,
    project_role_runs, project_cognition_handoffs)
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.workflow_orchestration.role_cognition import RoleCognitionMaterializationService
from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnGrant, SingleTurnCognitionAuthority as Ledger

require=m.require

@dataclass(frozen=True)
class Stage:
    slot_id: str
    on_approve: str | None = None
    on_reject: str | None = None
    def __post_init__(self):
        require(m.text(self.slot_id) and all(x is None or m.text(x) for x in (self.on_approve,self.on_reject)), 'STAGE_INVALID')

@dataclass(frozen=True)
class Plan:
    source_basis: str
    entry: str
    stages: tuple[Stage,...]
    def __post_init__(self):
        require(m.digest(self.source_basis) and m.text(self.entry) and type(self.stages) is tuple and 1<=len(self.stages)<=32 and all(type(x) is Stage for x in self.stages),'PLAN_INVALID')
        by={x.slot_id:x for x in self.stages}
        require(len(by)==len(self.stages) and self.entry in by,'PLAN_STAGE_IDS')
        seen=set()
        def visit(k):
            require(k in by and k not in seen,'PLAN_NOT_TREE')
            seen.add(k)
            for dest in (by[k].on_approve,by[k].on_reject):
                if dest is not None: visit(dest)
        visit(self.entry)
        require(seen==set(by),'PLAN_UNREACHABLE_STAGE')
    @property
    def digest(self): return m.sha(m.canonical({'schema':'codexia.program-progression.v1',**asdict(self)}))

class ProgramProgression:
    def __init__(self,authority,plan,*,providers,transports):
        require(type(authority) is m.ProgramAuthority and type(plan) is Plan and authority.scope.basis_digest==plan.digest,'PLAN_NOT_AUTHORIZED')
        self.a,self.plan=authority,plan
        self.stages={x.slot_id:x for x in plan.stages}
        self.slots={x.slot_id:x for x in authority.scope.slots}
        self.providers=dict(providers); self.transports={k:dict(v) for k,v in transports.items()}
        require(set(self.stages)==set(self.slots)==set(self.providers)==set(self.transports),'PLAN_SLOT_SET_CHANGED')
        # V1 does not advance conversation anchors. Refuse same conversation across turns.
        chats=[t.conversation for v in self.slots.values() for t in v.turns]
        require(len(chats)==len(set(chats)),'PLAN_CONVERSATION_REUSE_DENIED')
        for k,p in self.providers.items():
            slot=self.slots[k]
            require(type(p) is s.SynthesisProvider and p.pack.binding_digest==slot.pack_digest and p.binding.binding_digest==slot.workflow_digest and tuple(r.binding_digest for r in p.roles)==tuple(t.role_digest for t in slot.turns),'PLAN_PROVIDER_CHANGED')
            require(set(self.transports[k])=={r.binding_digest for r in p.roles} and all(callable(getattr(t,'send_once',None)) for t in self.transports[k].values()),'PLAN_TRANSPORT_CHANGED')
    def _ids(self,k):
        base=self.a.scope.digest+':'+k
        ns=UUID(self.a.scope.parent_id)
        return str(uuid5(ns,base+':delegation')),str(uuid5(ns,base+':work'))
    def _frontier(self):
        a=self.a
        with a._tx() as db: a._live(db); ev=a._parent()
        links=project_delegations(ev); known={self._ids(k)[0]:k for k in self.slots}
        owned={}
        for link in links:
            k=known.get(link.delegation_id)
            require(k is not None and link.child_work.work_id==self._ids(k)[1] and link.child_work.objective==self.slots[k].objective,'PLAN_UNEXPECTED_CHILD')
            owned[k]=link
        status=a.status(); allocated={k:w for k,w,_ in status['children']}
        require(set(allocated)<=set(owned) and all(owned[k].child_work.work_id==w for k,w in allocated.items()),'PLAN_ALLOCATION_CHANGED')
        return owned,allocated,status
    def _ensure_child(self,k,owned,allocated,status):
        a=self.a; store=a.store; p=self.providers[k]; slot=self.slots[k]
        if k not in allocated:
            if status['allocated_sends']+len(slot.turns)>a.scope.max_sends: return None
            with a._tx() as db: a._live(db); a._parent()
            if k not in owned:
                did,wid=self._ids(k)
                link=Delegation.create(parent=store.snapshot(a.scope.parent_id),child_objective=slot.objective,delegation_id=did,child_work_id=wid)
                DelegationAdmission(store).admit(link)
            wid=self._ids(k)[1]
            snap=store.snapshot(wid); ev=store.events(wid); runs=project_workflow_runs(ev)
            require(snap.state is WorkState.ACTIVE and len(ev)==snap.revision and not project_role_runs(ev) and not project_capability_needs(ev) and project_work_completion(ev) is None,'PLAN_PARTIAL_CHILD_CHANGED')
            if not runs:
                require(snap.revision==0,'PLAN_PARTIAL_CHILD_EVENTS')
                WorkflowAdmission(store).admit_start(WorkflowRun.create(snapshot=snap,binding=p.binding))
            ev=store.events(wid); runs=project_workflow_runs(ev)
            require(len(runs)==1 and runs[0].run.binding==p.binding,'PLAN_WORKFLOW_CHANGED')
            pin=project_workflow_pack_binding(ev,runs[0].run.workflow_run_id)
            if pin is None:
                PackAdmission(store).admit_workflow_binding(PackWorkflowBinding.create(workflow=runs[0],snapshot=store.snapshot(wid),pack=p.pack))
            a.admit_child(k,wid,p)
        return self._ids(k)[1]
    def _review(self,k,wid):
        a=self.a; store=a.store; p=self.providers[k]; slot=self.slots[k]
        with a._tx() as db: roles=a._check(db,slot,wid,p)
        if len(roles)!=len(slot.turns) or any(r.state is not RoleRunState.COMPLETED for r in roles): return None
        snap=store.snapshot(wid); ev=store.events(wid)
        result=s.reviewed_result(store,wid,p)
        ctx=s.SynthesisContext(store,wid,p); turns=a.status()['turns']; receipts=[]
        require(len([r for r in turns if r[0]==k])==len(roles),'PLAN_TURN_COUNT_CHANGED')
        for r,t in zip(roles,slot.turns):
            record=RoleCognitionMaterializationService._durable_request_record(events=ev,request_id=r.request_id)
            req=CognitionRequest.from_durable_dict(record,instructions=p.resolve(r.run.binding),context=ctx.resolve(r.run.context))
            grant=SingleTurnGrant.for_request(req,role_id=r.run.binding.role_id,conversation_id=t.conversation,parent_message_id=t.parent_message,expires_unix=a.scope.expires_unix,reasoning_effort=a.scope.reasoning_effort)
            require((k,t.role_digest,req.request_id,grant.digest,1) in turns,'PLAN_SEND_NOT_ADMITTED')
            hs=[h for h in project_cognition_handoffs(ev) if h.request_id==req.request_id]
            require(len(hs)==1,'PLAN_HANDOFF_MISSING')
            pending=CognitionPortRequest(hs[0],req); ledger=Ledger(Ledger.ledger_path(store,req.request_id),store)
            require(ledger.read_reserved_grant(pending)==grant,'PLAN_GRANT_CHANGED')
            out=ledger.read_outcome(pending)
            require(out is not None and out.outcome_id==r.terminal_event_id and out.output_text==r.output_text,'PLAN_RECEIPT_CHANGED')
            receipts.append({'request_id':req.request_id,'grant_digest':grant.digest,'response_sha256':m.sha(r.output_text)})
        require(store.snapshot(wid)==snap and store.events(wid)==ev,'PLAN_REVIEW_FRONTIER_CHANGED')
        return {'slot_id':k,'work_id':wid,'revision':snap.revision,'result_sha256':result['synthesis_sha256'],'decision':result['review']['decision'],'receipts':receipts}
    def drive(self,*,max_steps=64):
        require(type(max_steps) is int and 8<=max_steps<=512,'PLAN_STEP_BOUND')
        a=self.a; used=0; path=[]; visited=set(); k=self.plan.entry
        def finish(reason,**extra):
            return {'reason':reason,'steps_used':used,'path':path,'program_digest':a.scope.digest,'capability_authorized':False,'work_completion':False,**extra}
        with owner(a.store.path.resolve().parent):
            while k is not None:
                owned,allocated,status=self._frontier()
                allowed=visited|{k}
                if k in allocated:
                    review=self._review(k,allocated[k])
                else: review=None
                if review is None:
                    require(set(owned)<=allowed,'PLAN_UNREACHED_CHILD')
                    if max_steps-used<8: return finish('bound_exhausted',next_slot=k)
                    wid=self._ensure_child(k,owned,allocated,status)
                    if wid is None: return finish('budget_exhausted',next_slot=k)
                    p=self.providers[k]
                    h=m.ProgramCognitionHost(a,k,wid,p,s.SynthesisContext(a.store,wid,p),transports=self.transports[k])
                    result=h.drive(max_steps=min(64,max_steps-used)); used+=result['steps_used']
                    if result['reason']!='quiescent': return finish(result['reason'],next_slot=k)
                    review=self._review(k,wid)
                    require(review is not None,'PLAN_QUIESCENT_WITHOUT_REVIEW')
                path.append(review); visited.add(k)
                stage=self.stages[k]; k=stage.on_approve if review['decision']=='approve' else stage.on_reject
            owned,_,_=self._frontier(); require(set(owned)==visited,'PLAN_UNREACHED_CHILD')
            return finish('review_approved_stop' if path[-1]['decision']=='approve' else 'review_rejected_stop')

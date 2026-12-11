"""Native cognition recovery and bounded progression over canonical Work.

Concrete hosts own role routing, transport-specific receipt recovery and Pack
composition. No new authority, lifecycle or transport is introduced here.
"""
from contextlib import closing
import json

from codexia_manual_agent.role_core import (
    CognitionPortRequest, CognitionTransportBridge, RoleAdmission, RoleRunState,
    project_cognition_handoffs, project_role_runs,
)
from codexia_manual_agent.standalone_host import program_authority as j, composition as h
from codexia_manual_agent.standalone_host.native_reservation import NativeReservationMixin, request_cost
from codexia_manual_agent.standalone_host.persistent_cognition import (
    PORT_ID, SingleTurnCognitionAuthority as Ledger, VerifiedTurn,
)
from codexia_manual_agent.standalone_host.pinned_context import Context
from codexia_manual_agent.work_core import WorkState
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from codexia_manual_agent.workflow_orchestration.role_cognition import RoleCognitionMaterializationService as Materializer


def pinned_lane(role):
    rid=role.run.binding.role_id
    j.require(rid in tuple('dw92b-'+stage for stage in ('plan','critique','interpret','review')),'NATIVE_ROLE_SCOPE')
    return 'worker' if rid in ('dw92b-plan','dw92b-interpret') else 'controller'


class PinnedWorkBudgetMixin:
    """Existing pinned role and capability budget accounting."""

    def role_cost(self):
        _,ev=self.view();next_,_,_,_=self.semantic_frontier(ev);j.require(next_['kind']=='role','ROLE_COST_FRONTIER')
        cost={'sends':1}
        if next_['repair'] is not None:cost['repairs']=1
        elif next_['stage']=='plan':cost['cycles']=1
        return cost
    def cap_cost(self,need):return {'dispatches':1,'steps':1}


class NativeProgressionMixin(NativeReservationMixin):
    """Shared product-native grant reconstruction, recovery and drive."""

    def native_lane(self, role):
        raise NotImplementedError

    def recover_saved_turn(self, pending, grant):
        """Read a saved verified turn, or return None. Never send again."""
        raise NotImplementedError

    def check_reservation(self,grant,request,*,active):
        if active:j.require(self.live(),'NATIVE_AUTHORITY_INACTIVE')
        grant.verify_request(request)
        rows=self.journal.events();key=grant.request_id;mat=self.reservation_material(grant)
        intents=[x['data'] for x in rows if x['kind']=='intent' and x['data']['key']==key]
        receipts=[x['data'] for x in rows if x['kind']=='receipt' and x['data']['key']==key]
        expected=dict(reservation_sha256=grant.digest,external_outcome_verified=False)
        j.require(intents==[dict(key=key,request_sha256=j.digest(mat),cost=request_cost(request))] and receipts==[dict(key=key,raw=expected,raw_sha256=j.digest(expected))],'NATIVE_RESERVATION_CHANGED')

    def exact_grant(self,role,events):
        anchors=json.loads(j.canonical(self.scope['anchors']))
        for prior in project_role_runs(events):
            if prior.run.role_run_id==role.run.role_run_id:break
            j.require(prior.state is RoleRunState.COMPLETED,'NATIVE_PREFIX_PENDING')
            req=self.request_for(prior,events);key=self.native_lane(prior);grant=self.make_grant(prior,req,anchors[key])
            hand=next(x for x in project_cognition_handoffs(events) if x.request_id==req.request_id)
            pending=CognitionPortRequest(hand,req);ledger=Ledger(Ledger.ledger_path(self.store,req.request_id),self.store)
            j.require(ledger.read_reserved_grant(pending)==grant,'NATIVE_PRIOR_GRANT_CHANGED');self.check_reservation(grant,req,active=False)
            out=ledger.read_outcome(pending)
            j.require(out is not None and out.outcome_id==prior.terminal_event_id and out.output_text==prior.output_text,'NATIVE_PRIOR_OUTCOME_CHANGED')
            with closing(ledger._connect()) as db:_,_,data,checksum=ledger._load(db)
            j.require(j.sha(data)==checksum,'NATIVE_RECEIPT_DIGEST');turn=VerifiedTurn(**json.loads(data)['turn']);turn.validate(grant)
            anchors[key]=dict(conversation_id=turn.conversation_id,parent_message_id=turn.assistant_message_id,response_sha256=turn.response_sha256)
        else:raise j.Blocked('NATIVE_ROLE_NOT_FOUND')
        req=self.request_for(role,events);a=anchors[self.native_lane(role)]
        return req,self.make_grant(role,req,a),a

    def recover(self):
        snap,ev=self.view();frontier=project_durable_work_yield(self.wid,store=self.store)
        if snap.state is not WorkState.ACTIVE or frontier.kind.value!='none':return False
        for role in project_role_runs(ev):
            if role.state is not RoleRunState.REQUESTED:continue
            hand=next((x for x in project_cognition_handoffs(ev) if x.request_id==role.request_id),None)
            if hand is None:continue
            self.validate_frontier(hand);j.require(hand.port_id==PORT_ID,'NATIVE_RECOVERY_PORT')
            req,grant,_=self.exact_grant(role,ev);pending=CognitionPortRequest(hand,req)
            ledger=Ledger(Ledger.ledger_path(self.store,req.request_id),self.store)
            j.require(ledger.read_reserved_grant(pending)==grant,'NATIVE_RECOVERY_GRANT_CHANGED');self.check_reservation(grant,req,active=False)
            out=ledger.read_outcome(pending)
            if out is None:
                turn=self.recover_saved_turn(pending,grant)
                if turn is not None:out=ledger.record_verified(pending,turn)
            j.require(out is not None,'NATIVE_RECEIPT_MISSING_NO_REPLAY')
            CognitionTransportBridge(self.store).record_outcome(out,port_id=PORT_ID);return True
        return super().recover()

    def drive(self,*,max_steps):
        j.require(type(max_steps) is int and 1<=max_steps<=64,'INVALID_STEP_BOUND');used=0;host=self.composed()
        def result(reason):
            if self.store.snapshot(self.wid).state is WorkState.COMPLETED:self.revoke()
            return dict(reason=reason,steps_used=used,status=host.surface.status(self.wid))
        while used<max_steps:
            frontier=project_durable_work_yield(self.wid,store=self.store)
            if frontier.kind.value!='none':return result('yielded')
            if frontier.snapshot.state is not WorkState.ACTIVE:return result('terminal_non_yield')
            if self.recover():used+=1;continue
            if not self.live():return result('authority_inactive')
            if self.register_one():used+=1;continue
            out=host.drive(self.wid,max_steps=1);used+=out['steps_used']
            if out['reason']=='bound_exhausted':continue
            if out['reason']!='route_missing' or 'role_run_id' not in out:return result(out['reason'])
            if not self.room(self.role_cost()):return result('authority_required')
            ev=self.store.events(self.wid);active=[r for r in project_role_runs(ev) if r.state in (RoleRunState.ACTIVE,RoleRunState.REQUESTED)]
            j.require(len(active)==1 and active[0].run.role_run_id==out['role_run_id'],'NATIVE_ROLE_FRONTIER');role=active[0]
            if role.state is RoleRunState.ACTIVE:
                svc=Materializer(store=self.store,instructions=self.provider,context=Context(self.store,self.wid,self.provider));req=svc.prepare_request(work_id=self.wid,role_run_id=role.run.role_run_id).request
                RoleAdmission(self.store).admit_request(req);used+=1;continue
            port=self.port_for(role)
            out=self.composed((h.CognitionRoute(role.run.binding,PORT_ID,lambda _:port),)).drive(self.wid,max_steps=1);used+=out['steps_used']
            if out['reason']!='bound_exhausted':return result(out['reason'])
        return result('bound_exhausted')

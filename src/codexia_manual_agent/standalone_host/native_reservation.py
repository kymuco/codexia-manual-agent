"""Shared native cognition reservation for journaled product hosts.

Domain-specific context validation is supplied by the concrete host. This
mixin introduces no new authority, transport, or persisted state.
"""
from dataclasses import asdict
from codexia_manual_agent.role_core import CognitionRequest, RoleRunState, project_role_runs
from codexia_manual_agent.workflow_orchestration.role_cognition import RoleCognitionMaterializationService as Materializer
from codexia_manual_agent.standalone_host.pinned_context import Context
from codexia_manual_agent.work_core import WorkState
from codexia_manual_agent.standalone_host import program_authority as j
from codexia_manual_agent.standalone_host.persistent_cognition import (
    PersistentCognitionPort, SingleTurnCognitionAuthority as Ledger, SingleTurnGrant,
)


def request_cost(request):
    ctx=j.strict(request.context,limit=180000);cost={'sends':1}
    if ctx['repair'] is not None:cost['repairs']=1
    elif ctx['stage']=='plan':cost['cycles']=1
    return cost



class NativeRequestMixin:
    """Exact durable request reconstruction and grant binding."""

    def request_for(self,role,events):
        record=Materializer._durable_request_record(events=events,request_id=role.request_id)
        return CognitionRequest.from_durable_dict(record,instructions=self.provider.resolve(role.run.binding),context=Context(self.store,self.wid,self.provider).resolve(role.run.context))

    def reservation_material(self,grant):
        return dict(kind='native-cognition-reservation',grant=asdict(grant),grant_sha256=grant.digest)

    def make_grant(self,role,req,a):
        return SingleTurnGrant.for_request(req,role_id=role.run.binding.role_id,conversation_id=a['conversation_id'],parent_message_id=a['parent_message_id'],expires_unix=self.journal.config['expires'],reasoning_effort=self.scope['reasoning_effort'])


class NativeReservationMixin(NativeRequestMixin):
    """One reservation and no-replay fence for native and reviewed hosts."""

    def validate_native_context(self,role,req,ev):
        raise NotImplementedError

    def port_for(self,role):
        snap,ev=self.view();j.require(role.state is RoleRunState.REQUESTED and role in project_role_runs(ev) and snap.state is WorkState.ACTIVE,'NATIVE_REQUEST_FRONTIER')
        req,grant,anchor=self.exact_grant(role,ev)
        cost=request_cost(req);j.require(cost==self.role_cost() and self.room(cost),'NATIVE_SEND_BUDGET')
        self.validate_native_context(role,req,ev)
        j.require(self.latest(anchor['conversation_id'])==anchor,'NATIVE_ANCHOR_CHANGED')
        # Any pre-existing native grant is recovery-only, even without handoff.
        path=Ledger.ledger_path(self.store,req.request_id);j.require(not path.exists(),'NATIVE_LEDGER_EXISTS_NO_REPLAY')
        mat=self.reservation_material(grant);expected=dict(reservation_sha256=grant.digest,external_outcome_verified=False)
        # A committed reservation is not evidence of an external response.
        j.require(not any(x['kind']=='intent' and x['data']['key']==req.request_id for x in self.journal.events()),'NATIVE_RESERVATION_EXISTS_NO_REPLAY')
        raw=self.journal.effect(req.request_id,mat,cost,lambda _:expected,lambda x:x)
        j.require(raw==expected,'NATIVE_RESERVATION_RECEIPT');self.check_reservation(grant,req,active=True)
        ledger=Ledger.admit(path,self.store,grant,approved_digest=grant.digest);owner=self
        class Guard:
            def send_once(self,actual,prompt):
                j.require(actual==grant,'NATIVE_CHILD_CHANGED');owner.check_reservation(actual,req,active=True)
                j.require(owner.latest(anchor['conversation_id'])==anchor,'NATIVE_ANCHOR_CHANGED')
                owner.check_reservation(actual,req,active=True)
                return owner.transport.send_once(actual,prompt)
        class Port(PersistentCognitionPort):
            def complete(self,request):
                out=super().complete(request);owner.after_native_receipt();return out
        return Port(ledger,Guard())

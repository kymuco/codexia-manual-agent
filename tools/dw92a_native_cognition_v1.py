"""DW9.2A: native cognition on the existing root Work; fixture effects only.
Parent Journal receipts for cognition certify *reservation*, not provider output.
Native single-turn ledgers own verified provider receipts. No second WorkStore,
no Program state machine, no automatic retry or renewal. One trusted owner.
"""
from contextlib import closing
from dataclasses import asdict
import json
import time

from codexia_manual_agent.role_core import (CognitionPortRequest, CognitionRequest,
    CognitionTransportBridge, RoleAdmission, RoleRunState, project_cognition_handoffs,
    project_role_runs)
from codexia_manual_agent.standalone_host.persistent_cognition import (
    PORT_ID, PersistentCognitionPort, SingleTurnCognitionAuthority as Ledger,
    SingleTurnGrant, VerifiedTurn)
from codexia_manual_agent.workflow_orchestration.role_cognition import RoleCognitionMaterializationService as Materializer
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from codexia_manual_agent.work_core import WorkState
from tools import dw92a_fixture_host_v1 as f, dw92a_iterative_work_v1 as p
from tools import dw89_program_v1 as j, dw84_host_composition_v1 as h


def lane(role):
    j.require(role.run.binding.role_id in tuple('dw92a-'+x for x in p.STAGES),'ROLE_SCOPE')
    return 'worker' if role.run.binding.role_id in ('dw92a-plan','dw92a-interpret') else 'controller'


def config_for(store, provider, wid, scope, *, budget, created, expires):
    j.require(provider.profile.contract=='native-smoke-v1','NATIVE_PACK_REQUIRED')
    j.require(set(scope)=={'mode','anchors','transport','reasoning_effort'} and scope['mode'] in ('fixture-transport','supervisor-live'),'NATIVE_SCOPE')
    j.require(scope['reasoning_effort'] in ('medium','high'),'NATIVE_EFFORT')
    a=scope['anchors'];j.require(set(a)=={'worker','controller'},'NATIVE_ANCHORS')
    for x in a.values():
        j.require(set(x)=={'conversation_id','parent_message_id','response_sha256'} and j.hex64(x['response_sha256']) and all(type(v) is str and v.strip()==v and v for v in x.values()),'NATIVE_ANCHOR')
    j.require(a['worker']['conversation_id']!=a['controller']['conversation_id'],'NATIVE_CHAT_COLLISION')
    if scope['mode']=='supervisor-live':
        t=scope['transport'];j.require(set(t)=={'supervisor_file','supervisor_sha256','auth_file'} and j.hex64(t['supervisor_sha256']),'NATIVE_TRANSPORT_SCOPE')
    else:j.require(scope['transport']=={},'FIXTURE_TRANSPORT_SCOPE')
    j.require(budget.sends<=8 and budget.dispatches<=4 and budget.steps<=4 and budget.cycles==2 and budget.repairs==0,'NATIVE_BUDGET')
    cfg=f.Host.configuration(store,provider,wid,budget=budget,created=created,expires=expires)
    cfg['basis_sha256']=j.digest(dict(work_basis=cfg['basis_sha256'],native_scope=scope))
    cfg['registry']=[dict(fixture_only_actions=True,cognition=PORT_ID,capability=f.HOST_ID,scope=scope)]
    return cfg


class NativeHost(f.Host):
    """Finite host composition, not new workflow semantics.
    Transport and exact-anchor lookup are trusted host dependencies.
    """
    def __init__(self,store,provider,wid,journal,*,scope,transport,latest,after_native_receipt=None):
        self.scope=json.loads(j.canonical(scope));self.transport=transport;self.latest=latest
        self.after_native_receipt=after_native_receipt or (lambda:None)
        super().__init__(store,provider,wid,journal,cognition=lambda _: (_ for _ in ()).throw(j.Blocked('FIXTURE_COGNITION_DENIED')))

    def configuration(self,store,provider,wid,*,budget,created,expires):
        return config_for(store,provider,wid,self.scope,budget=budget,created=created,expires=expires)

    @classmethod
    def admit_native(cls,store,provider,wid,config,*,approved_digest,scope,**kw):
        j.require(config==config_for(store,provider,wid,scope,budget=j.Budget(**config['budget']),created=config['created'],expires=config['expires']),'NATIVE_CONFIG_CHANGED')
        j.require(config['created']<=time.time()<config['expires'],'NATIVE_GRANT_EXPIRED')
        ev=store.events(wid);j.require(store.snapshot(wid).state is WorkState.ACTIVE and not project_role_runs(ev),'NATIVE_NOT_FRESH')
        journal=j.Journal(f.Host.ledger_path(store,wid),config,approval=approved_digest)
        return cls(store,provider,wid,journal,scope=scope,**kw)

    def request_for(self,role,events):
        record=Materializer._durable_request_record(events=events,request_id=role.request_id)
        return CognitionRequest.from_durable_dict(record,instructions=self.provider.resolve(role.run.binding),context=p.Context(self.store,self.wid,self.provider).resolve(role.run.context))

    def reservation_material(self,grant):
        return dict(kind='native-cognition-reservation',grant=asdict(grant),grant_sha256=grant.digest)

    def check_reservation(self,grant,*,active):
        if active:j.require(self.live(),'NATIVE_AUTHORITY_INACTIVE')
        rows=self.journal.events();key=grant.request_id;mat=self.reservation_material(grant)
        intents=[x['data'] for x in rows if x['kind']=='intent' and x['data']['key']==key]
        receipts=[x['data'] for x in rows if x['kind']=='receipt' and x['data']['key']==key]
        expected=dict(reservation_sha256=grant.digest,external_outcome_verified=False)
        j.require(intents==[dict(key=key,request_sha256=j.digest(mat),cost={'sends':1})] and receipts==[dict(key=key,raw=expected,raw_sha256=j.digest(expected))],'NATIVE_RESERVATION_CHANGED')

    def exact_grant(self,role,events):
        # Derive anchors from completed canonical roles + their native receipts,
        # never from the mutable latest message alone or from model text.
        anchors=json.loads(j.canonical(self.scope['anchors']))
        for prior in project_role_runs(events):
            if prior.run.role_run_id==role.run.role_run_id:break
            j.require(prior.state is RoleRunState.COMPLETED,'NATIVE_PREFIX_PENDING')
            req=self.request_for(prior,events);key=lane(prior);a=anchors[key]
            expected=self.make_grant(prior,req,a)
            hand=next(x for x in project_cognition_handoffs(events) if x.request_id==req.request_id)
            pending=CognitionPortRequest(hand,req);ledger=Ledger(Ledger.ledger_path(self.store,req.request_id),self.store)
            j.require(ledger.read_reserved_grant(pending)==expected,'NATIVE_PRIOR_GRANT_CHANGED');self.check_reservation(expected,active=False)
            out=ledger.read_outcome(pending)
            j.require(out is not None and out.outcome_id==prior.terminal_event_id and out.output_text==prior.output_text,'NATIVE_PRIOR_OUTCOME_CHANGED')
            with closing(ledger._connect()) as db:_,_,data,checksum=ledger._load(db)
            j.require(p.sha(data)==checksum,'NATIVE_RECEIPT_DIGEST');turn=VerifiedTurn(**json.loads(data)['turn']);turn.validate(expected)
            anchors[key]=dict(conversation_id=turn.conversation_id,parent_message_id=turn.assistant_message_id,response_sha256=turn.response_sha256)
        req=self.request_for(role,events);a=anchors[lane(role)]
        return req,self.make_grant(role,req,a),a

    def make_grant(self,role,req,a):
        return SingleTurnGrant.for_request(req,role_id=role.run.binding.role_id,conversation_id=a['conversation_id'],parent_message_id=a['parent_message_id'],expires_unix=self.journal.config['expires'],reasoning_effort=self.scope['reasoning_effort'])

    def port_for(self,role):
        snap,ev=self.view();j.require(role.state is RoleRunState.REQUESTED and role in project_role_runs(ev) and snap.state is WorkState.ACTIVE,'NATIVE_REQUEST_FRONTIER')
        req,grant,anchor=self.exact_grant(role,ev)
        j.require(self.room({'sends':1}),'NATIVE_SEND_BUDGET')
        j.require(self.latest(anchor['conversation_id'])==anchor,'NATIVE_ANCHOR_CHANGED')
        mat=self.reservation_material(grant)
        expected=dict(reservation_sha256=grant.digest,external_outcome_verified=False)
        raw=self.journal.effect(req.request_id,mat,{'sends':1},lambda _:expected,lambda x:x)
        j.require(raw==expected,'NATIVE_RESERVATION_RECEIPT');self.check_reservation(grant,active=True)
        ledger=Ledger.admit(Ledger.ledger_path(self.store,req.request_id),self.store,grant,approved_digest=grant.digest)
        owner=self
        class Guard:
            def send_once(self,actual,prompt):
                j.require(actual==grant,'NATIVE_CHILD_CHANGED');owner.check_reservation(actual,active=True)
                j.require(owner.latest(anchor['conversation_id'])==anchor,'NATIVE_ANCHOR_CHANGED')
                owner.check_reservation(actual,active=True)
                return owner.transport.send_once(actual,prompt)
        class Port(PersistentCognitionPort):
            def complete(self,request):
                out=super().complete(request);owner.after_native_receipt();return out
        return Port(ledger,Guard())

    def recover(self):
        snap,ev=self.view();frontier=project_durable_work_yield(self.wid,store=self.store)
        if snap.state is not WorkState.ACTIVE or frontier.kind.value!='none':return False
        for role in project_role_runs(ev):
            if role.state is not RoleRunState.REQUESTED:continue
            hand=next((h for h in project_cognition_handoffs(ev) if h.request_id==role.request_id),None)
            if hand is None:continue
            self.validate_frontier(hand);j.require(hand.port_id==PORT_ID,'NATIVE_RECOVERY_PORT')
            req,expected,_=self.exact_grant(role,ev);pending=CognitionPortRequest(hand,req)
            ledger=Ledger(Ledger.ledger_path(self.store,req.request_id),self.store)
            j.require(ledger.read_reserved_grant(pending)==expected,'NATIVE_RECOVERY_GRANT_CHANGED');self.check_reservation(expected,active=False)
            out=ledger.read_outcome(pending);j.require(out is not None,'NATIVE_RECEIPT_MISSING_NO_REPLAY')
            CognitionTransportBridge(self.store).record_outcome(out,port_id=PORT_ID);return True
        return super().recover()

    def composed(self,roles=()):
        return h.ComposedWorkHost(store=self.store,selector=self.provider.selector,plugin_service=self.provider,instructions=self.provider,context=p.Context(self.store,self.wid,self.provider),cognition_routes=roles,
            capability_routes=tuple(h.CapabilityRoute(b,op,f.HOST_ID,lambda n:self if self.room(self.cap_cost(n.need)) else None) for b,op in p.OPERATIONS.items()))

    def drive(self,*,max_steps):
        j.require(type(max_steps) is int and 1<=max_steps<=64,'INVALID_STEP_BOUND');used=0;host=self.composed()
        def result(reason):return dict(reason=reason,steps_used=used,status=host.surface.status(self.wid))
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
            if not self.room({'sends':1}):return result('authority_required')
            ev=self.store.events(self.wid);active=[r for r in project_role_runs(ev) if r.state in (RoleRunState.ACTIVE,RoleRunState.REQUESTED)]
            j.require(len(active)==1 and active[0].run.role_run_id==out['role_run_id'],'NATIVE_ROLE_FRONTIER')
            role=active[0]
            if role.state is RoleRunState.ACTIVE:
                svc=Materializer(store=self.store,instructions=self.provider,context=p.Context(self.store,self.wid,self.provider));req=svc.prepare_request(work_id=self.wid,role_run_id=role.run.role_run_id).request
                RoleAdmission(self.store).admit_request(req);used+=1;continue
            port=self.port_for(role)
            out=self.composed((h.CognitionRoute(role.run.binding,PORT_ID,lambda _:port),)).drive(self.wid,max_steps=1);used+=out['steps_used']
            if out['reason']!='bound_exhausted':return result(out['reason'])
        return result('bound_exhausted')

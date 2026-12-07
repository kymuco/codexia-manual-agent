"""Native cognition adapter for dynamic pinned Work. Injected trusted transport.
No network access, implicit grant renewal, or new semantic state machine here.
"""
from contextlib import closing
import json
import time
from codexia_manual_agent.role_core import (CognitionPortRequest, CognitionTransportBridge, RoleAdmission, RoleRunState, project_cognition_handoffs, project_role_runs)
from codexia_manual_agent.standalone_host.persistent_cognition import (PORT_ID, PersistentCognitionPort, SingleTurnCognitionAuthority as Ledger, VerifiedTurn)
from codexia_manual_agent.workflow_orchestration.role_cognition import RoleCognitionMaterializationService as Materializer
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from codexia_manual_agent.work_core import WorkState
from tools import dw92a_native_cognition_v1 as native, dw92a_iterative_work_v1 as old, dw92b_dynamic_host_v1 as dynamic, dw92b_dynamic_work_v1 as p, dw89_program_v1 as j, dw84_host_composition_v1 as h


def validate_scope(scope):
    j.require(type(scope) is dict and set(scope)=={'mode','anchors','transport','reasoning_effort'} and scope['mode'] in ('fixture-transport','supervisor-live','cwa-unified-live'),'NATIVE_SCOPE')
    j.require(scope['reasoning_effort'] in ('medium','high'),'NATIVE_EFFORT')
    anchors=scope['anchors'];j.require(type(anchors) is dict and set(anchors)=={'worker','controller'},'NATIVE_ANCHORS')
    for a in anchors.values():
        j.require(type(a) is dict and set(a)=={'conversation_id','parent_message_id','response_sha256'} and j.hex64(a['response_sha256']) and all(type(v) is str and v.strip()==v and v for v in a.values()),'NATIVE_ANCHOR')
    j.require(anchors['worker']['conversation_id']!=anchors['controller']['conversation_id'],'NATIVE_CHAT_COLLISION')
    t=scope['transport']
    if scope['mode']=='fixture-transport':j.require(t=={},'FIXTURE_TRANSPORT_SCOPE')
    elif scope['mode']=='cwa-unified-live':
        from tools import dw92d_native_transport_v1 as unified
        unified.validate_settings(t)
    else:j.require(type(t) is dict and set(t)=={'supervisor_file','supervisor_sha256','auth_file'} and j.hex64(t['supervisor_sha256']) and all(type(v) is str and v for v in t.values()),'NATIVE_TRANSPORT_SCOPE')


def config_for(store,provider,wid,root,scope,*,budget,created,expires):
    validate_scope(scope)
    cfg=dynamic.config_for(store,provider,wid,root,budget=budget,created=created,expires=expires)
    cfg['basis_sha256']=j.digest(dict(dynamic_basis=cfg['basis_sha256'],native_scope=scope))
    cfg['registry']=[dict(cfg['registry'][0],cognition=PORT_ID,scope=scope)]
    return cfg


def lane(role):
    rid=role.run.binding.role_id
    j.require(rid in tuple('dw92b-'+stage for stage in p.STAGES),'NATIVE_ROLE_SCOPE')
    return 'worker' if rid in ('dw92b-plan','dw92b-interpret') else 'controller'


def request_cost(request):
    ctx=j.strict(request.context,limit=180000);cost={'sends':1}
    if ctx['repair'] is not None:cost['repairs']=1
    elif ctx['stage']=='plan':cost['cycles']=1
    return cost


class NativeHost(dynamic.Host):
    """Dynamic Pack controls all decisions; parent ledger only authorizes effects."""
    port_id=PORT_ID
    request_for=native.NativeHost.request_for
    reservation_material=native.NativeHost.reservation_material
    make_grant=native.NativeHost.make_grant

    def __init__(self,store,provider,wid,journal,*,root,scope,transport,latest,after_native_receipt=None,**kw):
        self.scope=json.loads(j.canonical(scope));self.transport=transport;self.latest=latest
        self.after_native_receipt=after_native_receipt or (lambda:None)
        super().__init__(store,provider,wid,journal,root=root,cognition=lambda _: (_ for _ in ()).throw(j.Blocked('INJECTED_COGNITION_DENIED')),**kw)

    def configuration(self,store,provider,wid,*,budget,created,expires):
        return config_for(store,provider,wid,self.root,self.scope,budget=budget,created=created,expires=expires)

    @classmethod
    def admit_native(cls,store,provider,wid,config,*,approved_digest,root,scope,**kw):
        j.require(config==config_for(store,provider,wid,root,scope,budget=j.Budget(**config['budget']),created=config['created'],expires=config['expires']),'NATIVE_CONFIG_CHANGED')
        j.require(config['created']<=time.time()<config['expires'],'NATIVE_GRANT_EXPIRED')
        ev=store.events(wid)
        from codexia_manual_agent.capability_core import project_capability_needs
        j.require(store.snapshot(wid).state is WorkState.ACTIVE and not project_role_runs(ev) and not project_capability_needs(ev),'NATIVE_NOT_FRESH')
        journal=j.Journal(cls.ledger_path(store,wid),config,approval=approved_digest)
        return cls(store,provider,wid,journal,root=root,scope=scope,**kw)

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
            req=self.request_for(prior,events);key=lane(prior);grant=self.make_grant(prior,req,anchors[key])
            hand=next(x for x in project_cognition_handoffs(events) if x.request_id==req.request_id)
            pending=CognitionPortRequest(hand,req);ledger=Ledger(Ledger.ledger_path(self.store,req.request_id),self.store)
            j.require(ledger.read_reserved_grant(pending)==grant,'NATIVE_PRIOR_GRANT_CHANGED');self.check_reservation(grant,req,active=False)
            out=ledger.read_outcome(pending)
            j.require(out is not None and out.outcome_id==prior.terminal_event_id and out.output_text==prior.output_text,'NATIVE_PRIOR_OUTCOME_CHANGED')
            with closing(ledger._connect()) as db:_,_,data,checksum=ledger._load(db)
            j.require(old.sha(data)==checksum,'NATIVE_RECEIPT_DIGEST');turn=VerifiedTurn(**json.loads(data)['turn']);turn.validate(grant)
            anchors[key]=dict(conversation_id=turn.conversation_id,parent_message_id=turn.assistant_message_id,response_sha256=turn.response_sha256)
        else:raise j.Blocked('NATIVE_ROLE_NOT_FOUND')
        req=self.request_for(role,events);a=anchors[lane(role)]
        return req,self.make_grant(role,req,a),a

    def port_for(self,role):
        snap,ev=self.view();j.require(role.state is RoleRunState.REQUESTED and role in project_role_runs(ev) and snap.state is WorkState.ACTIVE,'NATIVE_REQUEST_FRONTIER')
        req,grant,anchor=self.exact_grant(role,ev)
        cost=request_cost(req);j.require(cost==self.role_cost() and self.room(cost),'NATIVE_SEND_BUDGET')
        next_,covered,trace,_=self.semantic_frontier(ev)
        j.require(next_['kind']=='role' and role.run.binding==self.provider.roles[p.STAGES.index(next_['stage'])] and req.context==p.material(self.provider.profile,self.wid,trace,next_,covered),'ROLE_CONTEXT_CHANGED')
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
            if out is None and self.scope['mode']=='cwa-unified-live':
                from tools import dw92d_native_transport_v1 as unified
                turn=unified.recover_saved(self.store,pending,grant)
                if turn is not None:out=ledger.record_verified(pending,turn)
            j.require(out is not None,'NATIVE_RECEIPT_MISSING_NO_REPLAY')
            CognitionTransportBridge(self.store).record_outcome(out,port_id=PORT_ID);return True
        return super().recover()

    def composed(self,roles=()):
        return h.ComposedWorkHost(store=self.store,selector=self.provider.selector,plugin_service=self.provider,instructions=self.provider,context=old.Context(self.store,self.wid,self.provider),cognition_routes=roles,capability_routes=tuple(h.CapabilityRoute(b,op,dynamic.HOST_ID,lambda n:self if self.room(self.cap_cost(n.need)) else None) for b,op in p.OPERATIONS.items()))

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
                svc=Materializer(store=self.store,instructions=self.provider,context=old.Context(self.store,self.wid,self.provider));req=svc.prepare_request(work_id=self.wid,role_run_id=role.run.role_run_id).request
                RoleAdmission(self.store).admit_request(req);used+=1;continue
            port=self.port_for(role)
            out=self.composed((h.CognitionRoute(role.run.binding,PORT_ID,lambda _:port),)).drive(self.wid,max_steps=1);used+=out['steps_used']
            if out['reason']!='bound_exhausted':return result(out['reason'])
        return result('bound_exhausted')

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
from codexia_manual_agent.standalone_host.native_reservation import NativeReservationMixin, request_cost
from codexia_manual_agent.standalone_host.native_progression import NativeProgressionMixin
from codexia_manual_agent.standalone_host.pinned_context import Context
from codexia_manual_agent.standalone_host import program_authority as j, composition as h
from tools import dw92b_dynamic_host_v1 as dynamic, dw92b_dynamic_work_v1 as p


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




class NativeHost(NativeProgressionMixin, dynamic.Host):
    """Dynamic Pack controls all decisions; parent ledger only authorizes effects."""
    port_id=PORT_ID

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

    native_lane=staticmethod(lane)

    def validate_native_context(self,role,req,ev):
        next_,covered,trace,_=self.semantic_frontier(ev)
        j.require(next_['kind']=='role' and role.run.binding==self.provider.roles[p.STAGES.index(next_['stage'])] and req.context==p.material(self.provider.profile,self.wid,trace,next_,covered),'ROLE_CONTEXT_CHANGED')

    def recover_saved_turn(self,pending,grant):
        if self.scope['mode']=='cwa-unified-live':
            from tools import dw92d_native_transport_v1 as unified
            return unified.recover_saved(self.store,pending,grant)
        return None

    def composed(self,roles=()):
        return h.ComposedWorkHost(store=self.store,selector=self.provider.selector,plugin_service=self.provider,instructions=self.provider,context=Context(self.store,self.wid,self.provider),cognition_routes=roles,capability_routes=tuple(h.CapabilityRoute(b,op,dynamic.HOST_ID,lambda n:self if self.room(self.cap_cost(n.need)) else None) for b,op in p.OPERATIONS.items()))


"""DW8.5.1: receipt-only recovery of an existing Unified Work. No new grants/effects."""
from dataclasses import asdict
from tools import dw84_unified_research_v1 as u
from tools import dw83a_cognition_recovery_v1 as cr
from codexia_manual_agent.role_core import CognitionPortRequest
from codexia_manual_agent.workflow_orchestration.work_yield import project_durable_work_yield

p,g=u.p,u.g
pub,rep,ci,d,o,a=u.r.pub,u.r.rep,u.ci,u.d,u.o,u.a

class RecoveryStop(RuntimeError): pass

def require(ok,reason):
    if not ok: raise RecoveryStop(reason)

class NoRemote:
    def call(self,*args,**kwargs): raise RecoveryStop('RECOVERY_REMOTE_CALL_DENIED')
    def download(self,*args,**kwargs): raise RecoveryStop('RECOVERY_DOWNLOAD_DENIED')

class ReceiptRecovery:
    def __init__(self,authority):
        require(type(authority) is u.UnifiedAuthority,'UNIFIED_AUTHORITY_REQUIRED')
        self.auth=authority

    def reservation(self,kind,rid,binding,digest):
        rows=self.auth.status()['reservations']
        require([r for r in rows if r['request_id']==rid]==[dict(request_id=rid,kind=kind,binding_digest=binding,child_digest=digest)],'EXACT_EXISTING_RESERVATION_REQUIRED')

    def capability(self,ev,n,hand):
        auth=self.auth; grant=auth.grant; store=auth.store; need=n.need
        common=dict(work_id=grant.work_id,need_digest=need.need_digest); params=dict(need.parameters)
        path=dict(store_path=grant.store_path); gd=dict(gate_directory=str(auth.directory)); expiry=dict(expires_unix=grant.expires_unix)
        api=NoRemote(); kw=dict(store=store,api=api); extra={}
        if (need.binding,need.operation)==(pub.BINDING,pub.OPERATION):
            child=pub.PublicationGrant(**common,**params,**path,**gd,**expiry); kind='publish'; cls=pub.GitHubDraftPublicationPort
        elif (need.binding,need.operation)==(rep.BINDING,rep.OPERATION):
            child=rep.RepairGrant(**common,**params,**path,**gd,**expiry); kind='repair'; cls=rep.GitHubCIRepairPort
            failed,fp,w,c=auth._repair_source(ev,u.project_role_runs(ev),u.project_capability_needs(ev))
            extra=dict(worker_text=w.response_text,worker_id=w.assistant_message_id,controller_id=c.assistant_message_id)
        elif (need.binding,need.operation)==(d.BINDING,d.OPERATION):
            child=d.DispatchGrant(**common,**params,**path,**expiry); kind='dispatch'; cls=u.research.DistinctDispatchPort
        elif (need.binding,need.operation)==(ci.BINDING,ci.OPERATION):
            child=ci.ObservationScope(**common,**params); kind='observe'; cls=ci.GitHubCIObservationPort; extra=gd
        elif (need.binding,need.operation)==(o.BINDING,o.OPERATION):
            child=o.RunObservationScope(**common,**params,**path); kind='observe'; cls=o.GitHubRunObservationPort
        elif (need.binding,need.operation)==(a.BINDING,a.OPERATION):
            child=a.ArtifactEvidenceScope(**common,**params,**path); kind='artifact'; cls=a.GitHubArtifactEvidencePort
        else: raise RecoveryStop('NO_RECEIPT_RECOVERY_ROUTE')
        digest=child.digest if kind in ('publish','repair','dispatch') else p.sha(p.canonical(asdict(child)))
        self.reservation(kind,need.need_id,need.need_digest,digest)
        require(hand.host_id==cls.host_id,'RECOVERY_HOST_CHANGED')
        port=cls(**kw,**extra,**(dict(grant=child,approved_digest=digest) if kind in ('publish','repair','dispatch') else dict(scope=child)))
        request=u.CapabilityHostRequest(need=n,handoff=hand)
        # These ports already validate the exact handoff, admission and receipt.
        # NoRemote prevents fallback readback if receipt absent.
        result=port.recover(request)
        require(result.need==need and result.state is u.CapabilityNeedState.SUCCEEDED,'RECOVERY_OUTCOME_CHANGED')
        return need.need_id

    def cognition(self,ev,role,hand):
        auth=self.auth; store=auth.store; grant=auth.grant
        svc=u.RoleCognitionMaterializationService(store=store,instructions=auth.provider,context=u.UnifiedContext(store,grant.work_id,auth.provider))
        req=svc.rematerialize_request(work_id=grant.work_id,role_run_id=role.run.role_run_id).request
        pending=CognitionPortRequest(hand,req)
        ledger=u.SingleTurnCognitionAuthority(u.SingleTurnCognitionAuthority.ledger_path(store,req.request_id),store)
        child=ledger.read_reserved_grant(pending)
        kind,conv,seed=('worker',grant.worker_conversation,grant.worker_parent) if role.run.binding.role_id==p.WORKER else ('controller',grant.controller_conversation,grant.controller_parent)
        parent=auth._parent(ev,role,kind,conv,seed)
        expected=u.SingleTurnGrant.for_request(req,role_id=role.run.binding.role_id,conversation_id=conv,parent_message_id=parent,expires_unix=grant.expires_unix,reasoning_effort=grant.reasoning_effort)
        require(child==expected and hand.port_id==u.PORT_ID,'RECOVERY_COGNITION_BINDING_CHANGED')
        self.reservation(kind,req.request_id,req.request_digest,child.digest)
        require(ledger.read_outcome(pending) is not None,'COGNITION_RECEIPT_MISSING')
        result=cr.reconcile(store=store,request=req,authority=ledger,client=None)
        require(result.state is u.RoleRunState.COMPLETED,'RECOVERY_ROLE_NOT_COMPLETED')
        return req.request_id

    def recover(self):
        auth=self.auth; store=auth.store; wid=auth.grant.work_id
        ev=auth._view(active=False); snap=store.snapshot(wid); status=auth.status()
        frontier=project_durable_work_yield(wid,store=store)
        require(frontier.snapshot==snap and len(ev)==snap.revision,'RECOVERY_FRONTIER_CHANGED')
        if snap.state is not u.WorkState.ACTIVE or frontier.kind.value!='none': return dict(reason='not_active',revision=snap.revision)
        caps=[n for n in u.project_capability_needs(ev) if n.state is u.CapabilityNeedState.PENDING]
        roles=[r for r in u.project_role_runs(ev) if r.state in (u.RoleRunState.ACTIVE,u.RoleRunState.REQUESTED)]
        require(len(caps)+len(roles)<=1,'MULTIPLE_UNRESOLVED_LANES')
        hand=None
        if caps: hand=next((h for h in u.project_capability_handoffs(ev) if h.need_id==caps[0].need.need_id),None)
        elif roles: hand=next((h for h in u.project_cognition_handoffs(ev) if h.request_id==roles[0].request_id),None)
        if hand is None: return dict(reason='no_handoff',revision=snap.revision)
        require(store.snapshot(wid)==snap and snap.last_event_digest==hand.to_event().event_digest,'RECOVERY_FRONTIER_MOVED')
        rid=self.capability(ev,caps[0],hand) if caps else self.cognition(ev,roles[0],hand)
        final=store.snapshot(wid)
        after=auth.status()
        require(final.revision==snap.revision+1 and after['goal_digest']==status['goal_digest'] and after['reservations']==status['reservations'],'RECOVERY_UNEXPECTED_EFFECT')
        return dict(reason='recovered',request_id=rid,revision_before=snap.revision,revision=final.revision)

class RecoveringDriver:
    """Finite caller of existing UnifiedDriver; receipt recovery is a separate step."""
    def __init__(self,authority,*,transports,apis):
        self.auth=authority; self.driver=u.UnifiedDriver(authority,transports=transports,apis=apis)
    def drive(self,*,max_steps):
        require(type(max_steps) is int and 1<=max_steps<=64,'INVALID_STEP_BOUND')
        recovered=ReceiptRecovery(self.auth).recover(); status=self.auth.status()
        used=int(recovered['reason']=='recovered')
        if recovered['reason']=='not_active':
            return dict(reason='not_active',steps_used=used,recovery=recovered)
        if status['revoked'] or status['expired']:
            return dict(reason='authority_inactive',steps_used=used,recovery=recovered)
        if used==max_steps: return dict(reason='bound_exhausted',steps_used=used,recovery=recovered)
        out=self.driver.drive(max_steps=max_steps-used)
        return {**out,'steps_used':out['steps_used']+used,'recovery':recovered}

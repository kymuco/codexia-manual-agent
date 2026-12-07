"""DW8.5.2: bounded external readback of existing admitted effects.
Trusted single owner must stop the original sender before reconciliation.
No new effect authority, no search for unacknowledged runs, no downloads.
"""
from dataclasses import asdict
from tools import dw85_receipt_recovery_v1 as local
from codexia_manual_agent.role_core import CognitionPortRequest
u,p,g,cr=local.u,local.p,local.g,local.cr
pub,rep,ci,d,o,a=local.pub,local.rep,local.ci,local.d,local.o,local.a
require,NoRemote,RecoveryStop=local.require,local.NoRemote,local.RecoveryStop

class BoundedGitHubRead:
    def __init__(self,repository,factory):
        self.repository=repository; self.factory=factory; self._api=None; self.calls=0
    def call(self,method,endpoint,body=None,**kwargs):
        require(method=='GET' and body is None and isinstance(endpoint,str) and endpoint.startswith('repos/'+self.repository+'/'),'EXTERNAL_READ_SCOPE_DENIED')
        require(set(kwargs)<= {'not_found'} and self.calls<16,'EXTERNAL_READ_BUDGET_EXHAUSTED')
        self.calls+=1
        if self._api is None: self._api=self.factory()
        return self._api.call(method,endpoint,body,**kwargs)

class BoundedHistoryRead:
    def __init__(self,conversation,client): self.conversation=conversation; self._client=client; self.calls=0
    def get_messages(self,chat_id,*,limit,roles,include_empty):
        require(chat_id==self.conversation and limit in (10,40,80) and roles==('user','assistant') and include_empty is False,'HISTORY_READ_SCOPE_DENIED')
        require(self.calls<3,'HISTORY_READ_BUDGET_EXHAUSTED'); self.calls+=1
        return self._client.get_messages(chat_id,limit=limit,roles=roles,include_empty=include_empty)

class ExternalRecovery(local.ReceiptRecovery):
    """Use the exact DW8.5.1 frontier and reservation checks, with readback opt-in."""
    def __init__(self,authority,*,read_apis,history_client=None):
        super().__init__(authority)
        require(set(read_apis)<= {pub.OPERATION,rep.OPERATION,d.OPERATION},'UNSUPPORTED_EXTERNAL_READ_ROUTE')
        self.read_apis=dict(read_apis); self.history_client=history_client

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
        # Only these ports have a reviewed external reconciliation path.
        # The underlying transport is constructed lazily, after local checks.
        if kind in ('publish','repair','dispatch'):
            factory=self.read_apis.get(need.operation)
            if factory is not None:
                port.api=BoundedGitHubRead(child.repository,lambda:factory(child))
        request=u.CapabilityHostRequest(need=n,handoff=hand)
        # These ports already validate the exact handoff, admission and receipt.
        # Other routes remain receipt-only.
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
        client=None
        if ledger.read_outcome(pending) is None:
            require(self.history_client is not None,'COGNITION_RECEIPT_MISSING')
            client=BoundedHistoryRead(conv,self.history_client)
        result=cr.reconcile(store=store,request=req,authority=ledger,client=client)
        require(result.state is u.RoleRunState.COMPLETED,'RECOVERY_ROLE_NOT_COMPLETED')
        return req.request_id

class ReconcilingDriver:
    """Finite caller of existing UnifiedDriver; read-only reconciliation is a separate step."""
    def __init__(self,authority,*,transports,apis,read_apis,history_client=None):
        self.recovery=ExternalRecovery(authority,read_apis=read_apis,history_client=history_client)
        self.auth=authority; self.driver=u.UnifiedDriver(authority,transports=transports,apis=apis)
    def drive(self,*,max_steps):
        require(type(max_steps) is int and 1<=max_steps<=64,'INVALID_STEP_BOUND')
        recovered=self.recovery.recover(); status=self.auth.status()
        used=int(recovered['reason']=='recovered')
        if recovered['reason']=='not_active':
            return dict(reason='not_active',steps_used=used,recovery=recovered)
        if status['revoked'] or status['expired']:
            return dict(reason='authority_inactive',steps_used=used,recovery=recovered)
        if used==max_steps: return dict(reason='bound_exhausted',steps_used=used,recovery=recovered)
        out=self.driver.drive(max_steps=max_steps-used)
        return {**out,'steps_used':out['steps_used']+used,'recovery':recovered}

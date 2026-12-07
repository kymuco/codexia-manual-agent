"""Bounded deterministic evidence criterion over the existing delegated probe.
No new external authority or scheduler. Only the exact smoke objective is supported.
"""
from __future__ import annotations
import hashlib
import json
from codexia_manual_agent.artifact_core import ArtifactRef, project_artifact_refs
from codexia_manual_agent.capability_core import (CapabilityHostRequest, CapabilityNeedSnapshot, CapabilityNeedState, project_capability_needs, project_capability_handoff)
from codexia_manual_agent.completion_core import CompletionClaim, CompletionCriterionResult
from codexia_manual_agent.evidence_core import EvidenceRef, EvidenceAdmission, project_evidence_refs
from codexia_manual_agent.pack_core import PackBinding, PackMemberBinding, PackMemberKind
from codexia_manual_agent.workflow_core import WorkflowBinding
from codexia_manual_agent.standalone_work import StandaloneWorkSelector
from tools import dw84_delegated_probe_pack_v1 as p, dw84_goal_authority_v1 as g, dw84_host_composition_v1 as h
from tools import dw83c_artifact_evidence_v1 as a, dw83c_workflow_dispatch_v1 as d, dw83c_run_observation_v1 as o

VERSION='1.1.0'
PROVIDER='codexia:verified-probe@1.1.0'
OBJECTIVE='Verify the remote sum of squares of integers 1 through 10 with exact run-bound report.json evidence.'
SUMMARY='Verified the exact run-bound report for sum of squares 1 through 10 = 385.'
POLICY='codexia.dw83c4.remote-smoke.v1: exact sorted-key JSON + LF; report.json only; one run; first attempt; sum squares 1..10'


def basis(caps,scope):
    """Pure criterion input: exact verified byte manifest of the expected report.
    Local receipt and ZIP are independently rechecked by the host before recording refs.
    """
    p.require(len(caps)>=3 and len(caps)<=scope.max_observations+2 and all(n.state is CapabilityNeedState.SUCCEEDED and n.outcome is not None for n in caps),'INCOMPLETE_PROBE_EVIDENCE')
    dispatch,*observations,artifact=caps
    p.require(dispatch.need.binding==d.BINDING and dispatch.need.operation==d.OPERATION and dict(dispatch.need.parameters) in scope.candidates,'DISPATCH_BINDING_CHANGED')
    ds=dispatch.outcome.observation
    p.require(ds['kind']=='workflow-dispatch' and ds['run_identity_verified'] is True and dict(ds['scope'])==dict(dispatch.need.parameters) and type(ds['run_id']) is int and ds['run_id']>0 and ds['run_attempt']==1,'DISPATCH_OUTCOME_INVALID')
    op=dict(dispatch_need_id=dispatch.need.need_id,dispatch_outcome_id=dispatch.outcome.outcome_id,dispatch_outcome_digest=dispatch.outcome.outcome_digest,repository=ds['scope']['repository'],run_id=ds['run_id'],run_attempt=1)
    for i,n in enumerate(observations):
        ob=n.outcome.observation
        p.require(n.need.binding==o.BINDING and n.need.operation==o.OPERATION and dict(n.need.parameters)==op and ob['kind']=='workflow-run-observation' and dict(ob['scope'])==op and dict(ob['dispatch_scope'])==dict(ds['scope']),'OBSERVATION_BINDING_CHANGED')
        p.require(ob['terminal'] is (i==len(observations)-1),'OBSERVATION_ORDER_CHANGED')
    last=observations[-1]; ob=last.outcome.observation
    p.require(dict(ob['run'])=={'status':'completed','conclusion':'success'} and ob['jobs_observed'] is True and len(ob['jobs'])==1 and ob['jobs'][0]['name']=='compute' and ob['jobs'][0]['conclusion']=='success','COMPUTE_NOT_SUCCESSFUL')
    params=dict(observation_need_id=last.need.need_id,observation_outcome_id=last.outcome.outcome_id,observation_outcome_digest=last.outcome.outcome_digest,repository=op['repository'],run_id=op['run_id'],run_attempt=1,artifact_name=scope.artifact_name,max_archive_bytes=scope.max_archive_bytes,max_uncompressed_bytes=scope.max_uncompressed_bytes,max_members=scope.max_members)
    ao=artifact.outcome.observation
    p.require(artifact.need.binding==a.BINDING and artifact.need.operation==a.OPERATION and dict(artifact.need.parameters)==params and ao['kind']=='workflow-artifact-evidence' and dict(ao['scope'])==params and dict(ao['dispatch_scope'])==dict(ds['scope']) and ao['artifact_bytes_verified'] is True and ao['domain_evidence_verified'] is False and ao['completion_authorized'] is False,'ARTIFACT_BINDING_CHANGED')
    report=dict(schema='codexia.dw83c4.remote-smoke.v1',values=list(range(1,11)),sum_of_squares=sum(i*i for i in range(1,11)),head_sha=ds['scope']['head_sha'],run_id=ds['run_id'],run_attempt=1)
    raw=(json.dumps(report,sort_keys=True)+'\n').encode('utf-8')
    p.require([dict(m) for m in ao['members']]==[dict(path='report.json',bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())],'DOMAIN_REPORT_MISMATCH')
    ref=ArtifactRef.from_dict(ao['artifact_ref'])
    p.require(ref.content_sha256==ao['metadata']['sha256'] and ref.size_bytes==ao['metadata']['bytes'],'ARTIFACT_METADATA_CHANGED')
    evidence=EvidenceRef.create(evidence_id=artifact.outcome.outcome_id,evidence_digest=artifact.outcome.outcome_digest,evidence_kind='github-artifact-evidence',locator=f'work-event://{artifact.need.work_id}/{artifact.outcome.outcome_id}')
    return ref,evidence


class VerifiedProbeProvider(p.ProbeProvider):
    """New version/identity, never retrofits completion onto an old Work."""
    def __init__(self,scope):
        super().__init__(scope)
        self.binding=WorkflowBinding.create(workflow_id='codexia:verified-probe',version=VERSION,definition_digest=p.sha(POLICY))
        members=tuple(m for m in self.pack.members if m.kind!=PackMemberKind.WORKFLOW)+(PackMemberBinding.create(kind=PackMemberKind.WORKFLOW,semantic_id=self.binding.workflow_id,version=VERSION,binding_digest=self.binding.binding_digest),)
        self.pack=PackBinding.create(pack_id='codexia:verified-probe-pack',version=VERSION,definition_digest=p.sha(p.canonical({'policy':POLICY,'objective':OBJECTIVE,'scope':scope.to_dict()})),members=members)
        self.selector=StandaloneWorkSelector(PROVIDER,self.binding.workflow_id,VERSION)
    def get(self,ref):
        p.require(ref==PROVIDER,'UNKNOWN_PROVIDER'); return self
    def propose(self,c):
        p.require(c.work.work.objective==OBJECTIVE,'OBJECTIVE_OUTSIDE_COMPLETION_POLICY')
        candidate=super().propose(c)
        if candidate is not None: return candidate
        if not c.capabilities or c.capabilities[-1].need.binding!=a.BINDING or c.capabilities[-1].state is not CapabilityNeedState.SUCCEEDED: return None
        if not c.artifacts or not c.evidence_refs: return None
        ref,evidence=basis(c.capabilities,self.scope)
        p.require(c.artifacts==(ref,) and c.evidence_refs==(evidence,),'COMPLETION_BASIS_CHANGED')
        return CompletionClaim.create(snapshot=c.work,workflow=c.workflow,pack_binding=c.pack_binding,summary=SUMMARY,artifact_refs=(ref,),evidence_refs=(evidence,))
    def codexia_completion_criterion(self,raw):
        p.require(raw==self.binding.to_dict(),'WORKFLOW_CHANGED'); return Criterion(self.binding,self.scope)


class Criterion:
    def __init__(self,binding,scope): self.binding,self.scope=binding,scope
    def evaluate(self,c):
        try:
            p.require(c.work.work.objective==OBJECTIVE,'OBJECTIVE_OUTSIDE_COMPLETION_POLICY')
            ref,evidence=basis(c.capabilities,self.scope)
            p.require(c.claim.summary==SUMMARY and c.claim.artifact_refs==(ref,) and c.claim.evidence_refs==(evidence,) and not c.claim.child_completion_refs,'COMPLETION_BASIS_CHANGED')
        except (p.PackStop,KeyError,TypeError,ValueError) as exc:
            return CompletionCriterionResult(accepted=False,reason='Deterministic probe criterion rejected: '+str(exc)[:512])
        return CompletionCriterionResult(accepted=True,reason='Exact verified report manifest and canonical basis satisfy the pinned smoke objective.')


class VerifiedProbe:
    """Finite composition: register local evidence, then let Gen2 admit completion.
    No new permissions are derived here; recovery of pending handoffs stays explicit.
    """
    def __init__(self,authority,*,transports,apis):
        p.require(isinstance(authority.provider,VerifiedProbeProvider),'VERIFIED_PACK_REQUIRED')
        self.authority=authority; self.driver=g.AuthorizedProbe(authority,transports=transports,apis=apis)
    def drive(self,*,max_steps):
        p.require(type(max_steps) is int and 1<=max_steps<=64,'INVALID_STEP_BOUND')
        auth=self.authority; store=auth.store; wid=auth.grant.work_id; provider=auth.provider
        # Never let a ready-to-claim active Work bypass local revalidation on reopen.
        used=0
        def local():
            ev=auth._view(); caps=project_capability_needs(ev)
            if not caps or caps[-1].need.binding!=a.BINDING or caps[-1].state is not CapabilityNeedState.SUCCEEDED: return None
            n=caps[-1]; handoff=project_capability_handoff(ev,n.need.need_id)
            rows=auth.status()['reservations']
            scope=a.ArtifactEvidenceScope(work_id=wid,need_digest=n.need.need_digest,store_path=auth.grant.store_path,**dict(n.need.parameters))
            from dataclasses import asdict
            p.require(any(r['kind']=='artifact' and r['request_id']==n.need.need_id and r['binding_digest']==n.need.need_digest and r['child_digest']==p.sha(p.canonical(asdict(scope))) for r in rows),'ARTIFACT_RESERVATION_MISSING')
            p.require(handoff is not None and handoff.host_id==a.HOST_ID,'ARTIFACT_HANDOFF_MISSING')
            port=a.GitHubArtifactEvidencePort(store=store,scope=scope,api=None)
            request=CapabilityHostRequest(need=CapabilityNeedSnapshot(n.need,CapabilityNeedState.PENDING,None),handoff=handoff)
            p.require(port.recover(request)==n,'ARTIFACT_RECOVERY_CHANGED')
            return ev,port,request,basis(caps,provider.scope)
        host=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider,instructions=provider,context=p.ProbeContext(store,wid,provider))
        def result(reason): return dict(reason=reason,steps_used=used,status=host.surface.status(wid))
        from codexia_manual_agent.work_core import WorkState
        if store.snapshot(wid).state is not WorkState.ACTIVE: return result('terminal_non_yield')
        initial=local()
        if initial is None:
            out=self.driver.drive(max_steps=max_steps); used=out['steps_used']
            if out['reason']!='quiescent': return out
        current=local()
        if current is None: return result('quiescent')
        ev,port,request,(ref,evidence)=current
        if ref not in project_artifact_refs(ev):
            if used>=max_steps: return result('bound_exhausted')
            p.require(port.record_artifact(request)==ref,'ARTIFACT_REGISTRATION_CHANGED'); used+=1
        if evidence not in project_evidence_refs(store.events(wid)):
            if used>=max_steps: return result('bound_exhausted')
            EvidenceAdmission(store).record(store.snapshot(wid),evidence); used+=1
        if used>=max_steps: return result('bound_exhausted')
        advanced=host.drive(wid,max_steps=max_steps-used)
        return {**advanced,'steps_used':used+advanced['steps_used']}

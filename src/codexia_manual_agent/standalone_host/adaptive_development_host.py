"""Compose reviewed draft development with native cognition and a trusted GitHub port.
One owner, one Work, at most two isolated publications. External effects are separately fenced.
"""
from dataclasses import asdict
import json
import time
from codexia_manual_agent.capability_core import CapabilityNeedState,project_capability_needs
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.role_core import RoleRunState,project_role_runs
from codexia_manual_agent.evidence_core import project_evidence_refs
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from codexia_manual_agent.standalone_host import adaptive_quality_judgment as quality
from codexia_manual_agent.work_core import SqliteWorkStore,WorkState
from codexia_manual_agent.workflow_core import project_workflow_runs
from codexia_manual_agent.standalone_host import native_scope as native, program_authority as j, reviewed_projection as old
from codexia_manual_agent.standalone_host import adaptive_development_pack as p, adaptive_development_ports as execution
from codexia_manual_agent.standalone_host.persistent_cognition import PORT_ID

from codexia_manual_agent.standalone_host.reviewed_host import ReviewedWorkHost

HOST_ID='dw92b.adaptive-draft.capability.v1'


def config_for(store,provider,wid,scope,effect_mode,*,budget,created,expires):
    native.validate_scope(scope);j.require(type(provider) is p.Provider and effect_mode in ('fixture-api','github-live'),'EXEC_PROVIDER_REQUIRED')
    j.require((effect_mode=='fixture-api' and scope['mode']=='fixture-transport') or (effect_mode=='github-live' and scope['mode']=='cwa-unified-live'),'ADAPTIVE_COGNITION_SCOPE')
    snap=store.snapshot(wid);ev=store.events(wid);runs=project_workflow_runs(ev)
    j.require(len(runs)==1 and project_workflow_pack_binding(ev,runs[0].run.workflow_run_id).pack==provider.pack and snap.work.objective==provider.profile.objective,'EXEC_PACK_CHANGED')
    j.require(budget.cycles<=provider.profile.max_rounds and budget.sends<=16 and budget.dispatches<=7 and budget.steps<=7 and budget.repairs<=8,'EXEC_BUDGET')
    return dict(schema='codexia.dw89.program.v1',objective=snap.work.objective,basis_sha256=j.digest(dict(work=snap.work.work_digest,pack=provider.pack.binding_digest,workflow=runs[0].run.run_digest,store=str(store.path.resolve()),scope=scope)),registry=[dict(cognition=PORT_ID,capability=HOST_ID,profile=provider.profile.manifest,scope=scope,effect_mode=effect_mode,branches=[execution.branch_for(execution.slot_for(wid,r)) for r in range(provider.profile.max_rounds)],max_writes=provider.profile.max_rounds*(len(provider.profile.git.edit_paths)+4),draft_only=True,merge=False,ci_may_execute_candidate=True)],budget=asdict(budget),created=created,expires=expires)


class Host(ReviewedWorkHost):
    host_id=HOST_ID
    contract=p
    def __init__(self,store,provider,wid,journal,*,scope,transport,latest,effect_mode,api,sleep=time.sleep,after_receipt=None,after_native_receipt=None,saved_turn_reader=None):
        j.require(type(store) is SqliteWorkStore and type(provider) is p.Provider,'EXEC_HOST_REQUIRED')
        self.store,self.provider,self.wid,self.journal=store,provider,wid,journal
        self.scope=json.loads(j.canonical(scope));self.transport=transport;self.latest=latest;self.effect_mode=effect_mode
        j.require((effect_mode=='fixture-api' and scope['mode']=='fixture-transport' and not isinstance(api,(execution.GhApi,execution.prior.GhApi))) or (effect_mode=='github-live' and scope['mode']=='cwa-unified-live' and type(api) is execution.GhApi and api.prefix=='repos/'+provider.profile.git.repository),'ADAPTIVE_API_MODE')
        self.external=execution.Port(provider.profile.git,provider.profile.execution,api,sleep=sleep)
        self.after_receipt=after_receipt or (lambda kind:None);self.after_native_receipt=after_native_receipt or (lambda:None)
        self.saved_turn_reader=saved_turn_reader
        j.require(journal.path.resolve()==self.ledger_path(store,wid),'EXEC_LEDGER_PATH');self.view()
    @staticmethod
    def ledger_path(store,wid):return store.path.resolve().with_name(store.path.name+'.dw92b-adaptive-'+old.sha(wid)+'.sqlite3')
    def configuration(self,store,provider,wid,*,budget,created,expires):return config_for(store,provider,wid,self.scope,self.effect_mode,budget=budget,created=created,expires=expires)
    @classmethod
    def admit_native(cls,store,provider,wid,config,*,approved_digest,scope,effect_mode,**kw):
        j.require(config==config_for(store,provider,wid,scope,effect_mode,budget=j.Budget(**config['budget']),created=config['created'],expires=config['expires']),'EXEC_GRANT_CHANGED')
        j.require(config['created']<=time.time()<config['expires'],'EXEC_GRANT_EXPIRED')
        ev=store.events(wid);j.require(store.snapshot(wid).state is WorkState.ACTIVE and not project_role_runs(ev) and not project_capability_needs(ev),'EXEC_NOT_FRESH')
        journal=j.Journal(cls.ledger_path(store,wid),config,approval=approved_digest)
        return cls(store,provider,wid,journal,scope=scope,effect_mode=effect_mode,**kw)
    def revoke(self):return self.journal.stop('DEVELOPMENT_REVOKED')
    def drive(self,*,max_steps):
        out=super().drive(max_steps=max_steps)
        if not self.provider.profile.quality_revision:return out
        snap,ev=self.view()
        if snap.state is not WorkState.ACTIVE or project_durable_work_yield(self.wid,store=self.store).kind.value!='none':return out
        roles=project_role_runs(ev);caps=project_capability_needs(ev)
        # Do not manufacture a settled stop while an effect or evidence is unresolved.
        if any(r.state is not RoleRunState.COMPLETED for r in roles) or any(n.state is not CapabilityNeedState.SUCCEEDED for n in caps):return out
        if project_evidence_refs(ev)!=tuple(p.dynamic.evidence(n) for n in caps):return out
        next_,_,_,_=self.semantic_frontier(ev)
        if next_['kind']!='blocked':return out
        rows=self.journal.events();reason=next_['reason'];j.require(reason in quality.BLOCKERS,'QUALITY_BLOCKER_UNKNOWN')
        intents={x['data']['key'] for x in rows if x['kind']=='intent'}
        receipts={x['data']['key'] for x in rows if x['kind']=='receipt'}
        if intents!=receipts:return out
        if rows[-1]['kind']=='stop':
            if rows[-1]['data']['reason']!=reason:return out
        elif self.live():self.journal.stop(reason)
        else:return out
        return dict(out,reason='operational_blocked',blocker=reason)
    def execute_capability(self,need,params,ev,guard,checkpoint):
        profile=self.provider.profile
        if need.binding==p.ACTION:obs=p.observation(profile,params)
        elif need.binding==p.PUBLISH:
            obs=self.external.publish(params['slot'],profile.basis,params['proposal'],params['candidate'],guard=guard,checkpoint=checkpoint)
        elif need.binding==p.CI:obs=self.external.observe(params['slot'],params['publication'],guard=guard)
        else:
            j.require(need.binding==p.SEAL,'EXEC_BINDING')
            previous=[x for x in project_capability_needs(ev) if x.state is CapabilityNeedState.SUCCEEDED]
            pubs=[old.plain(x.outcome.observation) for x in previous if x.need.binding==p.PUBLISH];cis=[old.plain(x.outcome.observation) for x in previous if x.need.binding==p.CI]
            j.require(len(pubs)==len(cis) and 1<=len(pubs)<=2 and j.digest(pubs[-1])==params['publication_sha256'] and j.digest(cis[-1])==params['ci_sha256'],'EXEC_SEAL_BINDING')
            j.require(self.external.observe(params['slot'],pubs[-1],guard=guard)==cis[-1],'EXEC_FINAL_READBACK_CHANGED')
            obs=p.seal(params)
        return obs
    def verify_effect(self,n,out):
        if n.need.binding==p.PUBLISH:
            params=old.plain(n.need.parameters);execution.verify_write_checkpoints(self.provider.profile.git,params['slot'],params['candidate'],old.plain(out.observation),self.journal.events(),n.need.need_id)

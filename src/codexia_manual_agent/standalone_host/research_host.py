"""Canonical research composition. Fixture or explicitly pinned DW89 live admission.
Reuses the shared reviewed Work host's reservation, frontier, progression and recovery.
"""
from dataclasses import asdict
import json
from pathlib import Path
import time
from codexia_manual_agent.capability_core import CapabilityNeedState,project_capability_needs
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.role_core import project_role_runs
from codexia_manual_agent.work_core import SqliteWorkStore,WorkState
from codexia_manual_agent.workflow_core import project_workflow_runs
from codexia_manual_agent.standalone_host import native_scope as native, program_authority as j, reviewed_projection as old
from codexia_manual_agent.standalone_host import research_pack as p, research_ports as ports
from codexia_manual_agent.standalone_host.persistent_cognition import PORT_ID
from codexia_manual_agent.standalone_host import research_deployment as pinned, research_transport

from codexia_manual_agent.standalone_host.reviewed_host import ReviewedWorkHost

HOST_ID='dw92b.reviewed-research.capability.v1'

def config_for(store,provider,wid,scope,root,*,budget,created,expires,live_deployment=None):
    native.validate_scope(scope);j.require(type(provider) is p.Provider,'RESEARCH_PROVIDER')
    fixture=scope['mode']=='fixture-transport' and live_deployment is None
    if not fixture:
        j.require(scope['mode']=='cwa-unified-live' and ports.deployment_identity(pinned.validate(live_deployment))==provider.profile.deployment and Path(root).resolve(strict=True)==store.path.resolve().parent,'RESEARCH_LIVE_SCOPE')
    snap=store.snapshot(wid);ev=store.events(wid);runs=project_workflow_runs(ev)
    j.require(len(runs)==1 and project_workflow_pack_binding(ev,runs[0].run.workflow_run_id).pack==provider.pack and snap.work.objective==provider.profile.objective,'RESEARCH_PACK_CHANGED')
    j.require(budget.cycles<=provider.profile.max_rounds and budget.sends<=16 and budget.dispatches<=5 and budget.steps<=2*ports.MODEL_STEPS+3 and budget.repairs<=8,'RESEARCH_BUDGET')
    cfg=dict(schema='codexia.dw89.program.v1',objective=snap.work.objective,basis_sha256=j.digest(dict(work=snap.work.work_digest,pack=provider.pack.binding_digest,workflow=runs[0].run.run_digest,store=str(store.path.resolve()),scope=scope,archive_root=str(Path(root).resolve(strict=True)))),registry=[dict(cognition=PORT_ID,capability=HOST_ID,profile=provider.profile.manifest,scope=scope,fixture_only=fixture,remote_workflow=provider.profile.deployment,max_experiments=provider.profile.max_rounds,publication=False)],budget=asdict(budget),created=created,expires=expires)
    if not fixture:
        cfg['registry'][0]['live_deployment']=live_deployment
        cfg['basis_sha256']=j.digest(dict(basis=cfg['basis_sha256'],deployment=live_deployment))
    return cfg

class Host(ReviewedWorkHost):
    host_id=HOST_ID
    contract=p
    def __init__(self,store,provider,wid,journal,*,scope,transport,latest,api,root,sleep=time.sleep,after_receipt=None,after_native_receipt=None,saved_turn_reader=None):
        j.require(type(store) is SqliteWorkStore and type(provider) is p.Provider,'RESEARCH_HOST_REQUIRED')
        self.live_deployment=journal.config['registry'][0].get('live_deployment')
        j.require((scope['mode']=='fixture-transport' and self.live_deployment is None and not isinstance(api,research_transport.ResearchTransport)) or (scope['mode']=='cwa-unified-live' and type(api) is research_transport.PinnedDw89Transport and api.full_deployment==self.live_deployment),'RESEARCH_API_MODE')
        self.store,self.provider,self.wid,self.journal=store,provider,wid,journal
        self.scope=json.loads(j.canonical(scope));self.transport=transport;self.latest=latest;self.root=Path(root).resolve(strict=True)
        self.external=ports.Port(provider.profile.deployment,api,self.root,created=journal.config['created'],expires=journal.config['expires'],sleep=sleep)
        self.after_receipt=after_receipt or (lambda kind:None);self.after_native_receipt=after_native_receipt or (lambda:None)
        self.saved_turn_reader=saved_turn_reader
        j.require(journal.path.resolve()==self.ledger_path(store,wid),'RESEARCH_LEDGER_PATH');self.view()
    @staticmethod
    def ledger_path(store,wid):return store.path.resolve().with_name(store.path.name+'.dw92b-research-'+old.sha(wid)+'.sqlite3')
    def configuration(self,store,provider,wid,*,budget,created,expires):return config_for(store,provider,wid,self.scope,self.root,budget=budget,created=created,expires=expires,live_deployment=self.live_deployment)
    @classmethod
    def admit_native(cls,store,provider,wid,config,*,approved_digest,scope,root,live_deployment=None,**kw):
        j.require(config==config_for(store,provider,wid,scope,root,budget=j.Budget(**config['budget']),created=config['created'],expires=config['expires'],live_deployment=live_deployment),'RESEARCH_GRANT_CHANGED')
        j.require(config['created']<=time.time()<config['expires'],'RESEARCH_GRANT_EXPIRED');ev=store.events(wid)
        j.require(store.snapshot(wid).state is WorkState.ACTIVE and not project_role_runs(ev) and not project_capability_needs(ev),'RESEARCH_NOT_FRESH')
        journal=j.Journal(cls.ledger_path(store,wid),config,approval=approved_digest);return cls(store,provider,wid,journal,scope=scope,root=root,**kw)
    def revoke(self):return self.journal.stop('RESEARCH_REVOKED')
    def cap_cost(self,need):return {'dispatches':1,'steps':ports.MODEL_STEPS if need.binding==p.RUN else 1}
    def execute_capability(self,need,params,ev,guard,checkpoint):
        if need.binding==p.ACTION:return p.observation(self.provider.profile,params)
        if need.binding==p.RUN:return self.external.execute(params,guard=guard,checkpoint=checkpoint)
        j.require(need.binding==p.SEAL,'RESEARCH_BINDING');results=[]
        for n in project_capability_needs(ev):
            if n.state is CapabilityNeedState.SUCCEEDED and n.need.binding==p.RUN:
                guard();self.verify_effect(n,n.outcome);results.append(j.digest(old.plain(n.outcome.observation)))
        j.require(results and results==params['verified_results'],'RESEARCH_SEAL_BINDING');return p.seal(params)
    def verify_effect(self,n,out):
        if n.need.binding==p.RUN:self.external.verify_checkpoints(old.plain(n.need.parameters),old.plain(out.observation),self.journal.events(),n.need.need_id)

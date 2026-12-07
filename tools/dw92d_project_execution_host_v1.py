"""Compose the new policy with the existing native cognition and capability host."""
from dataclasses import asdict
import json
from pathlib import Path
import time
from codexia_manual_agent.capability_core import CapabilityNeedState,project_capability_needs
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.role_core import project_role_runs
from codexia_manual_agent.work_core import SqliteWorkStore,WorkState
from codexia_manual_agent.workflow_core import project_workflow_runs
from tools import dw92b_adaptive_host_v1 as base,dw92b_native_host_v1 as native,dw92a_iterative_work_v1 as old,dw89_program_v1 as j,dw92d_project_execution_pack_v1 as p,dw92d_project_execution_ports_v1 as ports,dw85_standalone_driver_v1 as rt

HOST_ID='dw92d.project-execution.capability.v1'
MODE='local-project-live'


def config_for(store,provider,wid,scope,effect_mode,*,budget,created,expires):
    native.validate_scope(scope);j.require(type(provider) is p.Provider and ((effect_mode==MODE and scope['mode']=='cwa-unified-live') or (effect_mode=='fixture-api' and scope['mode']=='fixture-transport')),'PROJECT_EXECUTION_SCOPE')
    snap=store.snapshot(wid);events=store.events(wid);runs=project_workflow_runs(events);profile=provider.profile.manifest
    j.require(len(runs)==1 and project_workflow_pack_binding(events,runs[0].run.workflow_run_id).pack==provider.pack and snap.work.objective==provider.profile.objective,'PROJECT_EXECUTION_PACK')
    j.require(asdict(budget)==profile['budget'] and type(created) is int and type(expires) is int and expires-created==profile['lifetime_seconds'],'PROJECT_EXECUTION_BUDGET')
    return dict(schema='codexia.dw89.program.v1',objective=snap.work.objective,basis_sha256=j.digest(dict(work=snap.work.work_digest,pack=provider.pack.binding_digest,workflow=runs[0].run.run_digest,store=str(store.path.resolve()),scope=scope)),registry=[dict(cognition=native.PORT_ID,capability=HOST_ID,profile=profile,scope=scope,effect_mode=effect_mode,publication=False,local_repository_mutation=False)],budget=asdict(budget),created=created,expires=expires)


class Host(base.Host):
    host_id=HOST_ID
    contract=p
    def __init__(self,store,provider,wid,journal,*,scope,effect_mode,transport,latest,runner=None,recovery_only=False,after_receipt=None,after_native_receipt=None):
        j.require(type(store) is SqliteWorkStore and type(provider) is p.Provider,'PROJECT_EXECUTION_HOST')
        j.require(runner is None or effect_mode=='fixture-api','PROJECT_INJECTED_RUNNER_DENIED')
        self.store,self.provider,self.wid,self.journal=store,provider,wid,journal
        self.scope=json.loads(j.canonical(scope));self.effect_mode=effect_mode;self.transport=transport;self.latest=latest
        self.root=store.path.resolve().parent;self.runner=runner or ports.run_container;self.recovery_only=recovery_only
        self.after_receipt=after_receipt or (lambda kind:None);self.after_native_receipt=after_native_receipt or (lambda:None)
        j.require(journal.path.resolve()==self.ledger_path(store,wid),'PROJECT_EXECUTION_LEDGER');self.view()
    @staticmethod
    def ledger_path(store,wid):return store.path.resolve().with_name(store.path.name+'.dw92d-project-'+old.sha(wid)+'.sqlite3')
    def configuration(self,store,provider,wid,*,budget,created,expires):return config_for(store,provider,wid,self.scope,self.effect_mode,budget=budget,created=created,expires=expires)
    @classmethod
    def admit_native(cls,store,provider,wid,config,*,approved_digest,scope,effect_mode,**kw):
        j.require(config==config_for(store,provider,wid,scope,effect_mode,budget=j.Budget(**config['budget']),created=config['created'],expires=config['expires']),'PROJECT_GRANT_CHANGED')
        j.require(config['created']<=time.time()<config['expires'],'PROJECT_GRANT_EXPIRED');ev=store.events(wid)
        j.require(store.snapshot(wid).state is WorkState.ACTIVE and not project_role_runs(ev) and not project_capability_needs(ev),'PROJECT_NOT_FRESH')
        journal=j.Journal(cls.ledger_path(store,wid),config,approval=approved_digest);return cls(store,provider,wid,journal,scope=scope,effect_mode=effect_mode,**kw)
    def revoke(self):return self.journal.stop('PROJECT_EXECUTION_REVOKED')
    def execute_capability(self,need,params,ev,guard,checkpoint):
        j.require(not self.recovery_only,'PROJECT_RECOVERY_EFFECT_DENIED');profile=self.provider.profile.manifest;guard()
        if need.binding==p.LIST:obs=ports.listing(profile,params)
        elif need.binding==p.SEARCH:obs=ports.searching(profile,params)
        elif need.binding==p.READ:
            try:obs=ports.reading(profile,params)
            except UnicodeError:obs=dict(path=params['path'],offset=params['offset'],error='PROJECT_NON_UTF8')
            except j.Blocked as exc:
                if str(exc) not in ('PROJECT_PATH_NOT_IN_TREE','PROJECT_READ_OFFSET','PROJECT_BINARY_SOURCE'):raise
                obs=dict(path=params['path'],offset=params['offset'],error=str(exc))
        elif need.binding==p.TEST:
            j.require(self.journal.config['expires']-time.time()>profile['recipe']['timeout_seconds']+30,'PROJECT_REMAINING_EXECUTION_BUDGET')
            try:obs=ports.test_candidate(profile,params,self.root,need.need_id,guard,checkpoint,runner=self.runner)
            except j.Blocked as exc:
                if str(exc) not in ('PROJECT_EDIT_NOT_UNIQUE','PROJECT_EDIT_NO_CHANGE','PROJECT_EDIT_DENIED'):raise
                # A candidate rejected before container intent is safe feedback.
                j.require(not any(e['kind']=='checkpoint' and e['data']['key']==need.need_id+'/container/intent' for e in self.journal.events()),'PROJECT_TEST_UNKNOWN_NO_REPLAY')
                obs=dict(error=str(exc),edits_sha256=j.digest(params['edits']))
        else:
            j.require(need.binding==p.SEAL,'PROJECT_CAPABILITY');matches=[]
            for n in project_capability_needs(ev):
                if n.state is CapabilityNeedState.SUCCEEDED and n.need.binding==p.TEST:
                    obs=old.plain(n.outcome.observation)
                    if j.digest(obs)==params['test_sha256']:matches.append(n)
            j.require(len(matches)==1,'PROJECT_SEAL_TEST');self.verify_effect(matches[0],matches[0].outcome);obs=p.seal(params)
        if need.binding!=p.SEAL:p.verify_observation(self.provider.profile,need.binding,params,obs)
        guard();return obs
    def verify_effect(self,n,out):
        profile=self.provider.profile.manifest;params=old.plain(n.need.parameters);obs=old.plain(out.observation);b=n.need.binding
        if b==p.SEAL:
            j.require(obs==p.seal(params),'PROJECT_SEAL_RECEIPT');return
        p.verify_observation(self.provider.profile,b,params,obs)
        if b in (p.LIST,p.SEARCH,p.READ) and 'error' not in obs:
            actual={p.LIST:ports.listing,p.SEARCH:ports.searching,p.READ:ports.reading}[b](profile,params)
            j.require(actual==obs,'PROJECT_SOURCE_RECEIPT_CHANGED')
        if b!=p.TEST or 'result' not in obs:return
        from tools import dw92c_registry_v1 as registry
        folder=registry.safe_path(self.root/('project-attempt-'+n.need.need_id));src=registry.safe_path(folder/'source');j.require(obs['attempt']==folder.name and rt.read_json(registry.safe_path(folder/'candidate.json'))==obs['candidate'] and rt.read_json(registry.safe_path(folder/'result.json'))==obs,'PROJECT_DISK_RECEIPT_CHANGED')
        # Reconstruct exact candidate from pinned source, not model's claimed hash.
        files=ports.check_pin(profile);expected={path:x['blob'] for path,x in files.items()};texts={}
        for e in params['edits']:
            path=e['path'];j.require(path in files,'PROJECT_EDIT_PATH');text=texts[path] if path in texts else ports.blob(profile,files,path).decode('utf-8');j.require(text.count(e['before'])==1,'PROJECT_EDIT_NOT_UNIQUE');texts[path]=text.replace(e['before'],e['after'],1)
        changes={}
        for path,text in texts.items():
            raw=text.encode();expected[path]=ports.prep.oid(raw);changes[path]=dict(before_blob=files[path]['blob'],after_blob=expected[path],sha256=ports.prep.sha(raw))
        j.require(changes==obs['candidate']['changes'] and j.digest(expected)==obs['candidate']['tree_sha256'],'PROJECT_CANDIDATE_PROOF');ports.verify_tree(src,expected)
        name='codexia-'+n.need.need_id;expected_intent=dict(name=name,argv_sha256=j.digest(ports.command(profile['recipe'],src,name)),image=profile['recipe']['image']);expected_receipt=dict(name=name,result_sha256=j.digest(obs['result']))
        rows=self.journal.events();checkpoints={x['data']['key']:x['data']['value'] for x in rows if x['kind']=='checkpoint'}
        j.require(checkpoints.get(n.need.need_id+'/container/intent')==expected_intent and checkpoints.get(n.need.need_id+'/container/receipt')==expected_receipt,'PROJECT_EXECUTION_CHECKPOINTS')

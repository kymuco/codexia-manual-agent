"""DW8.4.4: one Work/Grant, development/repair then exact-head research.
Reuses previous policy/port contracts. No merge, new workflow or WorkCompletion.
"""
from __future__ import annotations
from dataclasses import asdict, replace
import json, time, sqlite3, hashlib
from contextlib import closing
from tools import dw84_development_repair_v1 as r, dw84_development_publication_v1 as dev
from tools import dw84_research_continuation_v1 as research, dw84_delegated_probe_pack_v1 as p, dw84_goal_authority_v1 as g, dw84_host_composition_v1 as h
from tools import dw83b_github_ci_observation_v1 as ci, dw83c_workflow_dispatch_v1 as d, dw83c_run_observation_v1 as o, dw83c_artifact_evidence_v1 as a
from codexia_manual_agent.artifact_core import ArtifactRef, project_artifact_refs
from codexia_manual_agent.capability_core import CapabilityNeedState, CapabilityHostRequest, CapabilityNeedSnapshot, project_capability_needs, project_capability_handoff, project_capability_handoffs
from codexia_manual_agent.role_core import RoleBinding, RoleRun, RoleRunState, ContextProjection, RoleAdmission, project_role_runs, project_cognition_handoffs
from codexia_manual_agent.pack_core import PackBinding, PackMemberBinding, PackMemberKind, project_workflow_pack_binding
from codexia_manual_agent.workflow_core import WorkflowBinding, project_workflow_runs
from codexia_manual_agent.workflow_orchestration.role_cognition import RoleCognitionMaterializationService
from codexia_manual_agent.standalone_work import StandaloneWorkSelector
from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnGrant, SingleTurnCognitionAuthority, PersistentCognitionPort, PORT_ID
from codexia_manual_agent.work_core import WorkState
from tools import dw86_role_json_decoder_v1 as decoder

VERSION='1.0.0'
PROVIDER='codexia:unified-research@1.0.0'
SENTINEL='$verified_ci_head'
SAME_REF='same-ref-v1'
SPLIT_MAIN='split-main-v1'
SPLIT_POLICY='separate development base and pinned main workflow identity; all candidates share repository, actor, workflow ID, path, SHA256, ref and HEAD; only source_sha template substituted after CI'
POLICY='one draft, optional one repair, exact CI-passed source_sha bound to pinned base workflow, two distinct probes, shared observation budget, no merge or scientific completion'
MODS=(*r.MODS,*research.MODS)
INSTRUCTIONS={p.WORKER:r.INSTRUCTIONS[p.WORKER]+' For schema codexia.unified-research-context.v1, ignore the development/repair output format and instead '+research.INSTRUCTIONS[p.WORKER],p.CONTROLLER:r.INSTRUCTIONS[p.CONTROLLER]+' For schema codexia.unified-research-context.v1, review the latest probe choice, not an earlier code proposal. '+research.INSTRUCTIONS[p.CONTROLLER]}

def split(roles,caps):
    """A successful exact-head CI observation is the only phase boundary."""
    for i,n in enumerate(caps):
        if n.need.binding==ci.BINDING and n.state is CapabilityNeedState.SUCCEEDED and n.outcome.observation['ci']['status']=='CI_PASSED':
            k=sum(x.run.start_revision<n.need.start_revision for x in roles)
            p.require(k in (2,4),'INVALID_DEVELOPMENT_PREFIX')
            return roles[:k],caps[:i+1],roles[k:],caps[i+1:]
    return roles,caps,(),()

def passed(caps):
    return bool(caps and caps[-1].need.binding==ci.BINDING and caps[-1].state is CapabilityNeedState.SUCCEEDED and caps[-1].outcome.observation['ci']['status']=='CI_PASSED')

class UnifiedProvider(r.RepairProvider):
    def __init__(self,scope,probe,*,role_format=decoder.STRICT,deployment_mode=SAME_REF):
        p.require(role_format in (decoder.STRICT,decoder.ESCAPE),'UNKNOWN_ROLE_FORMAT')
        self.role_format=role_format
        p.require(deployment_mode in (SAME_REF,SPLIT_MAIN) and (deployment_mode==SAME_REF or role_format==decoder.ESCAPE),'INVALID_DEPLOYMENT_MODE')
        self.deployment_mode=deployment_mode
        version='1.2.0' if deployment_mode==SPLIT_MAIN else (VERSION if role_format==decoder.STRICT else '1.1.0')
        policy=POLICY if role_format==decoder.STRICT else POLICY+'; '+decoder.POLICY
        if deployment_mode==SPLIT_MAIN: policy=policy+'; '+SPLIT_POLICY
        instructions=INSTRUCTIONS if role_format==decoder.STRICT else {k:v+' Prefer raw JSON. One exact escape envelope is also accepted; original Worker digest remains authoritative.' for k,v in INSTRUCTIONS.items()}
        self._instructions=instructions
        p.require(type(scope) is dev.DevelopmentScope and type(probe) is p.ProbeScope,'INVALID_UNIFIED_SCOPE')
        research.ResearchProvider(probe) # validate distinct catalog and count
        for candidate in probe.candidates:
            p.require(candidate['repository']==scope.repository and json.loads(candidate['inputs_json']).get('source_sha')==SENTINEL,'UNIFIED_SOURCE_TEMPLATE_REQUIRED')
            if deployment_mode==SAME_REF:
                p.require(candidate['ref']==scope.base_branch and candidate['head_sha']==scope.base_sha,'UNIFIED_SOURCE_TEMPLATE_REQUIRED')
            else:
                p.require(candidate['ref']=='main' and scope.base_branch!='main' and candidate['head_sha']!=scope.base_sha,'SEPARATE_MAIN_WORKFLOW_REQUIRED')
        if deployment_mode==SPLIT_MAIN:
            keys=('repository','actor','workflow_id','workflow_path','workflow_sha256','ref','head_sha')
            p.require(len({tuple(c[k] for k in keys) for c in probe.candidates})==1,'WORKFLOW_IDENTITY_CHANGED_ACROSS_CANDIDATES')
        self.scope,self.probe=scope,probe
        self.binding=WorkflowBinding.create(workflow_id='codexia:unified-research',version=version,definition_digest=p.sha(policy))
        self.roles=tuple(RoleBinding.create(role_id=k,version='5.0.0' if role_format==decoder.STRICT else '5.1.0',instructions_digest=p.sha(v)) for k,v in instructions.items())
        members=[PackMemberBinding.create(kind=PackMemberKind.WORKFLOW,semantic_id=self.binding.workflow_id,version=version,binding_digest=self.binding.binding_digest)]
        members += [PackMemberBinding.create(kind=PackMemberKind.ROLE,semantic_id=x.role_id,version=x.version,binding_digest=x.binding_digest) for x in self.roles]
        members += [PackMemberBinding.create(kind=PackMemberKind.CAPABILITY,semantic_id=x.BINDING.capability_id,version=x.BINDING.version,binding_digest=x.BINDING.binding_digest) for x in MODS]
        self.pack=PackBinding.create(pack_id='codexia:unified-research-pack',version=version,definition_digest=p.sha(p.canonical(dict(policy=policy,development=scope.to_dict(),research=probe.to_dict()))),members=tuple(members))
        self.selector=StandaloneWorkSelector('codexia:unified-research@'+version,self.binding.workflow_id,version)
    def role_text(self,text): return decoder.role_text(text,self.role_format)
    def get(self,ref): p.require(ref=='codexia:unified-research@'+self.binding.version,'UNKNOWN_PROVIDER'); return self
    def resolve(self,binding): p.require(binding in self.roles,'ROLE_BINDING_CHANGED'); return self._instructions[binding.role_id]
    def codexia_pack_distribution(self): return dict(schema_version=1,pack=self.pack.to_dict(),workflows=[self.binding.to_dict()],roles=[x.to_dict() for x in self.roles],capabilities=[x.BINDING.to_dict() for x in MODS])
    def bound_probe(self,dc):
        p.require(passed(dc),'RESEARCH_REQUIRES_CI_PASS'); head=dc[-1].outcome.observation['scope']['head_sha']
        candidates=[dict(c,inputs_json=p.canonical(dict(json.loads(c['inputs_json']),source_sha=head))) for c in self.probe.candidates]
        return replace(self.probe,candidates_json=p.canonical(candidates))
    def research_policy(self,dr,dc):
        owner=self
        class Policy(research.ResearchProvider):
            def role_text(self,text): return owner.role_text(text)
            def _role(self,c,index):
                role=self.roles[index%2]; text=owner.research_context(c.work.work.objective,role.role_id,dr,dc,c.roles,c.capabilities)
                return RoleRun.create(workflow=c.workflow,snapshot=c.work,binding=role,context=ContextProjection.create(content_digest=p.sha(text)))
        policy=Policy(self.bound_probe(dc)); policy.binding=self.binding; policy.pack=self.pack; policy.roles=self.roles
        return policy
    def research_context(self,objective,role_id,dr,dc,rr,rc):
        # Reuse existing bounded research context, add exact code/CI evidence.
        rp=self.research_policy(dr,dc); value=json.loads(research.context_text(rp,objective,role_id,rr,rc)); value['schema']='codexia.unified-research-context.v1'
        value['development']={'roles':[dict(role_id=x.run.binding.role_id,output_text=x.output_text,output_sha256=p.sha(x.output_text)) for x in dr],'ci':dc[-1].outcome.to_dict(),'publication':dc[1].outcome.to_dict(),'source_sha':dc[-1].outcome.observation['scope']['head_sha']}
        text=p.canonical(value); p.require(len(text.encode('utf-8'))<=120000,'UNIFIED_CONTEXT_TOO_LARGE'); return text
    def propose(self,c):
        p.require(c.workflow.run.binding==self.binding and c.pack_binding.pack==self.pack and not c.attentions and not c.attention_responses and not c.owned_children,'UNIFIED_PACK_CHANGED')
        dr,dc,rr,rc=split(c.roles,c.capabilities)
        if not passed(dc): return super().propose(c)
        p.require(super().propose(replace(c,roles=dr,capabilities=dc)) is None,'DEVELOPMENT_PREFIX_NOT_TERMINAL')
        return self.research_policy(dr,dc).propose(replace(c,roles=rr,capabilities=rc))

class UnifiedContext:
    def __init__(self,store,wid,provider): self.store,self.wid,self.provider=store,wid,provider
    def resolve(self,projection):
        ev=self.store.events(self.wid); snap=self.store.snapshot(self.wid); runs=project_workflow_runs(ev)
        p.require(len(ev)==snap.revision and len(runs)==1 and project_workflow_pack_binding(ev,runs[0].run.workflow_run_id).pack==self.provider.pack,'CONTEXT_PACK_CHANGED')
        matches=[x for x in project_role_runs(ev) if x.run.context==projection]; p.require(len(matches)==1 and matches[0].run.binding in self.provider.roles,'CONTEXT_ROLE_CHANGED')
        role=matches[0]; prefix=ev[:role.run.start_revision]; roles=project_role_runs(prefix); caps=project_capability_needs(prefix)
        p.require(all(x.state is RoleRunState.COMPLETED for x in roles),'CONTEXT_ROLE_INCOMPLETE')
        dr,dc,rr,rc=split(roles,caps)
        text=self.provider.research_context(snap.work.objective,role.run.binding.role_id,dr,dc,rr,rc) if passed(dc) else r.context_text(self.provider,snap.work.objective,role.run.binding.role_id,roles,caps)
        p.require(p.sha(text)==projection.content_digest,'CONTEXT_DIGEST_CHANGED'); return text

def prepare(store,wid,provider):
    ev=store.events(wid); snap=store.snapshot(wid); roles=[x for x in project_role_runs(ev) if x.state in (RoleRunState.ACTIVE,RoleRunState.REQUESTED)]
    p.require(snap.state is WorkState.ACTIVE and len(ev)==snap.revision and len(roles)==1 and not any(n.state is CapabilityNeedState.PENDING for n in project_capability_needs(ev)),'UNIFIED_REQUEST_FRONTIER')
    role=roles[0]; p.require(not any(x.request_id==role.request_id for x in project_cognition_handoffs(ev)),'REQUEST_ALREADY_HANDED_OFF')
    svc=RoleCognitionMaterializationService(store=store,instructions=provider,context=UnifiedContext(store,wid,provider))
    if role.state is RoleRunState.REQUESTED: return svc.rematerialize_request(work_id=wid,role_run_id=role.run.role_run_id).request
    req=svc.prepare_request(work_id=wid,role_run_id=role.run.role_run_id).request
    p.require(store.snapshot(wid)==snap,'REQUEST_FRONTIER_CHANGED'); RoleAdmission(store).admit_request(req); return req

class UnifiedGrant(g.GoalGrant):
    @property
    def digest(self): return p.sha(p.canonical(dict(schema='codexia.unified-goal-grant.v1',max_worker=4,max_controller=4,max_plan=1,max_publish=1,max_preview=1,max_repair=1,max_dispatch=2,max_artifact=2,max_report=2,**asdict(self))))

class UnifiedAuthority(r.DevelopmentRepairAuthority):
    def __init__(self,store,provider,grant):
        g.require(type(provider) is UnifiedProvider and type(grant) is UnifiedGrant,'UNIFIED_GRANT_REQUIRED'); g.GoalAuthority.__init__(self,store,provider,grant)
    def _view(self,active=True):
        fresh=UnifiedProvider(self.provider.scope,self.provider.probe,role_format=self.provider.role_format,deployment_mode=self.provider.deployment_mode); g.require((fresh.pack,fresh.binding,fresh.roles,fresh.selector)==(self.provider.pack,self.provider.binding,self.provider.roles,self.provider.selector) and fresh._instructions==self.provider._instructions,'UNIFIED_POLICY_CHANGED'); return g.GoalAuthority._view(self,active=active)
    @classmethod
    def admit(cls,store,provider,grant,*,approved_digest):
        g.require(type(provider) is UnifiedProvider and type(grant) is UnifiedGrant and grant.max_observations<=provider.scope.max_observations,'UNIFIED_GRANT_REQUIRED')
        g.require(approved_digest==grant.digest and time.time()<grant.expires_unix,'EXACT_UNIFIED_APPROVAL_REQUIRED')
        fields={k:getattr(grant,k) for k in ('worker_conversation','worker_parent','controller_conversation','controller_parent','max_observations','expires_unix','reasoning_effort')}
        for k in ('worker_conversation','controller_conversation'): r.gate._valid(fields[k],r.gate.UUID_RE,k)
        g.require(UnifiedGrant.for_work(store,grant.work_id,provider,**fields)==grant,'GOAL_SCOPE_CHANGED')
        ev=store.events(grant.work_id); g.require(store.snapshot(grant.work_id).state is WorkState.ACTIVE and not project_role_runs(ev) and not project_capability_needs(ev),'GOAL_NOT_FRESH')
        path=cls.ledger_path(store,grant.work_id)
        with path.open('xb'): pass
        with closing(sqlite3.connect(path)) as db,db:
            db.execute('PRAGMA synchronous=FULL'); db.execute('CREATE TABLE goal (id INTEGER PRIMARY KEY CHECK(id=1), grant_json TEXT NOT NULL, digest TEXT NOT NULL, revoked INTEGER NOT NULL CHECK(revoked IN (0,1)))'); db.execute('INSERT INTO goal VALUES (1,?,?,0)',(p.canonical(asdict(grant)),grant.digest)); db.execute('CREATE TABLE reservations (request_id TEXT PRIMARY KEY, kind TEXT NOT NULL, binding_digest TEXT NOT NULL, child_digest TEXT NOT NULL)')
        obj=cls(store,provider,grant); obj.directory.mkdir(exist_ok=False); return obj
    def _reserve(self,kind,rid,binding,child):
        limits=dict(worker=4,controller=4,plan=1,publish=1,preview=1,repair=1,dispatch=2,observe=self.grant.max_observations,artifact=2,report=2)
        with self._transaction() as db:
            self._live(db); self._view()
            g.require(db.execute('SELECT 1 FROM reservations WHERE request_id=?',(rid,)).fetchone() is None,'GOAL_SLOT_ALREADY_RESERVED_NO_REPLAY')
            g.require(db.execute('SELECT count(*) FROM reservations WHERE kind=?',(kind,)).fetchone()[0]<limits[kind],'GOAL_BUDGET_EXHAUSTED:'+kind)
            db.execute('INSERT INTO reservations VALUES (?,?,?,?)',(rid,kind,binding,child))
    def _parent(self,ev,role,kind,conversation,seed):
        prior=[x for x in project_role_runs(ev) if x.run.binding==role.run.binding and x.run.role_run_id!=role.run.role_run_id]
        g.require(len(prior)<=3 and all(x.state is RoleRunState.COMPLETED for x in prior),'PRIOR_ROLE_NOT_COMPLETED')
        for old in prior: seed=self._turn(old,ev,kind,conversation,seed).assistant_message_id
        return seed
    def _verified_prefix(self,ev,dr,dc):
        g.require(passed(dc),'CI_PASS_REQUIRED')
        plan=self._plan(dr[:2],ev); g.require(dc[0].outcome.observation['plan_sha256']==plan['plan_sha256'] and r.gate._read_plan(self.directory,plan['plan_sha256'])==plan,'UNIFIED_PLAN_CHANGED')
        plan_path,receipt_path,_=r.gate._state_paths(self.directory,plan['plan_sha256'])
        last=dc[-1]; ob=last.outcome.observation
        g.require(ob['gate_plan_file_sha256']==hashlib.sha256(plan_path.read_bytes()).hexdigest() and ob['gate_publication_receipt_sha256']==hashlib.sha256(receipt_path.read_bytes()).hexdigest(),'UNIFIED_CI_SOURCE_BYTES_CHANGED')
        scope=ci.ObservationScope(work_id=self.grant.work_id,need_digest=last.need.need_digest,**dict(last.need.parameters))
        self._reserved('observe',last,p.sha(p.canonical(asdict(scope))))
        old=CapabilityHostRequest(need=CapabilityNeedSnapshot(last.need,CapabilityNeedState.PENDING,None),handoff=project_capability_handoff(ev,last.need.need_id))
        g.require(ci.GitHubCIObservationPort(store=self.store,scope=scope,gate_directory=self.directory,api=None).recover(old)==last,'UNIFIED_CI_RECEIPT_CHANGED')
        for n in dc:
            kind=next((k for mod,k in ((dev.planmod,'plan'),(r.pub,'publish'),(ci,'observe'),(r.preview,'preview'),(r.rep,'repair')) if n.need.binding==mod.BINDING),None)
            g.require(kind is not None and n.state is CapabilityNeedState.SUCCEEDED,'UNIFIED_DEVELOPMENT_SOURCE_CHANGED'); self._reserved(kind,n)
        # Check every role receipt; not merely output claims.
        for role_id,kind,conversation,seed in ((p.WORKER,'worker',self.grant.worker_conversation,self.grant.worker_parent),(p.CONTROLLER,'controller',self.grant.controller_conversation,self.grant.controller_parent)):
            for old in dr:
                if old.run.binding.role_id==role_id: seed=self._turn(old,ev,kind,conversation,seed).assistant_message_id
        # The CI observation port itself verifies publication receipt and exact head. No claim about required checks.
        return self.provider.bound_probe(dc)
    def cognition(self,request,transport):
        ev=self._view(); roles=[r for r in project_role_runs(ev) if r.state is RoleRunState.REQUESTED]
        g.require(len(roles)==1 and roles[0].request_id==request.request_id and request==prepare(self.store,self.grant.work_id,self.provider),'GOAL_COGNITION_FRONTIER_CHANGED')
        role=roles[0]; grant=self.grant; rid=request.request_id
        kind,conversation,seed=('worker',grant.worker_conversation,grant.worker_parent) if role.run.binding.role_id==p.WORKER else ('controller',grant.controller_conversation,grant.controller_parent)
        dr,dc,rr,rc=split(project_role_runs(ev),project_capability_needs(ev))
        if passed(dc): self._verified_prefix(ev,dr,dc)
        parent=self._parent(ev,role,kind,conversation,seed); child=SingleTurnGrant.for_request(request,role_id=role.run.binding.role_id,conversation_id=conversation,parent_message_id=parent,expires_unix=grant.expires_unix,reasoning_effort=grant.reasoning_effort)
        self._reserve(kind,rid,request.request_digest,child.digest); ledger=SingleTurnCognitionAuthority.admit(SingleTurnCognitionAuthority.ledger_path(self.store,rid),self.store,child,approved_digest=child.digest); owner=self
        class Guard:
            def send_once(self,actual,prompt):
                g.require(actual==child,'GOAL_CHILD_CHANGED'); owner._check(rid,kind,request.request_digest,child.digest); return transport.send_once(actual,prompt)
        return PersistentCognitionPort(ledger,Guard())
    def capability(self,n,api_factory):
        ev=self._view(); caps=project_capability_needs(ev); roles=project_role_runs(ev); grant=self.grant; need=n.need
        if n.need.binding in [m.BINDING for m in r.MODS]: return super().capability(n,api_factory)
        dr,dc,roles,caps=split(roles,caps); bound=self._verified_prefix(ev,dr,dc)
        g.require([x for x in caps if x.state is CapabilityNeedState.PENDING]==[n] and not any(x.need_id==need.need_id for x in project_capability_handoffs(ev)),'GOAL_CAPABILITY_FRONTIER_CHANGED')
        g.require(len(roles) in (2,4) and all(r.state is RoleRunState.COMPLETED and r.run.binding==self.provider.roles[i%2] for i,r in enumerate(roles)),'GOAL_ROLE_REVIEW_REQUIRED')
        choices=research.used_choice(roles,bound,self.provider.role_text); choice=choices[-1]
        g.require(choice is not None and len(set(choices))==len(choices) and p.decision(self.provider.role_text(roles[-1].output_text),roles[-2].output_text),'GOAL_ROLE_REVIEW_REQUIRED')
        segment=[x for x in caps if x.need.start_revision>roles[-1].run.start_revision]; g.require(segment and segment[-1]==n,'GOAL_SEGMENT_CHANGED')
        selected=bound.candidates[choice]; params=dict(need.parameters); common=dict(work_id=grant.work_id,need_digest=need.need_digest,store_path=grant.store_path)
        if need.binding==d.BINDING and need.operation==d.OPERATION:
            g.require(sum(r['kind']=='observe' for r in self.status()['reservations'])<grant.max_observations,'GOAL_OBSERVATION_BUDGET_REQUIRED_BEFORE_DISPATCH')
            g.require(len(segment)==1 and params==selected,'GOAL_DISPATCH_OUTSIDE_SCOPE'); kind='dispatch'; child=d.DispatchGrant(**common,**params,expires_unix=grant.expires_unix); digest=child.digest; cls=research.DistinctDispatchPort
        else:
            source=segment[0]; rows=self.status()['reservations']
            g.require(source.need.binding==d.BINDING and source.state is CapabilityNeedState.SUCCEEDED and dict(source.need.parameters)==selected and any(r['kind']=='dispatch' and r['request_id']==source.need.need_id and r['binding_digest']==source.need.need_digest for r in rows),'GOAL_DISPATCH_SOURCE_CHANGED')
            if need.binding==research.report.BINDING and need.operation==research.report.OPERATION:
                art=segment[-2]; g.require(art.need.binding==a.BINDING and art.state is CapabilityNeedState.SUCCEEDED and params==research.report_params(art),'REPORT_SOURCE_CHANGED')
                digest=p.sha(p.canonical(params)); self._reserve('report',need.need_id,need.need_digest,digest); return BoundReportPort(self,n,art,digest,source)
            g.require(params['repository']==selected['repository'] and params['run_id']==source.outcome.observation['run_id'] and params['run_attempt']==source.outcome.observation['run_attempt'],'GOAL_RUN_CHANGED')
            if need.binding==o.BINDING and need.operation==o.OPERATION:
                g.require(params['dispatch_need_id']==source.need.need_id,'GOAL_DISPATCH_SOURCE_CHANGED'); kind='observe'; child=o.RunObservationScope(**common,**params); cls=o.GitHubRunObservationPort
            elif need.binding==a.BINDING and need.operation==a.OPERATION:
                g.require(segment[-2].need.binding==o.BINDING and params['observation_need_id']==segment[-2].need.need_id and all(params[k]==getattr(bound,k) for k in ('artifact_name','max_archive_bytes','max_uncompressed_bytes','max_members')),'GOAL_ARTIFACT_OUTSIDE_SCOPE'); kind='artifact'; child=a.ArtifactEvidenceScope(**common,**params); cls=a.GitHubArtifactEvidencePort
            else: raise g.AuthorityStop('GOAL_OPERATION_DENIED')
            digest=p.sha(p.canonical(asdict(child)))
        self._reserve(kind,need.need_id,need.need_digest,digest); api=api_factory(child); owner=self
        class Guard:
            def call(self,method,endpoint,body=None):
                owner._check(need.need_id,kind,need.need_digest,digest); g.require(method=='GET' or (kind=='dispatch' and method=='POST'),'GOAL_HTTP_METHOD_DENIED'); return api.call(method,endpoint,body)
            def download(self,artifact_id,limit):
                owner._check(need.need_id,kind,need.need_digest,digest); g.require(kind=='artifact','GOAL_DOWNLOAD_DENIED'); return api.download(artifact_id,limit)
        kw=dict(store=self.store,api=Guard())
        return cls(**kw,grant=child,approved_digest=digest) if kind=='dispatch' else cls(**kw,scope=child)

class BoundReportPort(research.LocalReportPort):
    def __init__(self,auth,n,art,digest,dispatch):
        super().__init__(auth,n,art,digest); self.dispatch=dispatch
    def submit(self,request):
        result=super().submit(request); data=json.loads(result.observation['report_json_text']); ob=self.dispatch.outcome.observation
        p.require(data.get('source_sha')==json.loads(self.dispatch.need.parameters['inputs_json'])['source_sha'] and type(data.get('run_id')) is int and data['run_id']==ob['run_id'] and type(data.get('run_attempt')) is int and data['run_attempt']==ob['run_attempt'],'REPORT_EXECUTION_IDENTITY_CHANGED')
        return result

class UnifiedDriver:
    def __init__(self,authority,*,transports,apis): self.auth,self.transports,self.apis=authority,transports,apis
    def drive(self,*,max_steps):
        p.require(type(max_steps) is int and 1<=max_steps<=64,'INVALID_STEP_BOUND')
        auth=self.auth; store=auth.store; wid=auth.grant.work_id; provider=auth.provider
        host=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider,instructions=provider,context=UnifiedContext(store,wid,provider)); used=0
        while used<max_steps:
            # Register acquired artifact refs once before the next proposal; no external calls.
            ev=store.events(wid)
            for source in project_capability_needs(ev):
                if source.need.binding!=a.BINDING or source.state is not CapabilityNeedState.SUCCEEDED: continue
                ref=ArtifactRef.from_dict(source.outcome.observation['artifact_ref'])
                if ref in project_artifact_refs(ev): continue
                if used>=max_steps: return dict(reason='bound_exhausted',steps_used=used,status=host.surface.status(wid))
                scope=a.ArtifactEvidenceScope(work_id=wid,need_digest=source.need.need_digest,store_path=auth.grant.store_path,**dict(source.need.parameters)); port=a.GitHubArtifactEvidencePort(store=store,scope=scope,api=None)
                p.require(any(r['kind']=='artifact' and r['request_id']==source.need.need_id and r['binding_digest']==source.need.need_digest and r['child_digest']==p.sha(p.canonical(asdict(scope))) for r in auth.status()['reservations']),'ARTIFACT_RESERVATION_MISSING')
                old=CapabilityHostRequest(need=CapabilityNeedSnapshot(source.need,CapabilityNeedState.PENDING,None),handoff=project_capability_handoff(ev,source.need.need_id))
                p.require(port.record_artifact(old)==ref,'ARTIFACT_REGISTRATION_CHANGED'); used+=1
            if used>=max_steps: break
            caps=project_capability_needs(store.events(wid))
            if caps and caps[-1].state is CapabilityNeedState.SUCCEEDED and sum(x['kind']=='observe' for x in auth.status()['reservations'])>=auth.grant.max_observations:
                last=caps[-1]; dr,dc,rr,rc=split(project_role_runs(store.events(wid)),caps)
                if (last.need.binding==ci.BINDING and last.outcome.observation['ci']['status'] in ('CI_PENDING','CI_NOT_OBSERVED','CI_FAILED','CI_PASSED')) or (last.need.binding==o.BINDING and not last.outcome.observation['terminal']) or (last.need.binding==research.report.BINDING and len(rr)==2):
                    return dict(reason='observation_budget_exhausted',steps_used=used,status=host.surface.status(wid))
            out=host.drive(wid,max_steps=1); used+=out['steps_used']
            if out['reason']=='bound_exhausted': continue
            if out['reason']!='route_missing': return {**out,'steps_used':used}
            ev=auth._view(); roles=[r for r in project_role_runs(ev) if r.state in (RoleRunState.ACTIVE,RoleRunState.REQUESTED)]
            if roles:
                if max_steps-used<2: break
                role=roles[0]; req=prepare(store,wid,provider); port=auth.cognition(req,self.transports[role.run.binding.role_id]); used+=1
                host.roles[role.run.binding.binding_digest]=h.CognitionRoute(role.run.binding,PORT_ID,lambda _:port)
            else:
                n=next(n for n in project_capability_needs(ev) if n.state is CapabilityNeedState.PENDING); mod=next(m for m in MODS if n.need.binding==m.BINDING and n.need.operation==m.OPERATION)
                port=auth.capability(n,self.apis.get(mod.OPERATION)); host.capabilities[(mod.BINDING.binding_digest,mod.OPERATION)]=h.CapabilityRoute(mod.BINDING,mod.OPERATION,mod.HOST_ID,lambda _:port)
            out=host.drive(wid,max_steps=1); used+=out['steps_used']; host.roles.clear(); host.capabilities.clear()
            if out['reason']!='bound_exhausted': return {**out,'steps_used':used}
            caps=project_capability_needs(store.events(wid))
            if caps and caps[-1].state is CapabilityNeedState.SUCCEEDED:
                last=caps[-1]; ob=last.outcome.observation
                if (last.need.binding==ci.BINDING and ob['ci']['status'] in ('CI_PENDING','CI_NOT_OBSERVED')) or (last.need.binding==o.BINDING and not ob['terminal']):
                    return dict(reason='observation_pending',steps_used=used,status=host.surface.status(wid))
        return dict(reason='bound_exhausted',steps_used=used,status=host.surface.status(wid))

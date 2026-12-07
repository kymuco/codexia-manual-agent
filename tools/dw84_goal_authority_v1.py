"""Work-bound authority for the existing delegated probe Pack, not a scheduler."""
from __future__ import annotations
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
import json
import sqlite3
import time
from pathlib import Path
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from codexia_manual_agent.workflow_core import project_workflow_runs
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.role_core import project_role_runs, project_cognition_handoffs, RoleRunState
from codexia_manual_agent.capability_core import project_capability_needs, project_capability_handoffs, CapabilityNeedState
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnGrant, SingleTurnCognitionAuthority, PersistentCognitionPort, PORT_ID
from tools import dw84_delegated_probe_pack_v1 as p, dw84_host_composition_v1 as h
from tools import dw83c_workflow_dispatch_v1 as d, dw83c_run_observation_v1 as o, dw83c_artifact_evidence_v1 as a

class AuthorityStop(RuntimeError): pass

def require(ok,reason):
    if not ok: raise AuthorityStop(reason)

@dataclass(frozen=True)
class GoalGrant:
    work_id: str
    work_digest: str
    pack_digest: str
    workflow_run_id: str
    workflow_run_digest: str
    store_path: str
    worker_conversation: str
    worker_parent: str
    controller_conversation: str
    controller_parent: str
    max_observations: int
    expires_unix: int
    reasoning_effort: str = 'high'
    def __post_init__(self):
        for k,v in asdict(self).items():
            if k not in ('max_observations','expires_unix'):
                require(type(v) is str and bool(v) and v==v.strip(),'INVALID_GRANT_FIELD:'+k)
            if k.endswith('digest'): require(len(v)==64 and all(c in '0123456789abcdef' for c in v),'INVALID_DIGEST')
        require(Path(self.store_path).is_absolute() and self.worker_conversation!=self.controller_conversation,'INVALID_BINDING')
        require(type(self.max_observations) is int and 1<=self.max_observations<=30 and type(self.expires_unix) is int and self.expires_unix>0,'INVALID_BUDGET')
        require(self.reasoning_effort in ('medium','high'),'INVALID_MODEL_POLICY')
    @property
    def digest(self):
        return p.sha(p.canonical({'schema':'codexia.dw842b.goal-grant.v1','max_worker':1,'max_controller':1,'max_dispatch':1,'max_artifact':1,**asdict(self)}))
    @classmethod
    def for_work(cls,store,work_id,provider,**kwargs):
        snap=store.snapshot(work_id); events=store.events(work_id); runs=project_workflow_runs(events)
        require(len(runs)==1 and runs[0].run.binding==provider.binding and project_workflow_pack_binding(events,runs[0].run.workflow_run_id).pack==provider.pack,'PACK_CHANGED')
        run=runs[0].run
        return cls(work_id=work_id,work_digest=snap.work.work_digest,pack_digest=provider.pack.binding_digest,workflow_run_id=run.workflow_run_id,workflow_run_digest=run.run_digest,store_path=str(store.path.resolve(strict=True)),**kwargs)

class GoalAuthority:
    """Trusted local owner. One ledger per Work, never renewable by this API.
    Reservations are conservative: a crash before child admission consumes the slot.
    """
    @staticmethod
    def ledger_path(store,work_id):
        return store.path.resolve(strict=True).with_name(store.path.name+'.goal-'+p.sha(work_id)+'.sqlite3')
    def __init__(self,store,provider,grant):
        require(isinstance(store,SqliteWorkStore) and isinstance(provider,p.ProbeProvider) and isinstance(grant,GoalGrant),'INVALID_AUTHORITY')
        self.store,self.provider,self.grant=store,provider,grant
        self.path=self.ledger_path(store,grant.work_id)
        require(not self.path.is_symlink() and self.path.is_file(),'GOAL_LEDGER_MISSING')
        with closing(self._connect()) as db: self._load(db)
        self._view(active=False)
    @classmethod
    def admit(cls,store,provider,grant,*,approved_digest):
        require(isinstance(grant,GoalGrant) and approved_digest==grant.digest,'EXACT_GOAL_APPROVAL_REQUIRED')
        require(time.time()<grant.expires_unix,'GOAL_EXPIRED')
        expected=GoalGrant.for_work(store,grant.work_id,provider,worker_conversation=grant.worker_conversation,worker_parent=grant.worker_parent,controller_conversation=grant.controller_conversation,controller_parent=grant.controller_parent,max_observations=grant.max_observations,expires_unix=grant.expires_unix,reasoning_effort=grant.reasoning_effort)
        require(expected==grant and grant.max_observations<=provider.scope.max_observations,'GOAL_SCOPE_CHANGED')
        events=store.events(grant.work_id)
        require(store.snapshot(grant.work_id).state is WorkState.ACTIVE and not project_role_runs(events) and not project_capability_needs(events),'GOAL_NOT_FRESH')
        path=cls.ledger_path(store,grant.work_id)
        with path.open('xb'): pass
        with closing(sqlite3.connect(path)) as db,db:
            db.execute('PRAGMA synchronous=FULL')
            db.execute('CREATE TABLE goal (id INTEGER PRIMARY KEY CHECK(id=1), grant_json TEXT NOT NULL, digest TEXT NOT NULL, revoked INTEGER NOT NULL CHECK(revoked IN (0,1)))')
            db.execute('INSERT INTO goal VALUES (1,?,?,0)',(p.canonical(asdict(grant)),grant.digest))
            db.execute('CREATE TABLE reservations (request_id TEXT PRIMARY KEY, kind TEXT NOT NULL, binding_digest TEXT NOT NULL, child_digest TEXT NOT NULL)')
        return cls(store,provider,grant)
    def _connect(self):
        db=sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=30); db.execute('PRAGMA synchronous=FULL'); return db
    def _load(self,db):
        row=db.execute('SELECT grant_json,digest,revoked FROM goal WHERE id=1').fetchone()
        require(row is not None and row[:2]==(p.canonical(asdict(self.grant)),self.grant.digest),'GOAL_LEDGER_CHANGED'); return bool(row[2])
    @contextmanager
    def _transaction(self):
        with closing(self._connect()) as db,db:
            db.execute('BEGIN IMMEDIATE'); yield db
    def _live(self,db):
        require(not self._load(db),'GOAL_REVOKED'); require(time.time()<self.grant.expires_unix,'GOAL_EXPIRED')
    def _view(self,active=True):
        g=self.grant; f=project_durable_work_yield(g.work_id,store=self.store); snap=f.snapshot; ev=self.store.events(g.work_id); runs=project_workflow_runs(ev)
        require(str(self.store.path.resolve(strict=True))==g.store_path and len(ev)==snap.revision and self.store.snapshot(g.work_id)==snap and snap.work.work_digest==g.work_digest,'GOAL_WORK_CHANGED')
        require(len(runs)==1 and runs[0].run.workflow_run_id==g.workflow_run_id and runs[0].run.run_digest==g.workflow_run_digest and runs[0].run.binding==self.provider.binding and project_workflow_pack_binding(ev,g.workflow_run_id).pack==self.provider.pack and self.provider.pack.binding_digest==g.pack_digest and g.max_observations<=self.provider.scope.max_observations,'GOAL_PACK_CHANGED')
        if active: require(snap.state is WorkState.ACTIVE and f.kind.value=='none','GOAL_NOT_ACTIVE')
        return ev
    def revoke(self):
        with self._transaction() as db:
            self._load(db); db.execute('UPDATE goal SET revoked=1 WHERE id=1')
    def status(self):
        with closing(self._connect()) as db:
            revoked=self._load(db); rows=db.execute('SELECT request_id,kind,binding_digest,child_digest FROM reservations ORDER BY rowid').fetchall()
        return {'goal_digest':self.grant.digest,'revoked':revoked,'expired':time.time()>=self.grant.expires_unix,'reservations':[dict(zip(('request_id','kind','binding_digest','child_digest'),r)) for r in rows]}
    def _reserve(self,kind,rid,binding,child):
        limits={'worker':1,'controller':1,'dispatch':1,'observe':self.grant.max_observations,'artifact':1}
        with self._transaction() as db:
            self._live(db); self._view()
            require(db.execute('SELECT 1 FROM reservations WHERE request_id=?',(rid,)).fetchone() is None,'GOAL_SLOT_ALREADY_RESERVED_NO_REPLAY')
            require(db.execute('SELECT count(*) FROM reservations WHERE kind=?',(kind,)).fetchone()[0]<limits[kind],'GOAL_BUDGET_EXHAUSTED:'+kind)
            db.execute('INSERT INTO reservations VALUES (?,?,?,?)',(rid,kind,binding,child))
    def _check(self,rid,kind,binding,child):
        with closing(self._connect()) as db:
            self._live(db)
            require(db.execute('SELECT kind,binding_digest,child_digest FROM reservations WHERE request_id=?',(rid,)).fetchone()==(kind,binding,child),'GOAL_RESERVATION_CHANGED')
        self._view()
    def cognition(self,request,transport):
        ev=self._view(); roles=[r for r in project_role_runs(ev) if r.state in (RoleRunState.ACTIVE,RoleRunState.REQUESTED)]
        require(len(roles)==1 and roles[0].state is RoleRunState.REQUESTED and roles[0].request_id==request.request_id and request.work_id==self.grant.work_id and not any(x.request_id==request.request_id for x in project_cognition_handoffs(ev)),'GOAL_COGNITION_FRONTIER_CHANGED')
        role=roles[0]; g=self.grant; rid=request.request_id
        require(role.run.binding in self.provider.roles and request==p.prepare_role_request(self.store,g.work_id,self.provider),'GOAL_REQUEST_CHANGED')
        kind,conversation,parent=('worker',g.worker_conversation,g.worker_parent) if role.run.binding.role_id==p.WORKER else ('controller',g.controller_conversation,g.controller_parent)
        child=SingleTurnGrant.for_request(request,role_id=role.run.binding.role_id,conversation_id=conversation,parent_message_id=parent,expires_unix=g.expires_unix,reasoning_effort=g.reasoning_effort)
        self._reserve(kind,rid,request.request_digest,child.digest)
        ledger=SingleTurnCognitionAuthority.admit(SingleTurnCognitionAuthority.ledger_path(self.store,rid),self.store,child,approved_digest=child.digest)
        owner=self
        class Guard:
            def send_once(self,grant,prompt):
                require(grant==child,'GOAL_CHILD_CHANGED'); owner._check(rid,kind,request.request_digest,child.digest)
                return transport.send_once(grant,prompt)
        return PersistentCognitionPort(ledger,Guard())
    def capability(self,n,api_factory):
        ev=self._view(); pending=[x for x in project_capability_needs(ev) if x.state is CapabilityNeedState.PENDING]; g=self.grant
        require(pending==[n] and n.need.work_id==g.work_id and not any(x.need_id==n.need.need_id for x in project_capability_handoffs(ev)),'GOAL_CAPABILITY_FRONTIER_CHANGED')
        need=n.need; params=dict(need.parameters); common=dict(work_id=g.work_id,need_digest=need.need_digest,store_path=g.store_path)
        roles=project_role_runs(ev); require(len(roles)==2 and all(r.state is RoleRunState.COMPLETED for r in roles) and [r.run.binding for r in roles]==list(self.provider.roles),'GOAL_ROLE_REVIEW_REQUIRED')
        choice=p.worker_choice(roles[0].output_text,self.provider.scope)
        require(choice is not None and p.decision(roles[1].output_text,roles[0].output_text),'GOAL_ROLE_REVIEW_REQUIRED')
        selected=self.provider.scope.candidates[choice]
        if need.binding==d.BINDING and need.operation==d.OPERATION:
            require(params==selected,'GOAL_DISPATCH_OUTSIDE_SCOPE'); kind='dispatch'; child=d.DispatchGrant(**common,**params,expires_unix=g.expires_unix); digest=child.digest; cls=d.GitHubWorkflowDispatchPort
        elif need.binding==o.BINDING and need.operation==o.OPERATION:
            kind='observe'; child=o.RunObservationScope(**common,**params); digest=p.sha(p.canonical(asdict(child))); cls=o.GitHubRunObservationPort
        elif need.binding==a.BINDING and need.operation==a.OPERATION:
            kind='artifact'; child=a.ArtifactEvidenceScope(**common,**params); digest=p.sha(p.canonical(asdict(child))); cls=a.GitHubArtifactEvidencePort
            require(all(params[k]==getattr(self.provider.scope,k) for k in ('artifact_name','max_archive_bytes','max_uncompressed_bytes','max_members')),'GOAL_ARTIFACT_OUTSIDE_SCOPE')
        else: raise AuthorityStop('GOAL_OPERATION_DENIED')
        require(params['repository']==selected['repository'],'GOAL_REPOSITORY_CHANGED')
        # Reads must descend from this Work's reserved dispatch, not unrelated outcomes.
        if kind!='dispatch':
            caps=project_capability_needs(ev); source=caps[0]; require(source.need.binding==d.BINDING and dict(source.need.parameters)==selected and source.state is CapabilityNeedState.SUCCEEDED,'GOAL_DISPATCH_SOURCE_CHANGED')
            rows=self.status()['reservations']; require(any(r['kind']=='dispatch' and r['request_id']==source.need.need_id and r['binding_digest']==source.need.need_digest for r in rows),'GOAL_DISPATCH_NOT_RESERVED')
            require(params['run_id']==source.outcome.observation['run_id'] and params['run_attempt']==source.outcome.observation['run_attempt'],'GOAL_RUN_CHANGED')
        self._reserve(kind,need.need_id,need.need_digest,digest)
        api=api_factory(child); owner=self
        class Guard:
            def call(self,method,endpoint,body=None):
                owner._check(need.need_id,kind,need.need_digest,digest)
                require(method=='GET' or (kind=='dispatch' and method=='POST'),'GOAL_HTTP_METHOD_DENIED')
                return api.call(method,endpoint,body)
            def download(self,artifact_id,limit):
                owner._check(need.need_id,kind,need.need_digest,digest); require(kind=='artifact','GOAL_DOWNLOAD_DENIED'); return api.download(artifact_id,limit)
        kw=dict(store=self.store,api=Guard())
        if kind=='dispatch': return cls(**kw,grant=child,approved_digest=digest)
        return cls(**kw,scope=child)

class AuthorizedProbe:
    """Finite caller of existing composition. No new semantic engine or recovery."""
    def __init__(self,authority,*,transports,apis):
        self.authority=authority; self.transports=transports; self.apis=apis
    def drive(self,*,max_steps):
        require(type(max_steps) is int and 1<=max_steps<=64,'INVALID_STEP_BOUND')
        auth=self.authority; store=auth.store; provider=auth.provider; wid=auth.grant.work_id
        host=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider,instructions=provider,context=p.ProbeContext(store,wid,provider))
        used=0
        while used<max_steps:
            result=host.drive(wid,max_steps=1); used+=result['steps_used']
            if result['reason']=='bound_exhausted': continue
            if result['reason']!='route_missing': return {**result,'steps_used':used}
            ev=auth._view(); roles=[r for r in project_role_runs(ev) if r.state in (RoleRunState.ACTIVE,RoleRunState.REQUESTED)]
            if roles:
                if max_steps-used<2: return {**result,'reason':'bound_exhausted','steps_used':used}
                role=roles[0]; request=p.prepare_role_request(store,wid,provider); port=auth.cognition(request,self.transports[role.run.binding.role_id]); used+=1
                route=h.CognitionRoute(role.run.binding,PORT_ID,lambda _:port)
                host.roles[role.run.binding.binding_digest]=route
            else:
                n=next(n for n in project_capability_needs(ev) if n.state is CapabilityNeedState.PENDING); mod=next(m for m in (d,o,a) if n.need.binding==m.BINDING and n.need.operation==m.OPERATION)
                port=auth.capability(n,self.apis[mod.OPERATION]); host.capabilities[(mod.BINDING.binding_digest,mod.OPERATION)]=h.CapabilityRoute(mod.BINDING,mod.OPERATION,mod.HOST_ID,lambda _:port)
            # Run one step with only this freshly derived port. Never reuse it for another Need.
            require(used<max_steps,'STEP_BOUND_AFTER_RESERVATION_NO_REPLAY')
            result=host.drive(wid,max_steps=1); used+=result['steps_used']; host.roles.clear(); host.capabilities.clear()
            if result['reason']!='bound_exhausted': return {**result,'steps_used':used}
        return {'reason':'bound_exhausted','steps_used':used,'status':host.surface.status(wid)}

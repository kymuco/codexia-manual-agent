"""Pinned smoke-only effect authority. Fresh scopes only. Trusted local host, no implicit authority or completion."""
from dataclasses import asdict, dataclass
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import time
from codexia_manual_agent.delegation_core import project_delegations
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from tools import dw84_goal_authority_v1 as g, dw84_delegated_probe_pack_v1 as p, dw84_unified_research_v1 as u

from tools import dw87d_smoke_profile_v1 as smoke
from tools.dw87d_program_effect_authority_v1 import ProgramStop, require

@dataclass(frozen=True)
class EffectEnvelope:
    parent_id: str
    parent_digest: str
    store_path: str
    pack_digest: str
    expires_unix: int
    max_children: int
    max_dispatches: int
    max_model_sends: int
    max_observations: int
    max_artifacts: int
    max_draft_prs: int
    max_repairs: int
    child_grants: tuple[u.UnifiedGrant,...]
    basis_digest: str
    def __post_init__(self):
        require((self.max_children,self.max_dispatches,self.max_model_sends,self.max_observations,self.max_artifacts,self.max_draft_prs,self.max_repairs)==(1,2,8,smoke.OBS,2,1,1),'LIVE_SMOKE_EFFECT_CAPS')
        for k in ('max_children','max_dispatches','max_model_sends','max_observations','max_artifacts','max_draft_prs','max_repairs','expires_unix'):
            require(type(getattr(self,k)) is int and getattr(self,k)>0, 'INVALID_LIMIT:'+k)
        require(Path(self.store_path).is_absolute(), 'STORE_PATH')
        require(type(self.child_grants) is tuple and 1<=len(self.child_grants)<=8 and all(type(g) is u.UnifiedGrant for g in self.child_grants),'CHILD_GRANTS')
        require(len({g.work_id for g in self.child_grants})==len(self.child_grants) and all(g.work_id!=self.parent_id and g.store_path==self.store_path and g.pack_digest==self.pack_digest and g.expires_unix<=self.expires_unix for g in self.child_grants),'CHILD_SCOPE_CHANGED')
        require(len(self.child_grants)==1 and self.child_grants[0].max_observations==smoke.OBS and self.pack_digest==smoke.provider().pack.binding_digest,'LIVE_SMOKE_GRANT_SCOPE')
        chats=[c for g in self.child_grants for c in (g.worker_conversation,g.controller_conversation)]
        require(len(chats)==len(set(chats)),'CONVERSATION_REUSE_DENIED')
        for d in (self.parent_digest,self.pack_digest,self.basis_digest):
            require(type(d) is str and len(d)==64 and all(c in '0123456789abcdef' for c in d),'DIGEST')
    @property
    def digest(self):
        return p.sha(p.canonical({'schema':'codexia.dw87d.live-smoke-effects.v1','profile':smoke.profile(),'native_ceiling':{'model_sends':8,'dispatches':2,'draft_prs':1,'repairs':1,'artifacts':2},**asdict(self)}))

class EffectAuthority:
    @staticmethod
    def ledger_path(store,e):
        path=store.path.resolve(strict=True)
        return path.with_name(path.name+'.program-unified-effects-v1-'+p.sha(e.parent_id)+'.sqlite3')
    def __init__(self,store,envelope):
        require(type(store) is SqliteWorkStore and type(envelope) is EffectEnvelope,'TYPE')
        self.store,self.envelope=store,envelope
        self.path=self.ledger_path(store,envelope)
        require(self.path.is_file() and not self.path.is_symlink(),'LEDGER_MISSING')
        with closing(self._connect()) as db: self._load(db)
        self._parent(active=False)
    @classmethod
    def admit(cls,store,envelope,*,approved_digest):
        require(type(store) is SqliteWorkStore and type(envelope) is EffectEnvelope and approved_digest==envelope.digest,'EXACT_APPROVAL_REQUIRED')
        require(str(store.path.resolve(strict=True))==envelope.store_path,'STORE_CHANGED')
        snap=store.snapshot(envelope.parent_id)
        require(snap.work.work_digest==envelope.parent_digest and snap.state is WorkState.ACTIVE,'PARENT_CHANGED')
        require(time.time()<envelope.expires_unix,'PROGRAM_EXPIRED')
        path=cls.ledger_path(store,envelope)
        with path.open('xb'): pass
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('PRAGMA synchronous=FULL')
            db.execute('CREATE TABLE program (id INTEGER PRIMARY KEY CHECK(id=1), material TEXT NOT NULL, digest TEXT NOT NULL, revoked INTEGER NOT NULL CHECK(revoked IN (0,1)))')
            db.execute('INSERT INTO program VALUES(1,?,?,0)',(p.canonical(asdict(envelope)),envelope.digest))
            db.execute('CREATE TABLE allocation (work_id TEXT PRIMARY KEY, delegation_digest TEXT NOT NULL UNIQUE, grant_digest TEXT NOT NULL UNIQUE, observations INTEGER NOT NULL CHECK(observations>0))')
        return cls(store,envelope)
    def _connect(self):
        db=sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=30)
        db.execute('PRAGMA synchronous=FULL'); return db
    @contextmanager
    def _tx(self):
        with closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE'); yield db
    def _load(self,db):
        row=db.execute('SELECT material,digest,revoked FROM program WHERE id=1').fetchone()
        require(row is not None and row[:2]==(p.canonical(asdict(self.envelope)),self.envelope.digest),'PROGRAM_LEDGER_CHANGED')
        return bool(row[2])
    def _parent(self,*,active=True):
        e=self.envelope
        require(str(self.store.path.resolve(strict=True))==e.store_path,'STORE_CHANGED')
        snap=self.store.snapshot(e.parent_id); events=self.store.events(e.parent_id)
        require(snap.work.work_digest==e.parent_digest and len(events)==snap.revision and self.store.snapshot(e.parent_id)==snap,'PARENT_CHANGED')
        if active: require(snap.state is WorkState.ACTIVE,'PARENT_NOT_ACTIVE')
        return events
    def _live(self,db):
        require(not self._load(db),'PROGRAM_REVOKED'); require(time.time()<self.envelope.expires_unix,'PROGRAM_EXPIRED')
    def _binding(self,provider,grant):
        e=self.envelope
        require(type(provider) is u.UnifiedProvider and type(grant) is u.UnifiedGrant,'UNIFIED_ONLY')
        smoke.check_provider(provider)
        require(grant in e.child_grants and grant.pack_digest==provider.pack.binding_digest==e.pack_digest and grant.store_path==e.store_path and grant.expires_unix<=e.expires_unix,'CHILD_SCOPE_CHANGED')
        ev=self._parent(); require(all(x.child_work.work_id in {g.work_id for g in e.child_grants} for x in project_delegations(ev)),'UNPLANNED_CHILD'); matches=[x for x in project_delegations(ev) if x.child_work.work_id==grant.work_id]
        require(len(matches)==1 and matches[0].child_work.work_digest==grant.work_digest,'CHILD_NOT_OWNED')
        expected=u.UnifiedGrant.for_work(self.store,grant.work_id,provider,worker_conversation=grant.worker_conversation,worker_parent=grant.worker_parent,controller_conversation=grant.controller_conversation,controller_parent=grant.controller_parent,max_observations=grant.max_observations,expires_unix=grant.expires_unix,reasoning_effort=grant.reasoning_effort)
        require(expected==grant and self.store.snapshot(grant.work_id).state is WorkState.ACTIVE,'CHILD_GRANT_CHANGED')
        require(grant.max_observations<=provider.scope.max_observations and time.time()<grant.expires_unix,'CHILD_BUDGET_OR_EXPIRY')
        return (grant.work_id,matches[0].delegation_digest,grant.digest,grant.max_observations)
    def admit_child(self,provider,grant):
        require(not g.GoalAuthority.ledger_path(self.store,grant.work_id).exists(),'NATIVE_LEDGER_ALREADY_EXISTS')
        with self._tx() as db:
            self._live(db); row=self._binding(provider,grant)
            require(not db.execute('SELECT 1 FROM allocation WHERE work_id=?',(grant.work_id,)).fetchone(),'CHILD_ALREADY_RESERVED_NO_REPLAY')
            rows=self._checked_allocations(db); n,obs=len(rows),sum(x[3] for x in rows)
            e=self.envelope
            require(n+1<=min(e.max_children,e.max_draft_prs,e.max_repairs) and 2*(n+1)<=min(e.max_dispatches,e.max_artifacts) and 8*(n+1)<=e.max_model_sends and obs+grant.max_observations<=e.max_observations,'PROGRAM_BUDGET_EXHAUSTED')
            db.execute('INSERT INTO allocation VALUES(?,?,?,?)',row)
        # Crash/error after commit burns capacity; no automatic native re-admission.
        self.check(provider,grant)
        u.UnifiedAuthority.admit(self.store,provider,grant,approved_digest=grant.digest)
        return self.reopen_child(provider,grant)
    def _checked_allocations(self,db):
        rows=db.execute('SELECT work_id,delegation_digest,grant_digest,observations FROM allocation ORDER BY rowid').fetchall()
        links={x.child_work.work_id:x.delegation_digest for x in project_delegations(self._parent(active=False))}
        expected={g.work_id:(g.digest,g.max_observations) for g in self.envelope.child_grants}
        require(all(links.get(w)==d and expected.get(w)==(g,o) for w,d,g,o in rows),'PROGRAM_ALLOCATION_CHANGED')
        e=self.envelope; n=len(rows); obs=sum(x[3] for x in rows)
        require(n<=min(e.max_children,e.max_draft_prs,e.max_repairs) and 2*n<=min(e.max_dispatches,e.max_artifacts) and 8*n<=e.max_model_sends and obs<=e.max_observations,'PROGRAM_BUDGET_LEDGER_CHANGED')
        return rows
    def check(self,provider,grant):
        with self._tx() as db:
            self._live(db); row=self._binding(provider,grant)
            self._checked_allocations(db)
            require(db.execute('SELECT work_id,delegation_digest,grant_digest,observations FROM allocation WHERE work_id=?',(grant.work_id,)).fetchone()==row,'ALLOCATION_CHANGED')
    def reopen_child(self,provider,grant):
        self.check(provider,grant)
        return BoundUnified(self,provider,grant)
    def revoke(self):
        with self._tx() as db:
            self._load(db); db.execute('UPDATE program SET revoked=1 WHERE id=1')
    def status(self):
        with self._tx() as db:
            revoked=self._load(db)
            rows=self._checked_allocations(db)
        return {'digest':self.envelope.digest,'revoked':revoked,'expired':time.time()>=self.envelope.expires_unix,'allocations':rows,'reserved_dispatches':2*len(rows),'reserved_model_sends':8*len(rows),'reserved_draft_prs':len(rows),'reserved_repairs':len(rows),'reserved_observations':sum(x[3] for x in rows),'reserved_artifacts':2*len(rows),'profile':smoke.SCHEMA}

class BoundUnified(u.UnifiedAuthority):
    """Native fences call the additional program gate before every effect.
    An already admitted call is not retractable. Trusted local code is not sandboxed.
    """
    def __init__(self,program,provider,grant):
        require(type(program) is EffectAuthority,'PROGRAM_TYPE')
        self.program=program
        program.check(provider,grant)
        super().__init__(program.store,provider,grant)
    @classmethod
    def admit(cls,*args,**kwargs):
        raise ProgramStop('USE_PROGRAM_ADMISSION')
    def _gate(self): self.program.check(self.provider,self.grant)
    def _reserve(self,kind,rid,binding,child):
        self._gate(); return super()._reserve(kind,rid,binding,child)
    def _check(self,rid,kind,binding,child):
        super()._check(rid,kind,binding,child); self._gate()
    def cognition(self,request,transport):
        self._gate(); return super().cognition(request,transport)
    def capability(self,need,api_factory):
        self._gate(); return super().capability(need,api_factory)

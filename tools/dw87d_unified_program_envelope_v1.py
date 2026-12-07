"""One approval for a cognition and a fixture-effect subprogram.
Trusted local composition, not a security boundary against other Python callers.
No live adapters, dynamic effect evidence injection, or completion authority.
The master gate is the admission linearization point, not cancellation of in-flight calls.
"""
from dataclasses import asdict, dataclass
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import time
from codexia_manual_agent.delegation_core import project_delegations
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from tools import dw87b_program_cognition_host_v1 as c
from tools import dw87b_program_conversation_v1 as v
from tools import dw87d_program_effect_authority_v1 as e
from tools import dw84_unified_research_v1 as u

SCHEMA='codexia.dw87d.unified-program-envelope.v1'
require=e.require

@dataclass(frozen=True)
class Envelope:
    root_id: str
    root_digest: str
    expires_unix: int
    max_model_sends: int
    cognition: c.CognitionProgram
    effects: e.EffectEnvelope

    def __post_init__(self):
        a,b=self.cognition,self.effects
        require(type(a) is c.CognitionProgram and type(b) is e.EffectEnvelope,'ENVELOPE_SCOPE_TYPE')
        require(c.text(self.root_id) and c.digest(self.root_digest) and len({self.root_id,a.parent_id,b.parent_id})==3,'ENVELOPE_ROOT_SCOPE')
        require(a.store_path==b.store_path and all(g.work_id not in {self.root_id,a.parent_id,b.parent_id} for g in b.child_grants),'ENVELOPE_STORE_OR_CHILD_SCOPE')
        require(type(self.expires_unix) is int and self.expires_unix>=max(a.expires_unix,b.expires_unix),'ENVELOPE_EXPIRY')
        require(type(self.max_model_sends) is int and 1<=self.max_model_sends<=128 and a.max_sends+b.max_model_sends<=self.max_model_sends,'ENVELOPE_MODEL_BUDGET')
        chats={t.conversation for s in a.slots for t in s.turns}
        require(not chats.intersection(x for g in b.child_grants for x in (g.worker_conversation,g.controller_conversation)),'ENVELOPE_CHAT_OVERLAP')

    @property
    def digest(self):
        return c.sha(c.canonical(dict(schema=SCHEMA,policy='fixture only; partitioned caps; no regrant; master gate before external admission; no capability expansion',repository='owner/test',cognition_digest=self.cognition.digest,effects_digest=self.effects.digest,**asdict(self))))

class Authority:
    @staticmethod
    def ledger_path(store,scope):
        p=store.path.resolve(strict=True)
        return p.with_name(p.name+'.mixed-envelope-v1-'+c.sha(scope.root_id)+'.sqlite3')

    def __init__(self,store,scope):
        require(type(store) is SqliteWorkStore and type(scope) is Envelope,'ENVELOPE_TYPE')
        self.store,self.scope=store,scope
        self.path=self.ledger_path(store,scope)
        require(self.path.is_file() and not self.path.is_symlink(),'ENVELOPE_LEDGER_MISSING')
        with closing(self._connect()) as db: self._load(db)
        self._root(active=False)

    def _root(self,*,active=True):
        s=self.scope; store=self.store
        require(str(store.path.resolve(strict=True))==s.cognition.store_path,'ENVELOPE_STORE_CHANGED')
        snap=store.snapshot(s.root_id); ev=store.events(s.root_id)
        require(snap.work.work_digest==s.root_digest and len(ev)==snap.revision and store.snapshot(s.root_id)==snap,'ENVELOPE_ROOT_CHANGED')
        if active: require(snap.state is WorkState.ACTIVE,'ENVELOPE_ROOT_INACTIVE')
        links=project_delegations(ev)
        expected={s.cognition.parent_id:s.cognition.parent_digest,s.effects.parent_id:s.effects.parent_digest}
        require(len(links)==2 and {x.child_work.work_id:x.child_work.work_digest for x in links}==expected,'ENVELOPE_OWNERSHIP_CHANGED')
        for link in links:
            child=store.snapshot(link.child_work.work_id)
            require(child.work==link.child_work,'ENVELOPE_SUBPARENT_CHANGED')
            if active: require(child.state is WorkState.ACTIVE,'ENVELOPE_SUBPARENT_INACTIVE')

    def _connect(self):
        db=sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=30)
        db.execute('PRAGMA synchronous=FULL'); return db

    @contextmanager
    def _tx(self):
        with closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE'); yield db

    def _load(self,db):
        row=db.execute('SELECT material,digest,state FROM envelope WHERE id=1').fetchone()
        require(row is not None and row[:2]==(c.canonical(asdict(self.scope)),self.scope.digest) and row[2] in ('initializing','ready','revoked'),'ENVELOPE_LEDGER_CHANGED')
        return row[2]

    @classmethod
    def admit(cls,store,scope,*,approved_digest,plan,base):
        require(type(store) is SqliteWorkStore and type(scope) is Envelope and approved_digest==scope.digest,'ENVELOPE_EXACT_APPROVAL_REQUIRED')
        require(time.time()<min(scope.expires_unix,scope.cognition.expires_unix,scope.effects.expires_unix),'ENVELOPE_EXPIRED')
        v.validate_scope(scope.cognition,plan,base)
        # Check both subordinate ledgers before creating anything. No adoption,
        # migration or renewal of old approvals, including a revoked one.
        for p in (c.ProgramAuthority.ledger_path(store,scope.cognition.parent_id),e.EffectAuthority.ledger_path(store,scope.effects)):
            require(not p.exists() and not p.is_symlink(),'ENVELOPE_SUBLEDGER_ALREADY_EXISTS')
        path=cls.ledger_path(store,scope)
        # Validate parent/ownership before persisting the one-time fence.
        probe=object.__new__(cls); probe.store,probe.scope=store,scope; probe._root()
        require(store.snapshot(scope.cognition.parent_id).revision==0,'ENVELOPE_COGNITION_NOT_FRESH')
        effect_links=project_delegations(store.events(scope.effects.parent_id))
        require(len(effect_links)==len(scope.effects.child_grants) and {x.child_work.work_id:x.child_work.work_digest for x in effect_links}=={g.work_id:g.work_digest for g in scope.effects.child_grants},'ENVELOPE_EFFECT_CHILD_SCOPE')
        for g in scope.effects.child_grants:
            native=u.UnifiedAuthority.ledger_path(store,g.work_id)
            require(not native.exists() and not native.is_symlink(),'ENVELOPE_NATIVE_GRANT_ALREADY_EXISTS')
        with path.open('xb'): pass
        with closing(sqlite3.connect(path)) as db,db:
            db.execute('PRAGMA synchronous=FULL')
            db.execute("CREATE TABLE envelope(id INTEGER PRIMARY KEY CHECK(id=1),material TEXT NOT NULL,digest TEXT NOT NULL,state TEXT NOT NULL CHECK(state IN ('initializing','ready','revoked')))")
            db.execute("INSERT INTO envelope VALUES(1,?,?,'initializing')",(c.canonical(asdict(scope)),scope.digest))
        a=cls(store,scope)
        # The root transaction is held until both derived ledgers exist. A
        # crash leaves initializing durable, never a retryable approval.
        with a._tx() as db:
            require(a._load(db)=='initializing','ENVELOPE_INITIALIZATION_CHANGED')
            a._root(); require(time.time()<scope.expires_unix,'ENVELOPE_EXPIRED')
            v.Authority.admit(store,scope.cognition,approved_digest=scope.cognition.digest,plan=plan,base=base)
            e.EffectAuthority.admit(store,scope.effects,approved_digest=scope.effects.digest)
            db.execute("UPDATE envelope SET state='ready' WHERE id=1")
        return a

    def check(self,branch):
        require(branch in ('cognition','effects'),'ENVELOPE_BRANCH')
        with self._tx() as db:
            state=self._load(db)
            require(state=='ready','ENVELOPE_'+state.upper())
            self._root()
            expires=getattr(self.scope,branch).expires_unix
            require(time.time()<min(self.scope.expires_unix,expires),'ENVELOPE_EXPIRED')
        # A later revoke cannot retract an already admitted call.

    def cognition_program(self,plan,*,base,transports):
        self.check('cognition')
        a=v.Authority(self.store,self.scope.cognition)
        return BoundProgram(self,a,plan,scope=base,transports=transports)

    def effect_child(self,provider,grant,*,admit=False):
        self.check('effects')
        a=e.EffectAuthority(self.store,self.scope.effects)
        if admit: a.admit_child(provider,grant)
        return BoundEffect(self,a,provider,grant)

    def effect_evidence(self,provider,grant):
        """After explicit effects closure, read source without new permissions."""
        from tools import dw87d_effect_evidence_bridge_v1 as bridge
        return bridge.reconstruct(e.EffectAuthority(self.store,self.scope.effects),provider,grant)

    def close_effects(self):
        self.check('effects')
        e.EffectAuthority(self.store,self.scope.effects).revoke()

    def revoke(self):
        # Root revoke is durable first; all our wrappers now deny new calls.
        # Derived revocation is separate and may be retried for cleanup only.
        with self._tx() as db:
            self._load(db); db.execute("UPDATE envelope SET state='revoked' WHERE id=1")
        results={}
        for name,cls,scope,path in (
            ('cognition',v.Authority,self.scope.cognition,c.ProgramAuthority.ledger_path(self.store,self.scope.cognition.parent_id)),
            ('effects',e.EffectAuthority,self.scope.effects,e.EffectAuthority.ledger_path(self.store,self.scope.effects))):
            if path.exists():
                cls(self.store,scope).revoke(); results[name]='revoked'
            else: results[name]='absent'
        return results

    def status(self):
        with self._tx() as db: state=self._load(db)
        return dict(schema=SCHEMA,digest=self.scope.digest,state=state,expired=time.time()>=self.scope.expires_unix,max_model_sends=self.scope.max_model_sends,partitioned_model_sends=self.scope.cognition.max_sends+self.scope.effects.max_model_sends,live_authorized=False,work_completion=False)

class BoundProgram(v.Program):
    def __init__(self,master,a,plan,*,scope,transports):
        require(type(master) is Authority and a.scope==master.scope.cognition and a.store.path.resolve()==master.store.path.resolve(),'ENVELOPE_COGNITION_SCOPE')
        self.master=master
        master.check('cognition')
        class Guard:
            def __init__(self,t): self.t=t
            def send_once(self,grant,prompt):
                master.check('cognition')
                return self.t.send_once(grant,prompt)
        require(all(callable(getattr(t,'send_once',None)) for ts in transports.values() for t in ts.values()),'ENVELOPE_TRANSPORT_TYPE')
        super().__init__(a,plan,scope=scope,transports={k:{r:Guard(t) for r,t in ts.items()} for k,ts in transports.items()})
    def drive(self,*,max_steps=64):
        self.master.check('cognition')
        return super().drive(max_steps=max_steps)

class BoundEffect(e.BoundUnified):
    def __init__(self,master,program,provider,grant):
        require(type(master) is Authority and program.envelope==master.scope.effects and program.store.path.resolve()==master.store.path.resolve(),'ENVELOPE_EFFECT_SCOPE')
        self.master=master; master.check('effects'); super().__init__(program,provider,grant)
    def _gate(self):
        super()._gate(); self.master.check('effects')

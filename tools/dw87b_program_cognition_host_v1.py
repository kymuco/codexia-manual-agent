"""Versioned program-owned cognition route. No capability/experiment authority.

Trusted host owns the store, provider/context registry and transport; this is
not a sandbox against another trusted Python caller. No legacy files changed.
An admitted send is irreversible; revoke blocks later admissions, not in-flight
calls or receipt recording. One owner per Work is required by native Gen2.
"""
from __future__ import annotations
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import sqlite3
import time

from codexia_manual_agent.delegation_core import project_delegations
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from codexia_manual_agent.workflow_core import project_workflow_runs
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.role_core import (RoleAdmission, RoleRunState,
    project_role_runs, project_cognition_handoffs)
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.workflow_orchestration.role_cognition import RoleCognitionMaterializationService
from codexia_manual_agent.standalone_host.persistent_cognition import (
    SingleTurnGrant, SingleTurnCognitionAuthority, PersistentCognitionPort, PORT_ID)
from tools.dw84_host_composition_v1 import ComposedWorkHost, CognitionRoute

class ProgramDenied(RuntimeError): pass

def require(ok, reason):
    if not ok: raise ProgramDenied(reason)

def canonical(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)

def sha(value): return hashlib.sha256(value.encode('utf-8')).hexdigest()

def text(v): return type(v) is str and bool(v) and v.strip()==v

def digest(v): return text(v) and len(v)==64 and all(c in '0123456789abcdef' for c in v)

@dataclass(frozen=True)
class TurnSlot:
    role_digest: str
    conversation: str
    parent_message: str
    def __post_init__(self):
        require(digest(self.role_digest) and text(self.conversation) and text(self.parent_message),'TURN_SLOT_INVALID')

@dataclass(frozen=True)
class ChildSlot:
    slot_id: str
    objective: str
    pack_digest: str
    workflow_digest: str
    turns: tuple[TurnSlot,...]
    def __post_init__(self):
        require(text(self.slot_id) and text(self.objective) and digest(self.pack_digest) and digest(self.workflow_digest),'CHILD_SLOT_INVALID')
        require(type(self.turns) is tuple and 1<=len(self.turns)<=16 and all(type(t) is TurnSlot for t in self.turns),'TURN_SLOTS_INVALID')
        require(len({t.role_digest for t in self.turns})==len(self.turns),'REPEATED_ROLE_NOT_SUPPORTED')

@dataclass(frozen=True)
class CognitionProgram:
    parent_id: str
    parent_digest: str
    store_path: str
    basis_digest: str
    expires_unix: int
    max_sends: int
    slots: tuple[ChildSlot,...]
    reasoning_effort: str='high'
    def __post_init__(self):
        require(text(self.parent_id) and digest(self.parent_digest) and digest(self.basis_digest) and text(self.store_path) and Path(self.store_path).is_absolute(),'PROGRAM_BINDING_INVALID')
        require(type(self.max_sends) is int and 1<=self.max_sends<=64 and type(self.expires_unix) is int and self.expires_unix>0,'PROGRAM_BUDGET_INVALID')
        require(type(self.slots) is tuple and 1<=len(self.slots)<=32 and all(type(s) is ChildSlot for s in self.slots),'PROGRAM_SLOTS_INVALID')
        require(len({s.slot_id for s in self.slots})==len(self.slots),'DUPLICATE_CHILD_SLOT')
        anchors=[(t.conversation,t.parent_message) for s in self.slots for t in s.turns]
        require(len(set(anchors))==len(anchors),'REUSED_CONVERSATION_ANCHOR')
        require(self.reasoning_effort in ('medium','high'),'PROGRAM_MODEL_INVALID')
    @property
    def digest(self):
        return sha(canonical({'schema':'codexia.program-cognition.v1','capabilities':[],**asdict(self)}))

class ProgramAuthority:
    @staticmethod
    def ledger_path(store,parent_id):
        p=store.path.resolve(strict=True)
        return p.with_name(p.name+'.program-cognition-v1-'+sha(parent_id)+'.sqlite3')
    def __init__(self,store,scope):
        require(type(store) is SqliteWorkStore and type(scope) is CognitionProgram,'PROGRAM_TYPE')
        self.store,self.scope=store,scope
        self.path=self.ledger_path(store,scope.parent_id)
        require(self.path.is_file() and not self.path.is_symlink(),'PROGRAM_LEDGER_MISSING')
        with closing(self._connect()) as db: self._load(db)
        self._parent(active=False)
    @classmethod
    def admit(cls,store,scope,*,approved_digest):
        require(type(store) is SqliteWorkStore and type(scope) is CognitionProgram and approved_digest==scope.digest,'EXACT_PROGRAM_APPROVAL_REQUIRED')
        require(str(store.path.resolve(strict=True))==scope.store_path,'PROGRAM_STORE_CHANGED')
        snap=store.snapshot(scope.parent_id)
        require(snap.work.work_digest==scope.parent_digest and snap.state is WorkState.ACTIVE and time.time()<scope.expires_unix,'PROGRAM_PARENT_OR_EXPIRY')
        path=cls.ledger_path(store,scope.parent_id)
        # No migration/replacement/regrant. Partial initialization fails closed.
        with path.open('xb'): pass
        with closing(sqlite3.connect(path)) as db,db:
            db.execute('PRAGMA synchronous=FULL')
            db.execute('CREATE TABLE program(id INTEGER PRIMARY KEY CHECK(id=1), material TEXT NOT NULL, digest TEXT NOT NULL, revoked INTEGER NOT NULL CHECK(revoked IN(0,1)))')
            db.execute('INSERT INTO program VALUES(1,?,?,0)',(canonical(asdict(scope)),scope.digest))
            db.execute('CREATE TABLE child(slot_id TEXT PRIMARY KEY, work_id TEXT UNIQUE NOT NULL, work_digest TEXT NOT NULL, delegation_digest TEXT UNIQUE NOT NULL, quota INTEGER NOT NULL CHECK(quota>0))')
            db.execute('CREATE TABLE turn(slot_id TEXT NOT NULL, role_digest TEXT NOT NULL, request_id TEXT UNIQUE NOT NULL, request_digest TEXT NOT NULL, grant_digest TEXT NOT NULL, send_admitted INTEGER NOT NULL CHECK(send_admitted IN(0,1)), PRIMARY KEY(slot_id,role_digest))')
        return cls(store,scope)
    def _connect(self):
        db=sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=30)
        db.execute('PRAGMA synchronous=FULL'); return db
    @contextmanager
    def _tx(self):
        with closing(self._connect()) as db,db:
            db.execute('BEGIN IMMEDIATE'); yield db
    def _load(self,db):
        row=db.execute('SELECT material,digest,revoked FROM program WHERE id=1').fetchone()
        require(row is not None and row[:2]==(canonical(asdict(self.scope)),self.scope.digest) and row[2] in (0,1),'PROGRAM_LEDGER_CHANGED')
        return bool(row[2])
    def _parent(self,*,active=True):
        require(str(self.store.path.resolve(strict=True))==self.scope.store_path,'PROGRAM_STORE_CHANGED')
        snap=self.store.snapshot(self.scope.parent_id); ev=self.store.events(self.scope.parent_id)
        require(snap.work.work_digest==self.scope.parent_digest and len(ev)==snap.revision and self.store.snapshot(self.scope.parent_id)==snap,'PROGRAM_PARENT_CHANGED')
        if active: require(snap.state is WorkState.ACTIVE,'PROGRAM_PARENT_INACTIVE')
        return ev
    def _live(self,db):
        require(not self._load(db),'PROGRAM_REVOKED'); require(time.time()<self.scope.expires_unix,'PROGRAM_EXPIRED')
    def _slot(self,slot_id):
        matches=[s for s in self.scope.slots if s.slot_id==slot_id]
        require(len(matches)==1,'PROGRAM_SLOT_UNKNOWN'); return matches[0]
    def _binding(self,slot,wid,provider,*,fresh=False):
        ev=self._parent(); links=[d for d in project_delegations(ev) if d.child_work.work_id==wid]
        require(len(links)==1,'PROGRAM_CHILD_NOT_OWNED')
        snap=self.store.snapshot(wid); events=self.store.events(wid); runs=project_workflow_runs(events)
        require(snap.work==links[0].child_work and snap.work.objective==slot.objective and snap.state is WorkState.ACTIVE and len(events)==snap.revision and self.store.snapshot(wid)==snap,'PROGRAM_CHILD_CHANGED')
        require(len(runs)==1 and runs[0].run.binding==provider.binding and provider.binding.binding_digest==slot.workflow_digest,'PROGRAM_WORKFLOW_CHANGED')
        pin=project_workflow_pack_binding(events,runs[0].run.workflow_run_id)
        require(pin is not None and pin.pack==provider.pack and provider.pack.binding_digest==slot.pack_digest,'PROGRAM_PACK_CHANGED')
        # This slice may inspect cognition-only prefixes of trusted packs, but
        # refuses packs containing a capability member at admission (see tests).
        require(all(m.kind.value in ('workflow','role') for m in provider.pack.members),'PROGRAM_CAPABILITY_PACK_DENIED')
        require(tuple(r.binding_digest for r in provider.roles)==tuple(t.role_digest for t in slot.turns),'PROGRAM_ROLE_SCOPE_CHANGED')
        require(not project_capability_needs(events),'PROGRAM_CAPABILITY_DENIED')
        roles=project_role_runs(events)
        if fresh: require(not roles and not project_cognition_handoffs(events),'PROGRAM_CHILD_NOT_FRESH')
        require(len(roles)<=len(slot.turns) and all(r.run.binding.binding_digest==slot.turns[i].role_digest for i,r in enumerate(roles)),'PROGRAM_ROLE_ORDER_CHANGED')
        return (slot.slot_id,wid,snap.work.work_digest,links[0].delegation_digest,len(slot.turns)),roles
    def admit_child(self,slot_id,wid,provider):
        slot=self._slot(slot_id)
        with self._tx() as db:
            self._live(db); row,_=self._binding(slot,wid,provider,fresh=True)
            require(not db.execute('SELECT 1 FROM child WHERE slot_id=? OR work_id=?',(slot_id,wid)).fetchone(),'PROGRAM_CHILD_ALREADY_RESERVED')
            n=db.execute('SELECT coalesce(sum(quota),0) FROM child').fetchone()[0]
            require(n+row[-1]<=self.scope.max_sends,'PROGRAM_BUDGET_EXHAUSTED')
            db.execute('INSERT INTO child VALUES(?,?,?,?,?)',row)
    def _check(self,db,slot,wid,provider):
        self._live(db); row,roles=self._binding(slot,wid,provider)
        require(db.execute('SELECT slot_id,work_id,work_digest,delegation_digest,quota FROM child WHERE slot_id=?',(slot.slot_id,)).fetchone()==row,'PROGRAM_ALLOCATION_CHANGED')
        return roles
    def _reserve(self,slot,wid,provider,request):
        with self._tx() as db:
            roles=self._check(db,slot,wid,provider)
            active=[r for r in roles if r.state in (RoleRunState.ACTIVE,RoleRunState.REQUESTED)]
            require(len(active)==1 and active[0].state is RoleRunState.REQUESTED and active[0].request_id==request.request_id and active[0].request_digest==request.request_digest and request.work_id==wid,'PROGRAM_REQUEST_CHANGED')
            role=active[0]; turn=slot.turns[len(roles)-1]
            require(role.run.binding.binding_digest==turn.role_digest,'PROGRAM_ROLE_CHANGED')
            grant=SingleTurnGrant.for_request(request,role_id=role.run.binding.role_id,conversation_id=turn.conversation,parent_message_id=turn.parent_message,expires_unix=self.scope.expires_unix,reasoning_effort=self.scope.reasoning_effort)
            require(not db.execute('SELECT 1 FROM turn WHERE request_id=? OR (slot_id=? AND role_digest=?)',(request.request_id,slot.slot_id,turn.role_digest)).fetchone(),'PROGRAM_TURN_ALREADY_RESERVED_NO_REPLAY')
            db.execute('INSERT INTO turn VALUES(?,?,?,?,?,0)',(slot.slot_id,turn.role_digest,request.request_id,request.request_digest,grant.digest))
        return grant
    def _admit_send(self,slot,wid,provider,grant):
        # Linearization point for external admission. A revoke committed before
        # this transaction denies the send; later revocation cannot retract it.
        with self._tx() as db:
            roles=self._check(db,slot,wid,provider)
            role=roles[-1]
            require(role.state is RoleRunState.REQUESTED and role.request_id==grant.request_id and role.request_digest==grant.request_digest,'PROGRAM_SEND_FRONTIER_CHANGED')
            expected=(slot.slot_id,role.run.binding.binding_digest,grant.request_id,grant.request_digest,grant.digest,0)
            require(db.execute('SELECT slot_id,role_digest,request_id,request_digest,grant_digest,send_admitted FROM turn WHERE request_id=?',(grant.request_id,)).fetchone()==expected,'PROGRAM_SEND_NOT_RESERVED_OR_ALREADY_ADMITTED')
            db.execute('UPDATE turn SET send_admitted=1 WHERE request_id=?',(grant.request_id,))
    def revoke(self):
        with self._tx() as db:
            self._load(db); db.execute('UPDATE program SET revoked=1 WHERE id=1')
    def status(self):
        with self._tx() as db:
            revoked=self._load(db); children=db.execute('SELECT slot_id,work_id,quota FROM child ORDER BY slot_id').fetchall()
            turns=db.execute('SELECT slot_id,role_digest,request_id,grant_digest,send_admitted FROM turn ORDER BY rowid').fetchall()
            return {'program_digest':self.scope.digest,'revoked':revoked,'expired':time.time()>=self.scope.expires_unix,'allocated_sends':sum(x[2] for x in children),'send_admissions':sum(x[-1] for x in turns),'children':children,'turns':turns,'capability_authorized':False}

class ProgramCognitionHost:
    """Finite composition, no scheduling, no model-driven capability factories.
    Uses native materialization, native single-turn ledger and Gen2 progression.
    All route creation is inside this entrypoint; transport is trusted injection.
    """
    def __init__(self,authority,slot_id,wid,provider,context,*,transports):
        require(type(authority) is ProgramAuthority,'PROGRAM_AUTHORITY_REQUIRED')
        self.authority,self.slot,self.wid,self.provider,self.context=authority,authority._slot(slot_id),wid,provider,context
        self.transports=dict(transports)
        require(set(self.transports)=={t.role_digest for t in self.slot.turns} and all(callable(getattr(t,'send_once',None)) for t in self.transports.values()),'PROGRAM_TRANSPORT_SCOPE_CHANGED')
    def _host(self,routes=()):
        return ComposedWorkHost(store=self.authority.store,selector=self.provider.selector,plugin_service=self.provider,instructions=self.provider,context=self.context,cognition_routes=routes)
    def drive(self,*,max_steps):
        require(type(max_steps) is int and 1<=max_steps<=64,'PROGRAM_STEP_BOUND')
        a,s,w,p=self.authority,self.slot,self.wid,self.provider; store=a.store
        used=0
        while used<max_steps:
            with a._tx() as db: a._check(db,s,w,p)
            result=self._host().drive(w,max_steps=1); used+=result['steps_used']
            if result['reason']=='bound_exhausted': continue
            if result['reason']!='route_missing': return {**result,'steps_used':used}
            if 'need_id' in result: raise ProgramDenied('PROGRAM_CAPABILITY_DENIED')
            if max_steps-used<2: return {**result,'reason':'bound_exhausted','steps_used':used}
            with a._tx() as db:
                roles=a._check(db,s,w,p)
                active=[r for r in roles if r.state in (RoleRunState.ACTIVE,RoleRunState.REQUESTED)]
                require(len(active)==1,'PROGRAM_REQUEST_ROLE'); r=active[0]
            svc=RoleCognitionMaterializationService(store=store,instructions=p,context=self.context)
            if r.state is RoleRunState.ACTIVE:
                req=svc.prepare_request(work_id=w,role_run_id=r.run.role_run_id).request
                RoleAdmission(store).admit_request(req); used+=1
            else: req=svc.rematerialize_request(work_id=w,role_run_id=r.run.role_run_id).request
            grant=a._reserve(s,w,p,req)
            ledger=SingleTurnCognitionAuthority.admit(SingleTurnCognitionAuthority.ledger_path(store,req.request_id),store,grant,approved_digest=grant.digest)
            transport=self.transports[r.run.binding.binding_digest]
            class Guard:
                def send_once(self,actual,prompt):
                    require(actual==grant,'PROGRAM_GRANT_CHANGED'); a._admit_send(s,w,p,actual)
                    return transport.send_once(actual,prompt)
            port=PersistentCognitionPort(ledger,Guard())
            route=CognitionRoute(r.run.binding,PORT_ID,lambda _:port)
            result=self._host((route,)).drive(w,max_steps=1); used+=result['steps_used']
            if result['reason']!='bound_exhausted': return {**result,'steps_used':used}
        return {'reason':'bound_exhausted','steps_used':used,'status':self._host().surface.status(w)}

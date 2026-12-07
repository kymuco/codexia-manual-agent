"""Fixture-only mixed runtime: pre-review -> native effects -> reconstructed evidence -> post-review.
One fresh root approval, fixed partitions, deterministic deferred cognition scope.
Trusted local adapters only. No live repository, no regrant/replay or completion.
Interrupted programs are sealed rather than resumed; native receipts remain evidence.
"""
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
import json, sqlite3, time
from pathlib import Path
from codexia_manual_agent.delegation_core import project_delegations
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from tools import dw87b_program_cognition_host_v1 as c
from tools import dw87b_program_conversation_v1 as v
from tools import dw87b_program_continuation_v1 as cont
from tools import dw87b_program_progression_v1 as prog
from tools import dw86_research_synthesis_v1 as syn
from tools import dw87d_unified_program_envelope_v1 as env
from tools import dw87d_program_effect_authority_v1 as e
from tools import dw87d_effect_evidence_bridge_v1 as bridge
from tools import dw84_unified_research_v1 as u
from tools.dw85_standalone_driver_v1 import owner

SCHEMA='codexia.dw87d.mixed-runtime.v1'
POLICY='fixture owner/test; terminal pre approve gates fixed effect work; two exact fixture reports; integer measurement direction only; derive one post pack from reconstructed evidence; 2 post sends; four slices of 64 steps per stage; no replay or completion'
OBJECTIVE='Interpret the two verified fixture report measurements and their provenance. Compare direction only; no claim of improvement, real science, or further execution.'
require=e.require

@dataclass(frozen=True)
class Scope:
    initial: env.Envelope
    post_parent_id: str
    post_parent_digest: str
    post_chats: tuple[tuple[str,str],tuple[str,str]]
    max_model_sends: int
    def __post_init__(self):
        i=self.initial
        require(type(i) is env.Envelope,'MIXED_INITIAL_SCOPE')
        require(c.text(self.post_parent_id) and c.digest(self.post_parent_digest) and self.post_parent_id not in {i.root_id,i.cognition.parent_id,i.effects.parent_id,*(g.work_id for g in i.effects.child_grants)},'MIXED_POST_PARENT')
        require(type(self.post_chats) is tuple and len(self.post_chats)==2 and all(type(x) is tuple and len(x)==2 and all(c.text(z) for z in x) and not x[1].startswith('@previous:') for x in self.post_chats),'MIXED_POST_ANCHORS')
        old={t.conversation for s in i.cognition.slots for t in s.turns}|{x for g in i.effects.child_grants for x in (g.worker_conversation,g.controller_conversation)}
        chats={x[0] for x in self.post_chats}
        require(len(chats)==2 and not old.intersection(chats),'MIXED_CHAT_OVERLAP')
        require(type(self.max_model_sends) is int and i.max_model_sends+2<=self.max_model_sends<=128,'MIXED_MODEL_BUDGET')
        require(len(i.effects.child_grants)==1 and i.effects.max_children==1 and i.effects.max_dispatches==2 and i.effects.max_artifacts==2 and i.effects.max_draft_prs==1 and i.effects.max_repairs==1 and i.effects.max_model_sends==8,'MIXED_EFFECT_PARTITION')
    @property
    def digest(self):
        return c.sha(c.canonical(dict(schema=SCHEMA,policy=POLICY,post_objective=OBJECTIVE,initial_digest=self.initial.digest,**asdict(self))))


def post_material(scope,pre,evidence):
    require(pre['reason']=='review_approved_stop' and pre['path'] and pre['path'][-1]['decision']=='approve' and pre['program_digest']==scope.initial.cognition.digest,'MIXED_PRE_REVIEW')
    require(evidence['repository']=='owner/test' and evidence['program_digest']==scope.initial.effects.digest and evidence['grant_digest']==scope.initial.effects.child_grants[0].digest and evidence['source_program_revoked'] is True and evidence['execution_authorized'] is False,'MIXED_SOURCE_SCOPE')
    reports=evidence['reports']; require(len(reports)==2 and reports[0]['run_id']!=reports[1]['run_id'] and reports[0]['source_sha']==reports[1]['source_sha'],'MIXED_TWO_MATCHED_REPORTS_REQUIRED')
    vals=[]
    for r in reports:
        d=json.loads(r['report_json_text'])
        require(set(d)=={'run_id','run_attempt','source_sha','measurement'} and type(d['measurement']) is int and abs(d['measurement'])<=10**12,'MIXED_FIXTURE_REPORT_SCHEMA')
        vals.append(d['measurement'])
    x,y=vals; direction='higher' if y>x else 'lower' if y<x else 'equal'; k='fixture/second/measurement/first'
    material=dict(source=dict(grant_revoked=True,bridge=evidence,pre_review=pre['path'][-1]),evidence_sha256=c.sha(c.canonical(dict(pre=pre['path'][-1]['result_sha256'],effect=evidence['evidence_sha256']))),validator_id=SCHEMA,comparisons={k:dict(mean_direction=direction,first=x,second=y,run_ids=[r['run_id'] for r in reports])},required_ids=[k],expected_assessment='mixed',limitations=['fixture only; measurement direction is not improvement','no scientific validation or execution permission'],aggregation='Exact integer fixture measurement comparison, not a population mean.',protocol=dict(policy=POLICY))
    base=syn.SynthesisScope(c.canonical(material)); plan=cont.Plan(cont.evidence_digest(base),'post',(prog.Stage('post'),)); p=cont.Provider(base,plan,'post')
    slots=(c.ChildSlot('post',OBJECTIVE,p.pack.binding_digest,p.binding.binding_digest,tuple(c.TurnSlot(b.binding_digest,*a) for b,a in zip(p.roles,scope.post_chats))),)
    derived=c.CognitionProgram(scope.post_parent_id,scope.post_parent_digest,scope.initial.cognition.store_path,v.basis(plan),scope.initial.expires_unix,2,slots,scope.initial.cognition.reasoning_effort)
    return base,plan,derived

class Runtime:
    def __init__(self,store,scope,*,plan,base,provider,pre_transports,effect_transports,apis,post_transports):
        require(type(store) is SqliteWorkStore and type(scope) is Scope,'MIXED_TYPE')
        self.store,self.scope=store,scope; self.i=scope.initial
        self.plan,self.base,self.provider=plan,base,provider
        self.pre_transports,self.effect_transports,self.apis,self.post_transports=pre_transports,effect_transports,apis,post_transports
        self.g=self.i.effects.child_grants[0]
        require(type(provider) is u.UnifiedProvider and provider.scope.repository=='owner/test' and provider.pack.binding_digest==self.g.pack_digest and all(x['repository']=='owner/test' for x in provider.probe.candidates),'MIXED_FIXTURE_PROVIDER')
        v.validate_scope(self.i.cognition,plan,base)
        # Same root one-time namespace as envelope v1; cannot attach old master.
        self.path=env.Authority.ledger_path(store,self.i)
        self.control=self.path.with_suffix('.control')
        self._root(active=False)
    def _root(self,*,active=True):
        i=self.i; st=self.store
        require(str(st.path.resolve(strict=True))==i.cognition.store_path,'MIXED_STORE_CHANGED')
        expected={i.cognition.parent_id:i.cognition.parent_digest,i.effects.parent_id:i.effects.parent_digest,self.scope.post_parent_id:self.scope.post_parent_digest}
        snap=st.snapshot(i.root_id); ev=st.events(i.root_id)
        require(snap.work.work_digest==i.root_digest and len(ev)==snap.revision and st.snapshot(i.root_id)==snap,'MIXED_ROOT_CHANGED')
        links=project_delegations(ev)
        require(len(links)==3 and {x.child_work.work_id:x.child_work.work_digest for x in links}==expected,'MIXED_OWNERSHIP_CHANGED')
        if active: require(snap.state is WorkState.ACTIVE,'MIXED_ROOT_INACTIVE')
        for link in links:
            child=st.snapshot(link.child_work.work_id)
            require(child.work==link.child_work and (not active or child.state is WorkState.ACTIVE),'MIXED_CHILD_CHANGED')
    def _paths(self):
        return (c.ProgramAuthority.ledger_path(self.store,self.i.cognition.parent_id),e.EffectAuthority.ledger_path(self.store,self.i.effects),c.ProgramAuthority.ledger_path(self.store,self.scope.post_parent_id))
    @contextmanager
    def _tx(self):
        require(self.path.is_file() and not self.path.is_symlink(),'MIXED_LEDGER_MISSING')
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=30)) as db,db:
            db.execute('PRAGMA synchronous=FULL'); db.execute('BEGIN IMMEDIATE'); yield db
    def _load(self,db):
        row=db.execute('SELECT material,digest,phase,post_scope,post_digest,stop,stop_digest FROM mixed WHERE id=1').fetchone()
        require(row is not None and row[:2]==(c.canonical(asdict(self.scope)),self.scope.digest) and row[2] in ('initializing','ready','pre','effect','post','revoked'),'MIXED_LEDGER_CHANGED')
        require((row[3] is None)==(row[4] is None) and (row[5] is None)==(row[6] is None),'MIXED_LEDGER_PAIR')
        if row[3] is not None: require(c.sha(row[3])==row[4],'MIXED_POST_SCOPE_DIGEST')
        if row[5] is not None: require(row[2]=='revoked' and c.sha(row[5])==row[6],'MIXED_STOP_DIGEST')
        return row
    def admit(self,approved_digest):
        require(approved_digest==self.scope.digest,'MIXED_EXACT_APPROVAL_REQUIRED')
        self._root(); i=self.i; require(time.time()<min(i.expires_unix,i.cognition.expires_unix,i.effects.expires_unix),'MIXED_EXPIRED')
        require(all(not p.exists() and not p.is_symlink() for p in (*self._paths(),self.path,u.UnifiedAuthority.ledger_path(self.store,self.g.work_id))),'MIXED_PRIOR_AUTHORITY')
        require(self.store.snapshot(i.cognition.parent_id).revision==self.store.snapshot(self.scope.post_parent_id).revision==0,'MIXED_FRESH_COGNITION_REQUIRED')
        links=project_delegations(self.store.events(i.effects.parent_id))
        require(len(links)==1 and links[0].child_work.work_id==self.g.work_id and links[0].child_work.work_digest==self.g.work_digest,'MIXED_EFFECT_OWNERSHIP')
        with self.path.open('xb'): pass
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute('PRAGMA synchronous=FULL'); db.execute('CREATE TABLE mixed(id INTEGER PRIMARY KEY CHECK(id=1),material TEXT,digest TEXT,phase TEXT,post_scope TEXT,post_digest TEXT,stop TEXT,stop_digest TEXT)')
            db.execute("INSERT INTO mixed VALUES(1,?,?,'initializing',NULL,NULL,NULL,NULL)",(c.canonical(asdict(self.scope)),self.scope.digest))
        self.control.mkdir()
        with self._tx() as db:
            require(self._load(db)[2]=='initializing','MIXED_INITIALIZATION_CHANGED')
            v.Authority.admit(self.store,i.cognition,approved_digest=i.cognition.digest,plan=self.plan,base=self.base)
            e.EffectAuthority.admit(self.store,i.effects,approved_digest=i.effects.digest)
            db.execute("UPDATE mixed SET phase='ready' WHERE id=1")
    def _gate(self,phase):
        with self._tx() as db:
            require(self._load(db)[2]==phase,'MIXED_PHASE_DENIED')
            self._root(); require(time.time()<self.i.expires_unix,'MIXED_EXPIRED')
    def _local_admission(self,phase,action):
        # Serialize local derivative admission with master revocation. No external calls here.
        with self._tx() as db:
            require(self._load(db)[2]==phase,'MIXED_PHASE_DENIED')
            self._root(); require(time.time()<self.i.expires_unix,'MIXED_EXPIRED')
            return action()
    def _advance(self,old,new,post=None):
        with self._tx() as db:
            require(self._load(db)[2]==old,'MIXED_PHASE_CHANGED'); self._root(); require(time.time()<self.i.expires_unix,'MIXED_EXPIRED')
            if post is not None:
                raw=c.canonical(asdict(post)); db.execute('UPDATE mixed SET post_scope=?,post_digest=? WHERE id=1',(raw,c.sha(raw)))
            db.execute('UPDATE mixed SET phase=? WHERE id=1',(new,))
    def _guarded(self,ts,phase,verify=None):
        runtime=self
        class Guard:
            def __init__(self,t): self.t=t
            def send_once(self,g,prompt):
                if verify is not None: verify()
                runtime._gate(phase)
                return self.t.send_once(g,prompt)
        return {k:{r:Guard(t) for r,t in v0.items()} for k,v0 in ts.items()}
    def _drive(self,driver,phase):
        for _ in range(4):
            self._gate(phase); result=driver.drive(max_steps=64)
            if result['reason']!='bound_exhausted': return result
        return dict(reason='slice_budget_exhausted')
    def _post_scope(self,raw):
        x=json.loads(raw); x['slots']=tuple(c.ChildSlot(**{**s,'turns':tuple(c.TurnSlot(**t) for t in s['turns'])}) for s in x['slots']); return c.CognitionProgram(**x)
    def _seal(self,reason,results,error=None):
        with self._tx() as db:
            row=self._load(db)
            if row[5] is not None: return {**json.loads(row[5]),'stop_sha256':row[6]}
            value=dict(schema=SCHEMA,program_digest=self.scope.digest,reason=reason,results=results,error=error,master_revoked=True,execution_authorized=False,scientific_validity_verified=False,publication_authorized=False,work_completion=False)
            raw=c.canonical(value); dig=c.sha(raw); db.execute("UPDATE mixed SET phase='revoked',stop=?,stop_digest=? WHERE id=1",(raw,dig))
            return {**value,'stop_sha256':dig}
    def cleanup(self):
        # Can be retried independently; root gate has already been closed.
        with self._tx() as db:
            row=self._load(db); require(row[2]=='revoked','MIXED_NOT_REVOKED'); post=self._post_scope(row[3]) if row[3] else None
        for path,cls,s in zip(self._paths(),(v.Authority,e.EffectAuthority,v.Authority),(self.i.cognition,self.i.effects,post)):
            if path.exists():
                require(s is not None,'MIXED_UNBOUND_POST_LEDGER'); cls(self.store,s).revoke()
    def status(self):
        with self._tx() as db:
            row=self._load(db); return dict(phase=row[2],post_scope_digest=row[4],stop=None if row[5] is None else {**json.loads(row[5]),'stop_sha256':row[6]})
    def revoke(self):
        out=self._seal('operator_revoked',{})
        self.cleanup(); return out
    def run(self):
        require(self.control.is_dir() and not self.control.is_symlink(),'MIXED_CONTROL_MISSING')
        with owner(self.control):
            status=self.status(); results={}
            if status['stop'] is not None:
                self.cleanup(); return status['stop']
            if status['phase']!='ready':
                out=self._seal('interrupted_or_uninitialized_no_replay',{}); self.cleanup(); return out
            try:
                self._advance('ready','pre')
                a=v.Authority(self.store,self.i.cognition)
                pre=v.Program(a,self.plan,scope=self.base,transports=self._guarded(self.pre_transports,'pre'))
                results['pre']=self._drive(pre,'pre')
                if results['pre']['reason']!='review_approved_stop':
                    out=self._seal('pre_not_approved_stop',results)
                else:
                    self._advance('pre','effect')
                    a.revoke(); effect=e.EffectAuthority(self.store,self.i.effects)
                    self._local_admission('effect',lambda:effect.admit_child(self.provider,self.g))
                    runtime=self
                    class Bound(e.BoundUnified):
                        def _gate(self): super()._gate(); runtime._gate('effect')
                    bound=Bound(effect,self.provider,self.g)
                    driver=u.UnifiedDriver(bound,transports=self.effect_transports,apis=self.apis)
                    result=self._drive(driver,'effect'); results['effect_reason']=result['reason']
                    effect.revoke()
                    if result['reason']!='quiescent': out=self._seal('effect_not_ready_stop',results)
                    else:
                        evidence=bridge.reconstruct(effect,self.provider,self.g); results['effect_evidence']=evidence
                        base,plan,post=post_material(self.scope,results['pre'],evidence)
                        self._advance('effect','post',post)
                        pa=self._local_admission('post',lambda:v.Authority.admit(self.store,post,approved_digest=post.digest,plan=plan,base=base))
                        def verify():
                            actual=bridge.verify(effect,self.provider,self.g,evidence)
                            require(post_material(self.scope,results['pre'],actual)==(base,plan,post),'MIXED_POST_DERIVATION_CHANGED')
                        p=v.Program(pa,plan,scope=base,transports=self._guarded({'post':self.post_transports},'post',verify))
                        results['post']=self._drive(p,'post')
                        out=self._seal('post_'+results['post']['reason'],results)
            except KeyboardInterrupt: out=self._seal('operator_interrupted_no_replay',results)
            except Exception as ex: out=self._seal('recovery_required_no_replay',results,dict(type=type(ex).__name__,code=str(ex)[:512]))
            self.cleanup(); return out

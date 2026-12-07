"""Durable bounded multi-cycle coordination kernel. Trusted host ports only.
No network, model, shell or repository access in this module. An intent without
receipt is ambiguous and is never retried. Durable receipt validation is local.
"""
from dataclasses import dataclass, asdict
import hashlib
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

class Blocked(RuntimeError):
    pass

def require(ok, code):
    if not ok:
        raise Blocked(code)

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)

def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def sha(raw):
    return hashlib.sha256(raw.encode()).hexdigest()

def hex64(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}',value) is not None

def strict(raw, limit=8192):
    require(type(raw) is str and 0<len(raw.encode())<=limit,'RESPONSE_SIZE')
    text=raw.strip()
    for left,right in (('<escape>','</escape>'),('<CodeBlock language="json" editable={false}>','</CodeBlock>'),('```json\n','\n```')):
        if text.startswith(left):
            require(text.endswith(right),'ENVELOPE_END')
            text=text[len(left):-len(right)].strip();break
    require(text.startswith('{') and text.endswith('}'),'JSON_OBJECT_REQUIRED')
    def unique(pairs):
        out={}
        for k,v in pairs:
            require(k not in out,'DUPLICATE_KEY');out[k]=v
        return out
    def bad(_): raise Blocked('NONFINITE_JSON')
    try:
        v=json.loads(text,object_pairs_hook=unique,parse_constant=bad)
        canonical(v) # reject overflow to inf
    except (ValueError,RecursionError,OverflowError):
        raise Blocked('INVALID_JSON') from None
    require(type(v) is dict,'JSON_OBJECT_REQUIRED');return v

@dataclass(frozen=True)
class Budget:
    sends:int
    dispatches:int
    steps:int
    cycles:int
    repairs:int
    def __post_init__(self):
        require(all(type(v) is int and v>=0 for v in asdict(self).values()),'BUDGET_TYPE')
        require(self.sends<=100 and self.dispatches<=20 and self.steps<=10**7 and 1<=self.cycles<=20 and self.repairs<=20,'BUDGET_LIMIT')

@dataclass(frozen=True)
class Capability:
    name:str
    implementation_sha256:str
    audit_sha256:str
    max_steps:int
    def __post_init__(self):
        require(type(self.name) is str and 0<len(self.name)<=128 and hex64(self.implementation_sha256) and hex64(self.audit_sha256),'CAPABILITY_ID')
        require(type(self.max_steps) is int and 0<self.max_steps<=10**7,'CAPABILITY_STEPS')
    @property
    def id(self):return digest(asdict(self))

class Registry:
    """Host-configured adapter identities. Model proposals cannot register ports."""
    def __init__(self, entries):
        self._entries={}
        for spec,port in entries:
            require(type(spec) is Capability and spec.name not in self._entries,'CAPABILITY_DUPLICATE')
            require(all(callable(getattr(port,k,None)) for k in ('compile','execute','verify')),'CAPABILITY_PORT')
            self._entries[spec.name]=(spec,port)
        require(bool(self._entries),'EMPTY_REGISTRY')
    @property
    def manifest(self):return [asdict(self._entries[k][0]) for k in sorted(self._entries)]
    def resolve(self,name,identity):
        require(type(name) is str and name in self._entries,'CAPABILITY_UNKNOWN')
        spec,port=self._entries[name];require(spec.id==identity,'CAPABILITY_CHANGED');return spec,port

class Journal:
    """SQLite FULL transactional hash chain; one coordinator process at a time.
    Concurrent processes can contend for intent but cannot both reserve a send.
    The OS, host adapters and local operator are trusted, not sandboxed.
    """
    def __init__(self,path,config,*,approval=None):
        self.path=Path(path); self.config=json.loads(canonical(config))
        require(set(config)=={'schema','objective','basis_sha256','registry','budget','created','expires'} and config['schema']=='codexia.dw89.program.v1','PROGRAM_FIELDS')
        require(type(config['objective']) is str and 0<len(config['objective'])<=4000 and hex64(config['basis_sha256']),'PROGRAM_BASIS')
        require(type(config['created']) is int and type(config['expires']) is int and 0<config['expires']-config['created']<=86400,'PROGRAM_TIME')
        self.budget=Budget(**config['budget']); self.id=digest(config)
        if approval is not None:
            require(approval==self.id and not self.path.exists(),'PROGRAM_APPROVAL')
            self.path.parent.mkdir(parents=True,exist_ok=True)
            with self.path.open('xb'):pass
            with self.tx() as db:
                db.execute('CREATE TABLE meta (id TEXT PRIMARY KEY, config TEXT NOT NULL)')
                db.execute('CREATE TABLE events (seq INTEGER PRIMARY KEY, body TEXT NOT NULL, hash TEXT NOT NULL)')
                db.execute('INSERT INTO meta VALUES (?,?)',(self.id,canonical(self.config)))
                self._append(db,[], 'approved', {'program':self.id})
        require(self.path.is_file(),'PROGRAM_MISSING')
        with self.tx() as db:self._read(db)
    @contextmanager
    def tx(self):
        db=sqlite3.connect(self.path,timeout=10,isolation_level=None)
        try:
            db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE');yield db;db.commit()
        except BaseException:
            db.rollback();raise
        finally:db.close()
    def _read(self,db):
        require(db.execute('SELECT id,config FROM meta').fetchall()==[(self.id,canonical(self.config))],'PROGRAM_CHANGED')
        out=[]
        for i,(seq,body,h) in enumerate(db.execute('SELECT seq,body,hash FROM events ORDER BY seq')):
            v=json.loads(body);require(seq==i and v['seq']==i and v['program']==self.id and v['prior']==(out[-1]['hash'] if out else None) and digest(v)==h,'JOURNAL_CHAIN')
            out.append(dict(v,hash=h))
        require(out and out[0]['kind']=='approved' and out[0]['data']=={'program':self.id},'APPROVAL_MISSING');return out
    def _append(self,db,events,kind,data):
        v=dict(seq=len(events),program=self.id,prior=events[-1]['hash'] if events else None,kind=kind,data=data)
        h=digest(v);db.execute('INSERT INTO events VALUES (?,?,?)',(len(events),canonical(v),h));return dict(v,hash=h)
    def events(self):
        with self.tx() as db:return self._read(db)
    def alive(self):require(self.config['created']<=time.time()<self.config['expires'],'PROGRAM_EXPIRED')
    def _usage(self,events):
        used=dict(sends=0,dispatches=0,steps=0,cycles=0,repairs=0)
        for e in events:
            if e['kind']=='intent':
                for k,v in e['data']['cost'].items():used[k]+=v
        return used
    def usage(self):return self._usage(self.events())
    def effect(self,key,request,cost,call,validate):
        """Record intent BEFORE external call, raw receipt BEFORE validation.
        Reopen can validate an existing receipt but cannot replay an intent.
        Validation must be deterministic and effect-free. Costs are not refunded.
        """
        require(type(key) is str and 0<len(key)<=128,'STAGE_KEY')
        require(set(cost)<=set(asdict(self.budget)) and all(type(v) is int and v>=0 for v in cost.values()),'COST_TYPE')
        req=digest(request);receipt=None; fresh=False
        with self.tx() as db:
            events=self._read(db);require(events[-1]['kind']!='stop','PROGRAM_STOPPED');self.alive()
            intents=[e for e in events if e['kind']=='intent' and e['data']['key']==key]
            if intents:
                require(len(intents)==1 and intents[0]['data']==dict(key=key,request_sha256=req,cost=cost),'STAGE_CHANGED')
                rows=[e for e in events if e['kind']=='receipt' and e['data']['key']==key]
                require(len(rows)==1,'AMBIGUOUS_INTENT_NO_REPLAY');receipt=rows[0]['data']['raw']
            else:
                used=self._usage(events)
                require(all(used[k]+v<=asdict(self.budget)[k] for k,v in cost.items()),'BUDGET_EXHAUSTED')
                # A prior unresolved external intent is never bypassed.
                pending={e['data']['key'] for e in events if e['kind']=='intent'}-{e['data']['key'] for e in events if e['kind']=='receipt'}
                require(not pending,'AMBIGUOUS_INTENT_NO_REPLAY')
                self._append(db,events,'intent',dict(key=key,request_sha256=req,cost=cost));fresh=True
        if fresh:
            self.alive();receipt=call(json.loads(canonical(request)))
            # Serialization fails closed if port returns unbounded or invalid data.
            require(len(canonical(receipt).encode())<=2_000_000,'RECEIPT_SIZE')
            with self.tx() as db:
                events=self._read(db);require(events[-1]['kind']!='stop','PROGRAM_STOPPED')
                self._append(db,events,'receipt',dict(key=key,raw=receipt,raw_sha256=digest(receipt)))
        self.alive();return validate(receipt)
    def checkpoint(self,key,value):
        self.alive()
        data=dict(key=key,value=value,value_sha256=digest(value))
        with self.tx() as db:
            events=self._read(db);require(events[-1]['kind']!='stop','PROGRAM_STOPPED')
            prior=[e for e in events if e['kind']=='checkpoint' and e['data']['key']==key]
            if prior:require(len(prior)==1 and prior[0]['data']==data,'CHECKPOINT_CHANGED')
            else:self._append(db,events,'checkpoint',data)
        return value
    def stop(self,reason):
        require(type(reason) is str and re.fullmatch('[A-Z_]{1,80}',reason) is not None,'STOP_CODE')
        with self.tx() as db:
            events=self._read(db)
            if events[-1]['kind']=='stop':return events[-1]
            return self._append(db,events,'stop',dict(reason=reason,used=self._usage(events),revoked=True,execution_authorized=False))

class Program:
    """Multi-cycle coordinator over registered trusted ports and model port.
    Model port must enforce native grants/receipts before returning raw text.
    This kernel does not itself authenticate a live transport or confer authority.
    """
    def __init__(self,journal,registry,model):
        require(journal.config['registry']==registry.manifest,'REGISTRY_CHANGED');self.j=journal;self.registry=registry;self.model=model
    def ask(self,key,request,validate):
        def check(raw):
            require(type(raw) is str,'MODEL_RECEIPT_TYPE');v=strict(raw)
            require(v.get('request_sha256')==digest(request),'MODEL_REQUEST_BINDING');return validate(v)
        try:return self.j.effect(key,request,{'sends':1},self.model,check)
        except Blocked as e:
            # Only presentation/JSON/field failures may receive ONE correction.
            # Never repair a lost send, invalid authority, expired or rejected decision.
            if str(e) not in {'INVALID_JSON','JSON_OBJECT_REQUIRED','ENVELOPE_END','DUPLICATE_KEY','NONFINITE_JSON','RESPONSE_SIZE','MODEL_FIELDS','MODEL_REQUEST_BINDING','MODEL_PROSE'}:raise
            entries=[v['data'] for v in self.j.events() if v['kind']=='receipt' and v['data']['key']==key]
            require(len(entries)==1,'REPAIR_NO_RECEIPT')
            correction=dict(stage='repair',original_request=request,original_request_sha256=digest(request),raw_sha256=entries[0]['raw_sha256'],raw=entries[0]['raw'],error=str(e),authority='none; correct response only')
            # Repaired response must bind ORIGINAL request and undergo same validator.
            return self.j.effect(key+'/repair',correction,{'sends':1,'repairs':1},self.model,check)
    def run(self,basis):
        require(digest(basis)==self.j.config['basis_sha256'],'BASIS_CHANGED');history=basis
        for i in range(self.j.budget.cycles):
            prefix=f'cycle/{i}'
            def plan_check(v):
                require(set(v)=={'request_sha256','decision','capability','capability_id','proposal'},'MODEL_FIELDS')
                require(v['decision'] in ('plan','stop'),'PLAN_DECISION');return v
            req=dict(stage='plan',cycle=i,objective=self.j.config['objective'],history=history,registry=self.registry.manifest,authority='none; proposals only')
            proposal=self.ask(prefix+'/plan',req,plan_check)
            if proposal['decision']=='stop':return self.j.stop('PLANNER_STOP')
            spec,port=self.registry.resolve(proposal['capability'],proposal['capability_id']);plan=port.compile(proposal['proposal'],history)
            require(type(plan) is dict and type(plan.get('model_steps')) is int and 0<plan['model_steps']<=spec.max_steps,'COMPILED_BUDGET')
            def review_check(v):
                require(set(v)=={'request_sha256','decision','rationale'},'MODEL_FIELDS');require(v['decision'] in ('approve','reject'),'REVIEW_DECISION');require(type(v['rationale']) is str and 0<len(v['rationale'])<=1600,'MODEL_PROSE');return v
            review_req=dict(stage='critique',cycle=i,plan=plan,proposal=proposal,authority='none; review only')
            review=self.ask(prefix+'/critique',review_req,review_check)
            if review['decision']=='reject':return self.j.stop('PLAN_REJECTED')
            dispatch=dict(program=self.j.id,cycle=i,capability_id=spec.id,plan=plan,review_sha256=digest(review))
            if not any(e['kind']=='intent' and e['data']['key']==prefix+'/execute' for e in self.j.events()):
                require(self.j.usage()['sends']+2<=self.j.budget.sends,'REVIEW_BUDGET_REQUIRED')
            evidence=self.j.effect(prefix+'/execute',dispatch,{'dispatches':1,'steps':plan['model_steps'],'cycles':1},port.execute,lambda raw:port.verify(dispatch,raw))
            require(type(evidence) is dict and evidence.get('assessment') in ('hypothesis_pass','hypothesis_fail'),'EVIDENCE_CONTRACT')
            def result_check(v):
                require(set(v)=={'request_sha256','decision','assessment','next_hypothesis','limitations'},'MODEL_FIELDS');require(v['decision'] in ('continue','stop') and v['assessment']==evidence['assessment'],'ASSESSMENT_BINDING');require(all(type(v[k]) is str and 0<len(v[k])<=1600 for k in ('next_hypothesis','limitations')),'MODEL_PROSE');return v
            result_req=dict(stage='interpret',cycle=i,plan=plan,evidence=evidence,authority='none; interpretation only')
            result=self.ask(prefix+'/interpret',result_req,result_check)
            final=self.ask(prefix+'/review',dict(stage='review',cycle=i,evidence=evidence,result=result,authority='none; review only'),review_check)
            if final['decision']=='reject':return self.j.stop('RESULT_REJECTED')
            history=dict(prior_sha256=digest(history),plan=plan,evidence=evidence,interpretation=result,review=final)
            self.j.checkpoint(prefix,history)
            if result['decision']=='stop':return self.j.stop('RESEARCH_STOP')
        return self.j.stop('CYCLE_LIMIT')

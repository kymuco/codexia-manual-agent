"""Reusable bounded research admission; trusted host, not a sandbox."""
from dataclasses import dataclass, asdict
from pathlib import Path
import time
from uuid import UUID, uuid4
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87e_regime_workflow_v1 as w
from tools import dw85_standalone_driver_v1 as rt

require = c.require

@dataclass(frozen=True)
class Capability:
    name: str
    protocol_sha256: str
    implementation_sha256: str
    audit_sha256: str
    reviewed_stop_sha256: str
    max_steps: int
    max_dispatches: int = 1
    max_reviews: int = 2
    def __post_init__(self):
        require(type(self.name) is str and 0 < len(self.name) <= 128, 'CAPABILITY_NAME')
        require(all(w.hexstr(x,64) for x in (self.protocol_sha256,self.implementation_sha256,self.audit_sha256,self.reviewed_stop_sha256)), 'CAPABILITY_DIGESTS')
        require(type(self.max_steps) is int and 0 < self.max_steps <= 10**7 and self.max_dispatches == 1 and type(self.max_dispatches) is int and self.max_reviews == 2 and type(self.max_reviews) is int,'CAPABILITY_BOUNDS')
    @property
    def digest(self): return c.digest(dict(schema='codexia.research-capability.v1', **asdict(self)))

@dataclass(frozen=True)
class Admission:
    id: str
    capability: Capability
    root: str
    created: int
    expires: int
    max_polls: int = 240
    def __post_init__(self):
        require(str(UUID(self.id)) == self.id and type(self.capability) is Capability and Path(self.root).is_absolute() and str(Path(self.root).resolve()) == self.root,'ADMISSION_IDENTITY')
        require(type(self.created) is int and type(self.expires) is int and 0 < self.expires-self.created <= 7200 and type(self.max_polls) is int and 1 <= self.max_polls <= 240,'ADMISSION_BUDGET')
    @property
    def digest(self): return c.digest(dict(schema='codexia.research-admission.v1', **asdict(self)))
    def alive(self): require(self.created <= time.time() < self.expires,'ADMISSION_EXPIRED')
    @classmethod
    def create(cls,capability,root):
        now=int(time.time()); return cls(str(uuid4()),capability,str(Path(root).resolve()),now,now+7200)
    @classmethod
    def decode(cls,v): return cls(**dict(v,capability=Capability(**v['capability'])))

class Journal:
    """Exclusive durable files, one attempt only. Call under existing owner lock.
    A crash can leave an incomplete file; such a session cannot be restarted.
    """
    ORDER=('approval','dispatch_intent','dispatch_receipt','verified_evidence','review_intent','review_receipt')
    def __init__(self,admission,approval):
        require(approval==admission.digest,'EXACT_ADMISSION_APPROVAL'); admission.alive()
        self.admission=admission; self.root=Path(admission.root)/'research-journal'
        self.root.mkdir(exist_ok=False); self.events=[]
        self.append('approval',dict(admission_sha256=approval))
    def append(self,kind,body):
        require(not self.events or self.events[-1]['kind']!='stop','REVOKED')
        if kind!='stop':
            self.admission.alive(); require(len(self.events)<len(self.ORDER) and kind==self.ORDER[len(self.events)],'EVENT_ORDER')
        v=dict(seq=len(self.events),kind=kind,body=body,prior=self.events[-1]['digest'] if self.events else None,admission_sha256=self.admission.digest)
        v['digest']=c.digest(v); rt.write_new(self.root/f"{v['seq']:02d}.json",v); self.events.append(v); return v
    def stop(self,reason,error=None):
        return self.append('stop',dict(reason=reason,error=error,revoked=True,replay_allowed=False,execution_authorized=False,publication_authorized=False,work_completion=False,scientific_validity_verified=False))

def read_journal(root,admission):
    events=[]
    for path in sorted((Path(root)/'research-journal').glob('*.json')):
        v=rt.read_json(path); i=len(events)
        require(path.name==f'{i:02d}.json' and v['seq']==i and v['prior']==(events[-1]['digest'] if events else None) and v['admission_sha256']==admission.digest and v['digest']==c.digest({k:x for k,x in v.items() if k!='digest'}),'JOURNAL_CHAIN')
        require(not events or events[-1]['kind']!='stop','EVENT_AFTER_STOP')
        require(v['kind']=='stop' or i<len(Journal.ORDER) and v['kind']==Journal.ORDER[i],'EVENT_ORDER'); events.append(v)
    require(events and events[0]['kind']=='approval' and events[0]['body']=={'admission_sha256':admission.digest},'MISSING_APPROVAL')
    return events

"""Integration with real coordinator/native ledgers and simulated external effects."""
import copy
import io
import json
from pathlib import Path
import time
from uuid import uuid4
import zipfile

import pytest
from tools import dw89_program_v1 as k
from tools import dw89_live_ports_v1 as ports
from tools import dw89_live_v1 as live
from tools import dw89_deployment_v1 as d
from tools import dw89_remote_entry_v1 as entry
from tools import dw89_short_runner_v1 as runner
from tools import dw89_short_protocol_v1 as s
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87e_regime_workflow_v1 as w
from tools import dw87b_program_cognition_host_v1 as n
from test_dw89_foundation import proposal
from test_dw88_mixed_runner import Fixed,MockSplit,fake_generator
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn


def profile():return dict(head='a'*40,workflow_id=123,workflow_sha256='b'*64,tree='c'*40,pins={},pr=76,audit_run=12,ci_run=13,audit_archive={},audit_sha256='d'*64)


def pack(files):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for name,raw in files.items():z.writestr(name,raw)
    return out.getvalue()


def payload():
    files={p:d.split_literals(src).encode() for p,src in d.sources().items()};pins={**d.PRIOR,**{p:d.sha(v) for p,v in files.items()}};files[d.WORKFLOW]=d.workflow(pins);return files,pins


def test_remote_projection():
    files,pins=payload();assert d.verify_payload(files)==pins
    raw=files[d.PREFIX+'dw89_program_v1.py'];assert b'sqlite3' not in raw
    assert len(files)==5
    with pytest.raises(k.Blocked,match='PAYLOAD_AST'):
        d.verify_payload({**files,d.PREFIX+'dw89_short_protocol_v1.py':files[d.PREFIX+'dw89_short_protocol_v1.py']+b'\nGATES={}\n'})


def test_workflow_pins_and_scope():
    files,pins=payload();raw=files[d.WORKFLOW].decode()
    assert all(raw.count(h+'  infra/'+p)==1 for p,h in pins.items())
    assert 'pull_request_target' not in raw and 'contents: read' in raw and 'workflow_dispatch:' in raw
    assert 'github.run_attempt' in raw and 'github.triggering_actor' in raw
    code=raw.split("<<'PYTHON'\n")[1].split('\n          PYTHON')[0];compile('\n'.join(x[10:] for x in code.splitlines()),'workflow','exec')


def test_fixture_oracle():assert entry.scoring_fixture()==dict(target_groups=4,full_mae_256=.875,full_mae_384=.75,gates=32,model_steps=0,assessment='hypothesis_fail')


def test_plan_wire():
    import base64
    p=s.compile_proposal(proposal(),predecessor='a'*64,cycle=0)
    assert entry.decode_plan(base64.b64encode(c.canonical(p)).decode())==p
    with pytest.raises(k.Blocked,match='PLAN_NONCANONICAL'):entry.decode_plan(base64.b64encode(json.dumps(p).encode()).decode())


def test_audit_acceptance():
    files,pins=payload();wf=d.sha(files[d.WORKFLOW]);v=dict(schema='codexia.dw89.implementation-audit.v1',frozen_source=c.FROZEN,source_tree_sha256=entry.SOURCE_TREE,pins=pins,workflow_sha256=wf,generator=dict(seed=880001,streams=3,samples=4096,model_steps=0),mask=dict(schedules=2,samples=8192,seed=469,model_steps=0),scorer=entry.scoring_fixture(),facade=dict(seed=880001,model_steps=640,samples_per_trajectory=160,alphas=[.001,.1]),python='3.11.9',numpy='1.26.4',campaign_model_steps=0,execution_authorized=False,scientific_validity_verified=False)
    v['audit_sha256']=c.digest(v);assert d.audit_value(pack({'audit.json':entry.encode(v)}),pins,wf)==v
    v['campaign_model_steps']=1;v['audit_sha256']=c.digest({a:b for a,b in v.items() if a!='audit_sha256'})
    with pytest.raises(k.Blocked,match='AUDIT_RECOMPUTATION'):d.audit_value(pack({'audit.json':entry.encode(v)}),pins,wf)


class History:
    def __init__(self):
        self.state={};self.initial={}
        for role,marker in ports.MARKERS.items():
            chat=str(uuid4());a=dict(conversation_id=chat,parent_message_id=str(uuid4()),response_sha256=n.sha(marker));self.state[chat]=(a,marker);self.initial[role]=a
    def get(self):return self


class NativeTransport:
    def __init__(self,h,mode):self.h,self.mode=h,mode;self.calls=[]
    def send_once(self,g,prompt):
        v=json.loads(json.loads(prompt)['context']);req=v['request'];self.calls.append(req['stage']);orig=req['original_request'] if req['stage']=='repair' else req;stage=orig['stage'];x=dict(request_sha256=v['request_sha256'])
        if self.mode=='lost':raise TimeoutError('mock lost')
        if stage=='plan':
            cap=orig['registry'][0];x.update(decision='plan',capability=cap['name'],capability_id=k.digest(cap),proposal=proposal())
            if self.mode=='invalid' and req['stage']!='repair' and len(self.calls)==1:x['proposal']['schedules'][0][1]['samples']=64
        elif stage in ('critique','review'):x.update(decision='reject' if self.mode=='reject' and stage=='critique' else 'approve',rationale='fixture review')
        else:x.update(decision='continue',assessment=orig['evidence']['assessment'],next_hypothesis='bounded replication',limitations='fixture only')
        raw='<CodeBlock language="json" editable={false}>'+json.dumps(x)+'</CodeBlock>';mid=str(uuid4());self.h.state[g.conversation_id]=(dict(conversation_id=g.conversation_id,parent_message_id=mid,response_sha256=n.sha(raw)),raw)
        return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),mid,n.sha(prompt),n.sha(raw),raw,'stop')


class RemoteFixture(ports.RemotePort):
    def dispatch(self,cid,plan):
        api=self.api;api.posts+=1
        if api.mode=='lost':raise TimeoutError('mock dispatch lost')
        rid=100+api.posts;api.cid,api.rid=cid,rid
        req=dict(campaign_id=cid,head=self.profile['head'],run_id=rid,attempt=1,audit_sha256=self.profile['audit_sha256'],workflow_sha256=self.profile['workflow_sha256'])
        trace,online,_=runner.collect(plan,Fixed(),dict,lambda kw:fake_generator(**kw),MockSplit)
        files=entry.manifest(plan,trace,online,req)
        if api.mode=='tamper':files['result.json']=b'{}\n'
        api.raw=pack(files);return rid


class API:
    def __init__(self,mode='ok'):self.mode=mode;self.posts=0;self.cid=None;self.p=profile()
    def run(self,rid):return dict(id=rid,workflow_id=self.p['workflow_id'],run_attempt=1,head_sha=self.p['head'],head_branch='main',event='workflow_dispatch',path=d.WORKFLOW,display_title='DW89 Short '+self.cid,repository=dict(id=w.REPO_ID),head_repository=dict(id=w.REPO_ID),actor=dict(login=w.ACTOR),triggering_actor=dict(login=w.ACTOR),status='completed',conclusion='success')
    def get(self,path):
        if '/runs?' in path:return dict(total_count=1,workflow_runs=[self.run(self.rid)]) if self.posts and self.cid else dict(total_count=0,workflow_runs=[])
        if '/jobs?' in path:return dict(total_count=1,jobs=[dict(name='short',status='completed',conclusion='success',steps=[dict(name=name,status='completed',conclusion='skipped' if self.mode=='skip' and name==d.STEPS[-2] else 'success') for name in d.STEPS])])
        raise AssertionError(path)
    def artifacts(self,rid):return dict(total_count=1,artifacts=[dict(name='dw89-short-evidence',id=rid+200,expired=False,digest='sha256:'+d.sha(self.raw),size_in_bytes=len(self.raw),workflow_run=dict(id=rid,repository_id=w.REPO_ID,head_repository_id=w.REPO_ID,head_sha=self.p['head'],head_branch='main'))])
    def archive(self,aid):return self.raw


@pytest.mark.parametrize('mode,remote_mode,reason,sends,posts',[('ok','ok','CYCLE_LIMIT',8,2),('invalid','ok','CYCLE_LIMIT',9,2),('reject','ok','PLAN_REJECTED',2,0),('lost','ok','BLOCKED',1,0),('ok','lost','BLOCKED',2,1),('ok','tamper','BLOCKED',2,1),('ok','skip','BLOCKED',2,1)])
def test_live_two_cycle(tmp_path,monkeypatch,mode,remote_mode,reason,sends,posts):
    basis={'accepted_fixture':True};monkeypatch.setattr(live,'BASIS',k.digest(basis));p=profile();h=History();transport=NativeTransport(h,mode);api=API(remote_mode)
    monkeypatch.setattr(ports.live,'latest',lambda client,chat:client.state[chat]);monkeypatch.setattr(d,'deployed',lambda *args:p)
    root=tmp_path/'session';session=live.prepare(root,basis,p,h.initial,{})
    stop=live.run(root,session,{},api,h,session['session_sha256'],transport_factory=lambda *_:transport,remote_factory=lambda *args:RemoteFixture(*args,sleep=lambda _:None))
    assert stop['reason']==reason,stop['error'];assert len(transport.calls)==sends and api.posts==posts,(stop['error'],transport.calls)
    assert stop['used']['sends']==sends and stop['revoked'] and not stop['execution_authorized'];assert all(x['status']['revoked'] for x in stop['native'])
    if reason=='CYCLE_LIMIT':assert len(stop['reviewed_cycles'])==2 and stop['used']['steps']==98304 and stop['used']['cycles']==2
    assert live.status(root)['stop']==stop
    with pytest.raises(k.Blocked,match='EXACT_SESSION_APPROVAL'):live.run(root,session,{},api,h,session['session_sha256'])
    assert len(transport.calls)==sends and api.posts==posts


def test_native_requires_intent(tmp_path):
    p=profile();now=int(time.time());cfg=dict(schema='codexia.dw89.program.v1',objective=ports.OBJECTIVE,basis_sha256='a'*64,registry=[vars(ports.spec(p))],budget=vars(live.BUDGET),created=now,expires=now+10800)
    j=k.Journal(tmp_path/'journal',cfg,approval=k.digest(cfg));h=History();native=ports.NativePort(j,tmp_path,h.initial,{},h)
    with pytest.raises(k.Blocked,match='NO_PENDING_INTENT'):native({'stage':'plan'})


def test_mask_fixture():
    import numpy as np
    from types import SimpleNamespace
    def gen(kw):
        x=fake_generator(**kw)
        return SimpleNamespace(**{name:np.array(getattr(x,name),dtype=float) for name in ('latent_signal','observed_signal','clean_targets','training_targets')},history_size=x.history_size,reference_scale=x.reference_scale)
    assert entry.mask_fixture(dict,gen,np)==dict(schedules=2,samples=8192,seed=469,model_steps=0)


class DeploymentAPI:
    def __init__(self,old_pins,mode='ok'):
        self.mode=mode;self.merge='e'*40;self.prhead='f'*40;self.treehash='a'*40;self.files,self.pins=payload();self.old_pins=old_pins
        self.old={p:('100644','blob',d.blob(v)) for p,v in old_pins.items()}
        self.plan=dict(schema='codexia.dw89.deployment.v1',base=d.BASE,branch=d.BRANCH,tree=self.treehash,files={p:dict(sha256=d.sha(v),blob=d.blob(v),size=len(v)) for p,v in self.files.items()},ruff='fixture',merge=False,dispatch=False)
        self.pub=dict(plan=self.plan,plan_sha256=k.digest(self.plan),head=self.prhead,pr=76)
        a=dict(schema='codexia.dw89.implementation-audit.v1',frozen_source=c.FROZEN,source_tree_sha256=entry.SOURCE_TREE,pins=self.pins,workflow_sha256=d.sha(self.files[d.WORKFLOW]),generator=dict(seed=880001,streams=3,samples=4096,model_steps=0),mask=dict(schedules=2,samples=8192,seed=469,model_steps=0),scorer=entry.scoring_fixture(),facade=dict(seed=880001,model_steps=640,samples_per_trajectory=160,alphas=[.001,.1]),python='3.11.9',numpy='1.26.4',campaign_model_steps=0,execution_authorized=False,scientific_validity_verified=False)
        a['audit_sha256']=c.digest(a);self.raw=pack({'audit.json':entry.encode(a)})
    def actor(self):return w.ACTOR
    def head(self):return d.BASE if self.mode=='open' else self.merge
    def tree(self,ref):
        if ref==d.BASE:return self.old
        v={**self.old,**{p:('100644','blob',d.blob(x)) for p,x in self.files.items()}}
        if self.mode=='extra':v['unexpected']=('100644','blob','1'*40)
        return v
    def file(self,path,ref):return (self.files|self.old_pins)[path]
    def get(self,path):
        if path=='':return dict(id=w.REPO_ID,full_name=w.REPO,default_branch='main')
        if path=='/pulls/76':return dict(state='open' if self.mode=='open' else 'closed',merged=self.mode!='open',merge_commit_sha=self.merge,head=dict(sha=self.prhead,ref=d.BRANCH,repo=dict(id=w.REPO_ID)),base=dict(sha=d.BASE,ref='main',repo=dict(id=w.REPO_ID)),commits=1,changed_files=5)
        if path.startswith('/git/commits/'):
            return dict(tree=dict(sha=self.treehash),parents=[dict(sha=d.BASE)] if path.endswith(self.prhead) else [dict(sha=d.BASE),dict(sha=self.prhead)])
        if path=='/actions/workflows/dw89-short.yml':return dict(path=d.WORKFLOW,state='disabled' if self.mode=='disabled' else 'active',id=123)
        if path.startswith('/actions/runs?'):return dict(total_count=2,workflow_runs=[self.run(1),self.run(2)])
        if path.endswith('/jobs?per_page=100'):
            rid=int(path.split('/')[3]);names={'short':d.STEPS} if rid==2 else {'Python '+x:('Run Ruff','Run tests') for x in ('3.10','3.11','3.12')}
            jobs=[dict(name=name,status='completed',conclusion='success',steps=[dict(name=s,status='completed',conclusion='skipped' if self.mode=='skip' and s=='Verify and run bounded entry' else 'success') for s in steps]) for name,steps in names.items()];return dict(total_count=len(jobs),jobs=jobs)
        raise AssertionError(path)
    def run(self,rid):return dict(id=rid,workflow_id=123 if rid==2 else 125,name='DW89 short episode capability' if rid==2 else 'CI',path=d.WORKFLOW if rid==2 else '.github/workflows/ci.yml',head_sha=self.prhead,event='pull_request',run_attempt=1,status='completed',conclusion='success',repository=dict(id=w.REPO_ID),head_repository=dict(id=w.REPO_ID),actor=dict(login=w.ACTOR),triggering_actor=dict(login=w.ACTOR))
    def artifacts(self,rid):return dict(total_count=1,artifacts=[dict(name='dw89-short-audit',id=44,expired=False,digest='sha256:'+d.sha(self.raw),size_in_bytes=len(self.raw),workflow_run=dict(id=rid,repository_id=w.REPO_ID,head_repository_id=w.REPO_ID,head_branch=d.BRANCH,head_sha=self.prhead))])
    def archive(self,aid):return self.raw


@pytest.mark.parametrize('mode,error',[('ok',None),('open',None),('extra','DEPLOYMENT_TREE'),('disabled','WORKFLOW_INACTIVE'),('skip','STEP_FAILED')])
def test_exact_deployment(monkeypatch,mode,error):
    old={p:p.encode() for p in d.previous.PINS};monkeypatch.setattr(d.previous,'PINS',{p:d.sha(v) for p,v in old.items()});monkeypatch.setattr(d,'PRIOR',{p:h for p,h in d.previous.PINS.items() if p.endswith('.py')});api=DeploymentAPI(old,mode)
    if error:
        with pytest.raises(k.Blocked,match=error):d.deployed(api,api.pub)
    elif mode=='open':assert d.review_pr(api,api.pub)['execution_authorized'] is False
    else:assert d.deployed(api,api.pub)['workflow_id']==123

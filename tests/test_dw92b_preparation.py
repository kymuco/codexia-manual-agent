"""Offline integration: real Gen2, native receipts, synthetic transport/GET.
No actual GitHub writes/reads, model sends, experiment or candidate execution.
"""
import base64
import copy
import json
import time
from uuid import uuid4
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore,WorkState
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.role_core import project_role_runs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
from tools import dw92b_preparation_ports_v1 as a,dw92b_preparation_pack_v1 as p,dw92b_preparation_host_v1 as n,dw89_program_v1 as j,dw84_host_composition_v1 as h

class Read:
    def __init__(self):
        self.raw={'src/math.py':b'def square(x):\n    return x\n','tests/test_math.py':b'def test_square():\n    assert True\n','README.md':b'# Sample\n'}
        self.profile=a.GitProfile('example/project',123,'a'*40,'b'*40,tuple((k,a.oid(v)) for k,v in self.raw.items()),('src/math.py','tests/test_math.py'),'.github/workflows/ci.yml','c'*40)
        self.calls=[];self.mode=None
    def __call__(self,path):
        self.calls.append(path);assert path.startswith('repos/example/project')
        if self.mode=='timeout-once':self.mode=None;raise TimeoutError()
        if path=='repos/example/project':return dict(id=999 if self.mode=='repo' else 123,full_name='example/project')
        if '/commits/' in path:return dict(sha=self.profile.commit,tree=dict(sha='d'*40 if self.mode=='commit' else self.profile.tree))
        if '/trees/' in path:
            rows=[dict(path=k,sha=v,mode='100644',type='blob') for k,v in self.profile.files]+[dict(path=self.profile.workflow_path,sha='d'*40 if self.mode=='workflow' else self.profile.workflow_blob,mode='100644',type='blob')]
            if self.mode=='mode':rows[0]['mode']='120000'
            if self.mode=='duplicate':rows.append(rows[0])
            return dict(sha=self.profile.tree,truncated=self.mode=='truncated',tree=rows)
        oid=path.split('/')[-1];raw=next(v for v in self.raw.values() if a.oid(v)==oid)
        if self.mode=='blob':raw=b'wrong'
        return dict(sha=oid,size=len(raw),encoding='base64',content=base64.b64encode(raw).decode())


def patch():return dict(task='Correct square',criteria=['square returns x*x'],edits=[dict(path='src/math.py',before='return x\n',after='return x*x\n')])
def protocol():
    def rows(items):return [dict(mode=m,samples=k) for m,k in items]
    return dict(hypothesis='Test preservation of target episode advantage.',schedules=[rows([('clean',768),('target-0.8',256),('input-0.8',1024),('target-0.8',384),('clean',1664)]),rows([('clean',768),('target-0.8',384),('input-0.8',1024),('target-0.8',256),('clean',1664)])])


def test_snapshot_and_patch():
    r=Read();basis=a.snapshot(r.profile,r);assert a.GitProfile.restore(r.profile.manifest)==r.profile
    result=a.compile_patch(r.profile,basis,patch());raw=b'def square(x):\n    return x*x\n'
    assert result['files']['src/math.py']['after_blob']==a.oid(raw) and result['files']['src/math.py']['sha256']==a.sha(raw)
    assert not result['publication_authorized'] and not result['ci_verified'] and not result['delivered'];assert a.verify_patch(r.profile,basis,patch(),result)==result
    assert len(r.calls)==6 and r.raw['src/math.py']!=raw

@pytest.mark.parametrize('mode,reason',[('repo','REPOSITORY_CHANGED'),('commit','COMMIT_TREE_CHANGED'),('workflow','TREE_PIN_CHANGED'),('mode','TREE_PIN_CHANGED'),('duplicate','TREE_ROW'),('truncated','TREE_SCOPE'),('blob','BLOB_BYTES')])
def test_snapshot_reject(mode,reason):
    r=Read();r.mode=mode
    with pytest.raises(j.Blocked,match=reason):a.snapshot(r.profile,r)


def test_read_retry_guard():
    r=Read();r.mode='timeout-once';guards=[];a.snapshot(r.profile,r,guard=lambda:guards.append(1));assert len(r.calls)==len(guards)==7
    r=Read();calls=[]
    def guard():
        calls.append(1)
        if len(calls)==2:raise j.Blocked('REVOKED')
    with pytest.raises(j.Blocked,match='REVOKED'):a.snapshot(r.profile,r,guard=guard)
    assert len(r.calls)==1

@pytest.mark.parametrize('path,before,after,reason',[('README.md','# Sample','changed','EDIT_OUTSIDE_SCOPE'),('.github/workflows/ci.yml','a','b','EDIT_OUTSIDE_SCOPE'),('src/math.py','missing','new','EDIT_NOT_UNIQUE'),('src/math.py','return x\n','return (\n','PATCH_SYNTAX')])
def test_patch_reject(path,before,after,reason):
    r=Read();basis=a.snapshot(r.profile,r);q=patch();q['edits']=[dict(path=path,before=before,after=after)]
    with pytest.raises(j.Blocked,match=reason):a.compile_patch(r.profile,basis,q)


def test_tamper():
    r=Read();basis=a.snapshot(r.profile,r);candidate=a.compile_patch(r.profile,basis,patch());candidate['delivered']=True
    with pytest.raises(j.Blocked,match='PATCH_CANDIDATE_CHANGED'):a.verify_patch(r.profile,basis,patch(),candidate)
    basis['files'][0]['text']='forged';basis['snapshot_sha256']=j.digest({k:v for k,v in basis.items() if k!='snapshot_sha256'})
    with pytest.raises(j.Blocked,match='BLOB_BYTES'):a.verify_snapshot(r.profile,basis)


def test_protocol_compile_and_tamper():
    q=protocol();result=a.compile_protocol('a'*64,0,q);assert a.verify_protocol('a'*64,0,q,result)==result and result['model_steps']==49152 and not result['execution_authorized']
    result['seeds'][0]=999
    with pytest.raises(j.Blocked,match='PROTOCOL_CHANGED'):a.verify_protocol('a'*64,0,q,result)


def test_scoring_reuses_actual_selector():
    plan=a.compile_protocol('a'*64,0,protocol());rows=[];online=[]
    for i in range(2):
        for seed in plan['seeds']:
            samples=[[0.,0.,1.,0.5,0.] for _ in range(4096)];rows.append(dict(schedule=i,seed=seed,samples=samples))
            selected=a.science.c.policy_selection(samples,{'candidate':'joint','thresholds':plan['selector']['thresholds']})
            online.append(dict(schedule=i,seed=seed,decisions=[[t,selected[t]] for t in a.science.c.TIMES],output_sha256=j.digest([v[3 if selected[t] else 2] for t,v in enumerate(samples)]),model_steps=8192))
    trace=dict(schema='codexia.dw89.short-trace.v1',protocol_sha256=plan['protocol_sha256'],rows=rows)
    result=a.score_trace(plan,trace,online);assert result['replay']['model_steps']==49152 and result['replay']['selector_decisions']==360 and result['score']['assessment']=='hypothesis_fail' and not result['external_provenance_verified'] and not result['scientific_validity_verified']
    assert a.verify_score(plan,trace,online,result)==result
    online[0]['decisions'][0][1]=not online[0]['decisions'][0][1]
    with pytest.raises(j.Blocked,match='ONLINE_DECISION_MISMATCH'):a.score_trace(plan,trace,online)


class Transport:
    def __init__(self,mode='normal'):
        self.anchors={k:dict(conversation_id=k,parent_message_id='ready-'+k,response_sha256=a.sha(b'ready')) for k in ('worker','controller')};self.calls=[];self.mode=mode
    def latest(self,cid):return dict(self.anchors[cid])
    def send_once(self,g,prompt):
        assert g.parent_message_id==self.anchors[g.conversation_id]['parent_message_id'];ctx=json.loads(json.loads(prompt)['context']);self.calls.append((g,ctx))
        if self.mode=='unknown':raise TimeoutError('unknown')
        stage=ctx['stage'];v=dict(response_binding=ctx['response_binding']);round_=ctx['round']
        if stage=='plan':
            q=patch() if ctx['profile']['kind']=='development' else protocol()
            if self.mode=='invalid' and round_==0:q={'bad':True}
            if self.mode in ('reject','reject-all','continue') and round_==1 and ctx['profile']['kind']=='development':q['edits'][0]['after']='return x ** 2\n'
            v.update(decision='propose',proposal=q)
        elif stage=='critique':v['decision']='reject' if self.mode in ('reject','reject-all','duplicate') and (round_==0 or self.mode=='reject-all') else 'approve'
        elif stage=='interpret':v['decision']='valid'
        else:v['decision']='continue' if self.mode=='continue' and round_==0 else 'complete'
        if self.mode=='wrong':v['response_binding']='0'*64
        text='invalid json' if self.mode=='repair' and stage=='plan' and ctx['repair'] is None else j.canonical(v)
        mid=str(uuid4());digest=a.sha(text.encode());self.anchors[g.conversation_id]=dict(conversation_id=g.conversation_id,parent_message_id=mid,response_sha256=digest)
        return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),mid,g.prompt_sha256,digest,text,'stop')


def make(tmp,kind='development',mode='normal',**kw):
    r=Read();basis=a.snapshot(r.profile,r) if kind=='development' else dict(predecessor_sha256='a'*64,cycle=0)
    profile=p.Profile.create(kind,'Prepare bounded candidate.',basis);s=SqliteWorkStore(tmp/'work.sqlite');v=p.Provider(profile)
    wid=h.ComposedWorkHost(store=s,selector=v.selector,plugin_service=v).start(objective=profile.objective,source_id='preparation')['work']['work_id'];t=Transport(mode)
    scope=dict(mode='fixture-transport',anchors=json.loads(j.canonical(t.anchors)),transport={},reasoning_effort='medium');now=int(time.time());cfg=n.config_for(s,v,wid,scope,budget=j.Budget(16,3,3,2,4),created=now,expires=now+1800)
    host=n.Host.admit_native(s,v,wid,cfg,approved_digest=j.digest(cfg),scope=scope,transport=t,latest=t.latest,**kw);return host,t


def reopen(host,t,**kw):return n.Host(SqliteWorkStore(host.store.path),p.Provider(p.Profile.restore(host.provider.profile.manifest)),host.wid,j.Journal(host.journal.path,host.journal.config),scope=host.scope,transport=t,latest=t.latest,**kw)
def finish(host):
    for _ in range(4):
        r=host.drive(max_steps=64)
        if r['reason']!='bound_exhausted':return r
    raise AssertionError('unsettled')

@pytest.mark.parametrize('kind,mode,sends,dispatches,cycles,repairs',[('development','normal',4,2,1,0),('research','normal',4,2,1,0),('development','reject',6,2,2,0),('development','invalid',5,2,2,0),('development','continue',8,3,2,0),('development','repair',5,2,1,1)])
def test_canonical_candidate(tmp_path,kind,mode,sends,dispatches,cycles,repairs):
    host,t=make(tmp_path,kind,mode);assert host.drive(max_steps=8)['reason']=='bound_exhausted';host=reopen(host,t);assert finish(host)['reason']=='yielded'
    ev=host.store.events(host.wid);assert host.store.snapshot(host.wid).state is WorkState.COMPLETED and project_work_completion(ev)
    assert len(t.calls)==len(project_role_runs(ev))==sends and all(g.work_id==host.wid for g,_ in t.calls)
    assert host.journal.usage()==dict(sends=sends,dispatches=dispatches,steps=dispatches,cycles=cycles,repairs=repairs)
    assert host.journal.events()[-1]['kind']=='stop';caps=project_capability_needs(ev);assert caps[-1].outcome.observation['prepared_only'] is True
    assert all(x.outcome.observation['execution_authorized'] is False for x in caps)
    before=host.journal.events();assert finish(reopen(host,t))['reason']=='yielded' and host.journal.events()==before and len(t.calls)==sends


def test_rejected_no_completion(tmp_path):
    host,t=make(tmp_path,mode='reject-all');assert finish(host)['reason']=='yielded';ev=host.store.events(host.wid);assert not project_work_completion(ev) and not project_capability_needs(ev) and len(t.calls)==4 and host.journal.events()[-1]['kind']=='stop'


def test_duplicate_candidate_after_rejection(tmp_path):
    host,t=make(tmp_path,mode='duplicate');assert finish(host)['reason']=='yielded'
    ev=host.store.events(host.wid);assert not project_work_completion(ev) and not project_capability_needs(ev) and len(t.calls)==3
    assert host.journal.events()[-1]['kind']=='stop'


def test_native_recovery(tmp_path):
    def crash():raise RuntimeError('after native receipt')
    host,t=make(tmp_path,after_native_receipt=crash)
    with pytest.raises(Exception):finish(host)
    host=reopen(host,t);before=host.journal.events();assert host.recover() and host.journal.events()==before and len(t.calls)==1;assert finish(host)['reason']=='yielded' and len(t.calls)==4


def test_cap_recovery(tmp_path):
    def crash(kind):raise RuntimeError('after capability receipt')
    host,t=make(tmp_path,after_receipt=crash)
    with pytest.raises(Exception):finish(host)
    host=reopen(host,t);before=host.journal.events();assert host.recover() and host.journal.events()==before and len(t.calls)==2;assert finish(host)['reason']=='yielded' and host.journal.usage()['dispatches']==2


def test_unknown_no_replay(tmp_path):
    host,t=make(tmp_path,mode='unknown')
    with pytest.raises(Exception):finish(host)
    t.mode='normal';host=reopen(host,t);before=host.store.events(host.wid)
    with pytest.raises(j.Blocked,match='NATIVE_RECEIPT_MISSING_NO_REPLAY'):finish(host)
    assert len(t.calls)==1 and host.store.events(host.wid)==before


def test_wrong_binding(tmp_path):
    host,t=make(tmp_path,mode='wrong')
    with pytest.raises(j.Blocked,match='ROLE_RESPONSE_BINDING'):finish(host)
    assert len(t.calls)==1 and not project_capability_needs(host.store.events(host.wid))


def test_gh_read_allowlist_and_retry():
    import subprocess
    from types import SimpleNamespace
    read=Read();calls=[]
    def run(argv,**kw):
        calls.append(argv);assert argv==['gh','api',argv[2],'--method','GET'] and kw['timeout']==60 and kw['check'] is False
        if len(calls)==1:raise subprocess.TimeoutExpired(argv,60)
        return SimpleNamespace(returncode=0,stdout=j.canonical(read(argv[2])))
    port=a.GhRead(read.profile,run=run);a.snapshot(read.profile,port);assert len(calls)==7
    for endpoint in ['repos/example/project/pulls','repos/other/project','https://api.github.com/user']:
        with pytest.raises(j.Blocked,match='GET_ENDPOINT_SCOPE'):port(endpoint)
    assert len(calls)==7

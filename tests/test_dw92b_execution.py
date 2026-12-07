"""Offline external API emulation, real Gen2 and native durable receipts.
No real provider, git publication, CI, or external model calls.
"""
import base64
import copy
import json
import time
from types import SimpleNamespace
from uuid import uuid4
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore,WorkState
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.role_core import project_role_runs
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from tools import dw92b_execution_ports_v1 as e,dw92b_execution_pack_v1 as p,dw92b_execution_host_v1 as h,dw92b_preparation_ports_v1 as a,dw89_program_v1 as j,dw84_host_composition_v1 as composed
from test_dw92b_preparation import Read,Transport,patch,finish

class Api:
    def __init__(self,mode='normal'):
        self.read=Read();self.git=self.read.profile;self.basis=a.snapshot(self.git,self.read);self.mode=mode;self.calls=[];self.writes=[];self.refs={'main':self.git.commit};self.new_tree='d'*40;self.new_head='e'*40;self.pr=None
        self.base={k:dict(path=k,sha=v,mode='100644',type='blob') for k,v in self.git.files};self.base[self.git.workflow_path]=dict(path=self.git.workflow_path,sha=self.git.workflow_blob,mode='100644',type='blob');self.base['other.py']=dict(path='other.py',sha='f'*40,mode='100644',type='blob')
        self.next_tree=None;self.commit_created=False;self.polls=0;self.on_write=lambda n:None
    def __call__(self,method,path,body=None):
        self.calls.append((method,path,copy.deepcopy(body)));assert path.startswith('repos/example/project');path=path[len('repos/example/project'):]
        if method=='POST':
            self.writes.append((path,copy.deepcopy(body)));self.on_write(len(self.writes))
            if self.mode=='unknown' and len(self.writes)==1:raise TimeoutError('unknown write')
            if path=='/git/blobs':return dict(sha=a.oid(base64.b64decode(body['content'])))
            if path=='/git/trees':
                assert body['base_tree']==self.git.tree;self.next_tree=copy.deepcopy(self.base)
                for row in body['tree']:self.next_tree[row['path']]=row
                if self.mode=='tree-changed':self.next_tree['other.py']['sha']='1'*40
                return dict(sha=self.new_tree)
            if path=='/git/commits':assert body['parents']==[self.git.commit] and body['tree']==self.new_tree;self.commit_created=True;return dict(sha=self.new_head)
            if path=='/git/refs':
                ref=body['ref'].removeprefix('refs/heads/');assert ref not in self.refs;self.refs[ref]=body['sha'];return dict(ref=body['ref'],object=dict(sha=body['sha'],type='commit'))
            if path=='/pulls':
                assert body['base']=='main' and body['draft'] is True;self.pr=dict(number=7,state='open',draft=True,merged=False,head=dict(ref=body['head'],sha=self.refs[body['head']],repo=dict(id=123)),base=dict(ref='main',sha=self.git.commit,repo=dict(id=123)));return dict(number=7)
            raise AssertionError(path)
        assert method=='GET' and body is None
        if path=='':return dict(id=123,full_name=self.git.repository,private=False)
        if path=='/actions/workflows/17':return dict(id=17,path=self.git.workflow_path,state='active')
        if path.startswith('/git/matching-refs/heads/'):
            ref=path.removeprefix('/git/matching-refs/heads/');return [dict(ref='refs/heads/'+k,object=dict(sha=v,type='commit')) for k,v in self.refs.items() if k.startswith(ref)]
        if path=='/git/commits/'+self.git.commit:return dict(sha=self.git.commit,tree=dict(sha=self.git.tree),parents=[])
        if path=='/git/commits/'+self.new_head:
            assert self.commit_created;return dict(sha=self.new_head,tree=dict(sha=self.new_tree),parents=[dict(sha=self.git.commit)])
        if path=='/git/trees/'+self.git.tree+'?recursive=1':return dict(sha=self.git.tree,truncated=False,tree=list(self.base.values()))
        if path=='/git/trees/'+self.new_tree+'?recursive=1':return dict(sha=self.new_tree,truncated=False,tree=list(self.next_tree.values()))
        if path.startswith('/git/blobs/'):return self.read('repos/example/project'+path)
        if path=='/pulls/7':return copy.deepcopy(self.pr)
        if path.startswith('/actions/workflows/17/runs?'):
            assert self.pr;self.polls+=1;run=dict(id=33,head_sha=self.new_head,head_branch=self.pr['head']['ref'],event='pull_request',workflow_id=17,path=self.git.workflow_path,repository=dict(id=123),head_repository=dict(id=123),run_attempt=2 if self.mode=='wrong-attempt' else 1,actor=dict(login='owner'),triggering_actor=dict(login='owner'),status='queued' if self.mode=='pending' else 'completed',conclusion='failure' if self.mode=='failed-ci' else 'success')
            return dict(total_count=1,workflow_runs=[run])
        if path=='/actions/runs/33/jobs?per_page=100':
            row=dict(run_id=33,head_sha=self.new_head,status='completed',name='test (3.11)',conclusion='success',steps=[dict(name='Tests',status='completed',conclusion='failure' if self.mode=='step-failed' else 'success')]);return dict(total_count=1,jobs=[row])
        raise AssertionError(path)


def xp():return e.Profile(17,'owner',(('test (3.11)',('Tests',)),),('square returns x*x',),polls=2)
def prepared(api):return a.compile_patch(api.git,api.basis,patch())
def publish(api,**kw):
    wid=str(uuid4());port=e.Port(api.git,xp(),api,sleep=lambda _:None);checkpoints=[]
    r=port.publish(wid,api.basis,patch(),prepared(api),guard=kw.get('guard',lambda:None),checkpoint=lambda k,v:checkpoints.append((k,v)))
    return wid,port,r,checkpoints


def test_publication_and_ci():
    api=Api();wid,port,r,cps=publish(api);assert r['branch']==e.branch_for(wid) and len(api.writes)==5 and len(cps)==12
    assert [x[0] for x in api.writes]==['/git/blobs','/git/trees','/git/commits','/git/refs','/pulls']
    ci=port.observe(wid,r,guard=lambda:None);assert e.passed(xp(),r,ci) and api.pr['draft'] and not api.pr['merged'];assert len(api.writes)==5
    for key,value in [('head','a'*40),('workflow_blob','d'*40),('writes',99),('merged',True),('unchanged_after','f'*64)]:
        with pytest.raises(j.Blocked):e.verify_publication(api.git,wid,prepared(api),dict(r,**{key:value}))
    with pytest.raises(j.Blocked):e.verify_ci(xp(),r,dict(ci,head='a'*40))

@pytest.mark.parametrize('mode,passed',[('pending',False),('failed-ci',False),('step-failed',False)])
def test_ci_outcomes(mode,passed):
    api=Api(mode);wid,port,r,_=publish(api);ci=port.observe(wid,r,guard=lambda:None);assert e.passed(xp(),r,ci) is passed and len(api.writes)==5


def test_base_moved():
    api=Api();api.refs['main']='0'*40
    with pytest.raises(j.Blocked,match='BASE_MOVED'):publish(api)
    assert not api.writes


def test_wrong_tree():
    api=Api('tree-changed')
    with pytest.raises(j.Blocked,match='COMMIT_READBACK'):publish(api)
    assert len(api.writes)==3 and list(api.refs)==['main'] and api.pr is None


def test_ci_attempt_changed():
    api=Api('wrong-attempt');wid,port,r,_=publish(api)
    with pytest.raises(j.Blocked,match='CI_IDENTITY'):port.observe(wid,r,guard=lambda:None)


def test_gh_api_subprocess_scope():
    calls=[]
    def run(argv,**kw):calls.append((argv,kw));return SimpleNamespace(returncode=0,stdout='{}')
    api=e.GhApi('example/project',run=run);api('GET','repos/example/project');api('POST','repos/example/project/git/blobs',dict(content='eA==',encoding='base64'))
    assert calls[-1][0]==['gh','api','repos/example/project/git/blobs','--hostname','github.com','--method','POST','--input','-'] and json.loads(calls[-1][1]['input'])['content']=='eA=='
    for method,path in [('DELETE','/git/refs'),('PUT','/pulls/7/merge'),('POST','/actions/workflows/17/dispatches'),('PATCH','/git/refs/heads/main'),('GET','/contents/secrets')]:
        with pytest.raises(j.Blocked):api(method,'repos/example/project'+path,None if method=='GET' else {})
    with pytest.raises(j.Blocked):api('GET','repos/other/project')
    with pytest.raises(j.Blocked,match='POST_REF_SCOPE'):api('POST','repos/example/project/git/refs',dict(ref='refs/heads/main',sha='a'*40))
    with pytest.raises(j.Blocked,match='POST_PR_SCOPE'):api('POST','repos/example/project/pulls',dict(title='Codexia bounded reviewed candidate',head='main',base='main',draft=False,body='Draft only. Human review required. No merge.'))
    assert len(calls)==2


def make(tmp,mode='normal',cognition='normal',**kw):
    api=Api(mode);profile=p.Profile.create('Correct square and verify CI.',api.basis,xp());s=SqliteWorkStore(tmp/'work.sqlite');v=p.Provider(profile)
    wid=composed.ComposedWorkHost(store=s,selector=v.selector,plugin_service=v).start(objective=profile.objective,source_id='execution')['work']['work_id'];t=Transport(cognition)
    scope=dict(mode='fixture-transport',anchors=json.loads(j.canonical(t.anchors)),transport={},reasoning_effort='medium');now=int(time.time());cfg=h.config_for(s,v,wid,scope,'fixture-api',budget=j.Budget(16,4,4,2,4),created=now,expires=now+1800)
    host=h.Host.admit_native(s,v,wid,cfg,approved_digest=j.digest(cfg),scope=scope,effect_mode='fixture-api',api=api,transport=t,latest=t.latest,sleep=lambda _:None,**kw);return host,t,api

def reopen(host,t,api,**kw):return h.Host(SqliteWorkStore(host.store.path),p.Provider(p.Profile.restore(host.provider.profile.manifest)),host.wid,j.Journal(host.journal.path,host.journal.config),scope=host.scope,effect_mode='fixture-api',api=api,transport=t,latest=t.latest,sleep=lambda _:None,**kw)


def test_canonical_execution(tmp_path):
    host,t,api=make(tmp_path);assert finish(host)['reason']=='yielded';ev=host.store.events(host.wid)
    assert host.store.snapshot(host.wid).state is WorkState.COMPLETED and project_work_completion(ev)
    assert len(t.calls)==len(project_role_runs(ev))==4 and all(g.work_id==host.wid for g,_ in t.calls)
    assert [x.need.binding for x in project_capability_needs(ev)]==[p.ACTION,p.PUBLISH,p.CI,p.SEAL]
    assert host.journal.usage()==dict(sends=4,dispatches=4,steps=4,cycles=1,repairs=0) and host.journal.events()[-1]['kind']=='stop'
    assert len(api.writes)==5 and api.polls==2 and len([x for x in host.journal.events() if x['kind']=='checkpoint'])==12
    count=len(api.calls);host=reopen(host,t,api);assert finish(host)['reason']=='yielded' and len(api.calls)==count

@pytest.mark.parametrize('mode',['failed-ci','pending'])
def test_canonical_ci_attention(tmp_path,mode):
    host,t,api=make(tmp_path,mode);assert finish(host)['reason']=='yielded';ev=host.store.events(host.wid)
    assert not project_work_completion(ev) and len(t.calls)==2 and len(api.writes)==5
    assert project_durable_work_yield(host.wid,store=host.store).kind.value=='attention' and host.journal.events()[-1]['kind']=='stop'


def test_canonical_rejection_before_publication(tmp_path):
    host,t,api=make(tmp_path,cognition='reject');assert finish(host)['reason']=='yielded';assert len(t.calls)==6 and len(api.writes)==5 and host.journal.usage()['cycles']==2
    assert project_work_completion(host.store.events(host.wid))


def test_publication_receipt_recovery(tmp_path):
    calls=[]
    def crash(kind):
        calls.append(kind)
        if len(calls)==2:raise RuntimeError('after publication receipt')
    host,t,api=make(tmp_path,after_receipt=crash)
    with pytest.raises(Exception):finish(host)
    assert len(api.writes)==5;host=reopen(host,t,api);before=host.journal.events();assert host.recover() and host.journal.events()==before
    assert finish(host)['reason']=='yielded' and len(api.writes)==5 and project_work_completion(host.store.events(host.wid))


def test_unknown_write_no_replay(tmp_path):
    host,t,api=make(tmp_path,'unknown')
    with pytest.raises(Exception):finish(host)
    assert len(api.writes)==1;api.mode='normal';host=reopen(host,t,api);before=host.store.events(host.wid)
    with pytest.raises(j.Blocked,match='RECOVERY_RECEIPT_MISSING_OR_CHANGED'):finish(host)
    assert len(api.writes)==1 and host.store.events(host.wid)==before and not project_work_completion(before)
    cps=[x['data']['key'] for x in host.journal.events() if x['kind']=='checkpoint'];assert len(cps)==1 and cps[0].endswith('/write/1/intent')


def test_revoke_mid_publication(tmp_path):
    host,t,api=make(tmp_path);api.on_write=lambda n:host.revoke() if n==1 else None
    with pytest.raises(Exception):finish(host)
    assert len(api.writes)==1 and host.journal.events()[-1]['kind']=='stop' and not project_work_completion(host.store.events(host.wid))


def test_final_readback_changed(tmp_path):
    host,t,api=make(tmp_path);original=t.send_once
    def send(grant,prompt):
        r=original(grant,prompt)
        if len(t.calls)==4:api.pr['draft']=False
        return r
    t.send_once=send
    with pytest.raises(Exception):finish(host)
    assert len(api.writes)==5 and not project_work_completion(host.store.events(host.wid))


def test_write_checkpoint_verification():
    api=Api();wid,_,pub,cps=publish(api);need='need';rows=[dict(kind='checkpoint',data=dict(key=need+'/'+key,value=v,value_sha256=j.digest(v))) for key,v in cps]
    assert e.verify_write_checkpoints(api.git,wid,prepared(api),pub,rows,need)
    bad=copy.deepcopy(rows);bad[1]['data']['value']['sha']='0'*40;bad[1]['data']['value_sha256']=j.digest(bad[1]['data']['value'])
    with pytest.raises(j.Blocked,match='WRITE_RECEIPT_CHANGED'):e.verify_write_checkpoints(api.git,wid,prepared(api),pub,bad,need)
    with pytest.raises(j.Blocked,match='READBACK_PROOFS_MISSING'):e.verify_write_checkpoints(api.git,wid,prepared(api),pub,rows[:-1],need)


def test_cli_session(tmp_path):
    from tools import dw92b_execution_cli_v1 as cli
    api=Api();t=Transport();profile=p.Profile.create('Correct square and verify CI.',api.basis,xp());scope=dict(mode='fixture-transport',anchors=t.anchors,transport={},reasoning_effort='medium')
    root=tmp_path/'session';s=cli.create(root,profile,scope,effect_mode='fixture-api');assert not cli.status(root)['grant_admitted']
    with pytest.raises(j.Blocked,match='EXEC_EXACT_APPROVAL_REQUIRED'):cli.run(root,'start',transport=t,latest=t.latest,api=api,approved='0'*64,sleep=lambda _:None)
    assert not api.writes and not t.calls
    out=cli.run(root,'start',transport=t,latest=t.latest,api=api,approved=s['session_sha256'],sleep=lambda _:None)
    assert out['state']=='completed' and out['revoked'] and out['publication']['pr']==7 and out['ci']['run_id']==33 and out['pending_intents']==out['pending_post_intents']==[]
    before=len(api.calls);assert cli.run(root,'resume',transport=t,latest=t.latest,api=api,sleep=lambda _:None)['completion_id']==out['completion_id'];assert len(api.calls)==before
    with pytest.raises(j.Blocked,match='EXEC_EXACT_APPROVAL_REQUIRED'):cli.run(root,'start',transport=t,latest=t.latest,api=api,approved=s['session_sha256'],sleep=lambda _:None)


def test_cli_profile_get_only():
    from tools import dw92b_execution_cli_v1 as cli
    api=Api();spec=dict(purpose='Correct square.',git=api.git.manifest,execution=xp().manifest,max_rounds=2)
    profile=cli.read_profile(spec,api);assert profile.basis==api.basis and all(x[0]=='GET' for x in api.calls) and not api.writes
    def private(method,path,body=None):
        row=api(method,path,body)
        if path=='repos/example/project':row['private']=True
        return row
    with pytest.raises(j.Blocked,match='REPO_CHANGED_OR_NOT_PUBLIC'):cli.read_profile(spec,private)
    assert not api.writes

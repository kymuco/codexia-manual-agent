"""Mocked external ports with real scorer, archive checks and native cognition ledger."""
import copy
import io
import json
from pathlib import Path
import time
from uuid import uuid4
import zipfile
import pytest
from tools import dw88_research_contract_v1 as k
from tools import dw88_research_remote_v1 as r
from tools import dw88_research_live_v1 as l
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87b_program_cognition_host_v1 as n
from tools import dw88_mixed_runner_v1 as runner
from tools import dw88_mixed_science_v1 as science
from test_dw88_mixed_runner import Fixed, MockSplit, fake_generator
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn

@pytest.fixture(scope='module')
def plan():return science.check_plan(c.load_json(Path(__file__).parent/'fixtures/dw88_mixed/plan.json'))
@pytest.fixture(scope='module')
def collected(plan):return runner.collect(plan,Fixed(),dict,lambda kw:fake_generator(**kw),MockSplit)
@pytest.fixture
def env(tmp_path,plan):
    profile=dict(head='a'*40,workflow_id=123,workflow_sha256=r.WF_SHA,tree='b'*40,pr=75,ci_run=1234,pins=r.PINS,audit_sha256=r.AUDIT)
    anchors={key:dict(conversation_id=str(uuid4()),parent_message_id=str(uuid4()),response_sha256=n.sha(marker)) for key,marker in l.MARKERS.items()}
    session,admission,store,sc=l.prepare(tmp_path/'session',profile,plan,{},anchors)
    return session,admission,store,sc

def archive(env,plan,collected,alter=None):
    session,a,_,_=env;trace,online,verification=collected;result=science.score(plan,trace)
    files={'trace.json':r.encode(trace),'online.json':r.encode(online),'result.json':r.encode(result)}
    manifest=dict(schema='codexia.dw88.mixed-evidence.v1',campaign_id=a.digest,head_sha=session['profile']['head'],run_id=12345,attempt=1,protocol_sha256=science.PROTOCOL,frozen_source=c.FROZEN,source_tree_sha256=r.SOURCE_TREE,audit_sha256=r.AUDIT,workflow_sha256=r.WF_SHA,model_steps=49152,verification=verification,python='3.11.9',numpy='1.26.4',files={key:r.sha(v) for key,v in files.items()},execution_authorized=False,scientific_validity_verified=False,publication_authorized=False,work_completion=False)
    files['manifest.json']=r.encode(manifest)
    if alter:alter(files)
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for key,v in files.items():z.writestr(key,v)
    return out.getvalue()

class API:
    def __init__(self,env,raw,mode='ok'):
        self.session,self.admission,*_=env;self.raw=raw;self.posts=0;self.mode=mode;self.profile=self.session['profile'];self.rid=12345
    def matching(self,*_):
        if self.mode=='existing' or self.posts:return [self.run(self.rid)]
        return []
    def dispatch(self,*_):
        self.posts+=1
        if self.mode=='lost':raise TimeoutError('lost dispatch')
        return self.rid
    def run(self,rid):return dict(id=rid,workflow_id=self.profile['workflow_id'],run_attempt=2 if self.mode=='rerun' else 1,event='workflow_dispatch',head_branch='main',head_sha=self.profile['head'],path=r.WORKFLOW,display_title='DW88 Mixed '+self.admission.digest,repository=dict(id=r.w.REPO_ID),head_repository=dict(id=r.w.REPO_ID),actor=dict(login='kymuco'),triggering_actor=dict(login='kymuco'),status='completed',conclusion='failure' if self.mode=='fail' else 'success')
    def get(self,path):
        assert path=='/actions/runs/12345/jobs?per_page=100'
        names=('Checkout exact dispatched head','Checkout frozen scientific source','Set up pinned Python','Install pinned NumPy','Verify audited bytes','Execute exact reviewed protocol','Upload complete evidence')
        return dict(total_count=1,jobs=[dict(name='campaign',status='completed',conclusion='success',steps=[dict(name=name,status='completed',conclusion='skipped' if self.mode=='skip' and name==names[-2] else 'success') for name in names])])
    def artifacts(self,rid):return dict(total_count=1,artifacts=[dict(id=55,name=r.ARTIFACT,expired=False,size_in_bytes=len(self.raw),digest='sha256:'+r.sha(self.raw),workflow_run=dict(id=rid,repository_id=r.w.REPO_ID,head_repository_id=r.w.REPO_ID,head_branch='main',head_sha=self.profile['head']))])
    def archive(self,_):return self.raw

class Transport:
    def __init__(self,mode='ok'):self.sends=0;self.mode=mode
    def send_once(self,g,prompt):
        self.sends+=1;v=json.loads(json.loads(prompt)['context']);assert v['request']['authority']=='none; no follow-on execution'
        if self.mode=='lost':raise TimeoutError('lost')
        if 'worker_sha256' in v:out=dict(request_sha256=v['request_sha256'],worker_sha256=v['worker_sha256'],decision='reject' if self.mode=='reject' else 'approve',rationale='synthetic review')
        else:out=dict(request_sha256=v['request_sha256'],assessment=v['request']['result']['result'],decision='propose_next',rationale='synthetic result',limitations='synthetic limitations',next_hypothesis='synthetic hypothesis')
        if self.mode=='wrong':out['request_sha256']='0'*64
        raw=n.canonical(out);return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),str(uuid4()),n.sha(prompt),n.sha(raw),raw,'stop')

@pytest.mark.parametrize('mode,reason,sends',[('ok','research_reviewed',2),('reject','review_rejected',2),('lost','blocked',1),('wrong','blocked',1)])
def test_native_end_to_end(env,plan,collected,monkeypatch,mode,reason,sends):
    v,a,store,sc=env;api=API(env,archive(env,plan,collected));t=Transport(mode);monkeypatch.setattr(r,'deployed',lambda *args:v['profile'])
    stop=l.run(v,a,store,sc,api,{},plan,t,v['session_sha256']);assert stop['reason']==reason,stop['error'];assert api.posts==1 and t.sends==sends and stop['native']['revoked'] and not stop['execution_authorized'];assert k.read_journal(a.root,a)[-1]['kind']=='stop'
    if mode=='ok':assert stop['review']['decision']=='propose_next' and not stop['review']['next_execution_authorized'];assert len(stop['review']['receipts'])==2
    with pytest.raises(c.ContractError,match='SESSION_USED'):l.run(v,a,store,sc,api,{},plan,t,v['session_sha256'])
    assert api.posts==1 and t.sends==sends

@pytest.mark.parametrize('mode,posts',[('existing',0),('lost',1),('rerun',1),('fail',1),('skip',1)])
def test_remote_failure_no_review(env,plan,collected,monkeypatch,mode,posts):
    v,a,store,sc=env;api=API(env,archive(env,plan,collected),mode);t=Transport();monkeypatch.setattr(r,'deployed',lambda *args:v['profile'])
    stop=l.run(v,a,store,sc,api,{},plan,t,v['session_sha256']);assert stop['reason']=='blocked' and api.posts==posts and t.sends==0 and stop['native'] is None

@pytest.mark.parametrize('name', ['result.json','manifest.json','online.json','trace.json','extra'])
def test_tampering(env,plan,collected,name):
    v,a,*_=env
    def alter(files):
        if name=='extra':files['extra']=b'bad'
        else:files[name]=b'{}\n'
    raw=archive(env,plan,collected,alter)
    with pytest.raises((c.ContractError,KeyError,ValueError)):r.verify_archive(raw,r.sha(raw),v['profile'],a,12345,plan)

def test_valid_archive(env,plan,collected):
    v,a,*_=env;raw=archive(env,plan,collected);x=r.verify_archive(raw,r.sha(raw),v['profile'],a,12345,plan);assert len(x['result']['checks'])==34 and x['manifest']['model_steps']==49152
    with pytest.raises(c.ContractError,match='ARCHIVE_DIGEST'):r.verify_archive(raw,'0'*64,v['profile'],a,12345,plan)
    with pytest.raises(c.ContractError,match='MANIFEST_RECOMPUTATION'):r.verify_archive(raw,r.sha(raw),v['profile'],a,12346,plan)

def test_journal(env):
    _,a,*_=env;j=k.Journal(a,a.digest)
    with pytest.raises(c.ContractError,match='EVENT_ORDER'):j.append('verified_evidence',{})
    j.append('dispatch_intent',{});j.stop('blocked');assert k.read_journal(a.root,a)==j.events
    with pytest.raises(c.ContractError,match='REVOKED'):j.append('dispatch_receipt',{})
    p=Path(a.root)/'research-journal/01.json';v=json.loads(p.read_bytes());v['body']={'tampered':True};p.write_bytes(c.canonical(v))
    with pytest.raises(c.ContractError,match='JOURNAL_CHAIN'):k.read_journal(a.root,a)

def test_wrong_approval(env,plan):
    v,a,store,sc=env
    with pytest.raises(c.ContractError,match='SESSION_APPROVAL'):l.run(v,a,store,sc,None,{},plan,None,'bad')
    assert not (Path(a.root)/'approval.json').exists()

def test_wrong_budget(env):
    _,a,*_=env
    with pytest.raises(c.ContractError,match='CAPABILITY_BOUNDS'):k.Capability('x','0'*64,'0'*64,'0'*64,'0'*64,1,max_dispatches=2)
    with pytest.raises(c.ContractError,match='ADMISSION_BUDGET'):k.Admission(a.id,a.capability,a.root,a.created,a.created+7201)

def test_workflow_bytes():
    data=r.workflow_bytes();assert r.sha(data)==r.WF_SHA and b'workflow_dispatch:' in data and b'pull_request:' not in data and b'inputs.expected_head' in data
    text=data.decode();source=text.split("<<'PYTHON'\n",1)[1].split('\n          PYTHON',1)[0];compile('\n'.join(line[10:] for line in source.splitlines()),'workflow','exec')

class DeploymentAPI:
    def __init__(self,mode='ok'):
        self.mode=mode;self.head_sha='c'*40;self.pr_head='d'*40;self.tree_sha='e'*40;self.old={'README.md':('100644','blob','1'*40)}
        self.pub=dict(pr=75,head=self.pr_head,base=r.BASE,tree=self.tree_sha,workflow_sha256=r.WF_SHA)
    def actor(self):return 'kymuco'
    def head(self):return self.head_sha
    def tree(self,ref):
        if ref==r.BASE:return self.old
        v={**self.old,r.WORKFLOW:('100644','blob',r.blob(r.workflow_bytes()))}
        if self.mode=='extra':v['other']=('100644','blob','2'*40)
        return v
    def file(self,path,ref):assert path in r.PINS and ref==self.head_sha
    def get(self,path):
        if path=='/pulls/75':return dict(merged=True,state='closed',merge_commit_sha=self.head_sha,head=dict(sha=self.pr_head,ref=r.BRANCH,repo=dict(id=r.w.REPO_ID)),base=dict(ref='main',repo=dict(id=r.w.REPO_ID)),changed_files=1,commits=1)
        if path=='/git/commits/'+self.head_sha:return dict(parents=[dict(sha=r.BASE),dict(sha=self.pr_head)],tree=dict(sha=self.tree_sha))
        if path=='/actions/workflows/dw88-mixed-campaign.yml':return dict(path=r.WORKFLOW,state='disabled' if self.mode=='disabled' else 'active',id=55)
        if path.startswith('/actions/runs?'):return dict(total_count=1,workflow_runs=[dict(id=99,name='CI',head_sha=self.pr_head,status='completed',conclusion='failure' if self.mode=='ci' else 'success',run_attempt=1)])
        if path=='/actions/runs/99/jobs?per_page=100':return dict(total_count=3,jobs=[dict(name='Python '+v,status='completed',conclusion='success',steps=[dict(name=name,status='completed',conclusion='success') for name in ('Run Ruff','Run tests')]) for v in ('3.10','3.11','3.12')])
        raise AssertionError(path)

@pytest.mark.parametrize('mode,expected',[('ok',None),('extra','DEPLOYMENT_DIFF'),('disabled','WORKFLOW_INACTIVE'),('ci','CI_NOT_VERIFIED')])
def test_deployed_exact_tree_and_ci(mode,expected):
    api=DeploymentAPI(mode)
    if expected:
        with pytest.raises(c.ContractError,match=expected):r.deployed(api,api.pub)
    else:assert r.deployed(api,api.pub)['workflow_id']==55

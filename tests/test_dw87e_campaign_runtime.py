import copy
from dataclasses import replace
import time
import pytest
from tools import dw87e_campaign_runtime_v1 as m
from tools import dw87e_regime_workflow_v1 as w
from tools import dw87e_regime_campaign_v1 as c
from test_dw87e_regime_campaign import trace
from test_dw87e_regime_workflow import zip_data,run_metadata,artifact_metadata

class Reviews:
    def __init__(self, decisions=('magnitude','continue','stop')):
        self.decisions=iter(decisions); self.requests=[]
    def review(self,request):
        self.requests.append(request)
        return dict(request_sha256=c.digest(request),decision=next(self.decisions),receipt_sha256='b'*64)

class API:
    def __init__(self,negative=False,timeout=False,duplicate=False,corrupt=False,returned=True,failed=False):
        self.negative=negative; self.timeout=timeout; self.duplicate=duplicate; self.corrupt=corrupt; self.returned=returned; self.failed=failed
        self.posts=[]; self.data={}; self.raw={}; self.ids={}
    def runs(self,created):
        rows=list(self.data.values()); return rows+rows if self.duplicate and rows else rows
    def dispatch_once(self,inputs):
        self.posts.append(copy.deepcopy(inputs))
        if self.timeout: raise TimeoutError()
        phase=inputs['phase']; rid=100+len(self.posts)
        i=w.Identity(inputs['campaign_id'],phase,inputs['candidate'],m.HEAD,m.WF_SHA,m.WORKFLOW_ID,rid)
        self.ids[rid]=i; self.data[rid]=run_metadata(i)
        if self.failed: self.data[rid]['conclusion']='failure'
        if phase=='diagnostic':
            self.dt=trace(candidate=i.candidate,bad_eval=self.negative)
            f=w.bundle(self.dt,i); self.dr=c.strict_json(f['result.json'])['result_sha256']
        else:
            assert inputs['prior_run_id']=='101' and inputs['prior_artifact_sha256']==w.sha(self.raw[101]) and inputs['prior_result_sha256']==self.dr
            f=w.bundle(trace('policy',candidate=i.candidate),i,prior_trace=self.dt,prior=w._prior_link(i,self.ids[101],w.sha(self.raw[101]),self.dr))
        self.raw[rid]=zip_data(f)
        return rid if self.returned else None
    def run(self,rid): return self.data[rid]
    def artifacts(self,rid):
        r=artifact_metadata(self.ids[rid],self.raw[rid]); r['artifacts'][0]['id']=rid+1000; return r
    def archive(self,aid): return self.raw[aid-1000]+(b'corrupt' if self.corrupt else b'')

@pytest.fixture
def setup(tmp_path,monkeypatch):
    monkeypatch.setattr(m,'verify_profile',lambda api:m.PROFILE_SHA)
    monkeypatch.setattr(c,'basis',lambda *a:dict(basis_sha256=m.BASIS_SHA))
    return m.new_grant(tmp_path/'campaign')

def run(g,api,review):
    return m.Runtime(g,api,review,research_stop="research.json",mixed_stop="mixed.json").run(g.digest)

def test_profile():
    assert c.digest(m.profile())==m.PROFILE_SHA
    assert m.profile()['workflow_id']==439665871

def test_positive(setup):
    api=API(); r=Reviews(); s=run(setup,api,r)
    assert s['reason']=='policy_reviewed' and s['results']['policy']['result']['result']=='policy_pass'
    assert len(api.posts)==2 and len(r.requests)==3 and s['revoked'] and not s['work_completion']
    j=m.status(setup.root); assert j['state']=='revoked' and not j['replay_allowed']
    assert [e['body']['phase'] for e in j['events'] if e['kind']=='dispatch_intent']==['diagnostic','policy']
    assert (m.Path(setup.root)/'policy.zip').is_file()
    with pytest.raises(FileExistsError): run(setup,api,r)
    assert len(api.posts)==2

def test_negative_even_if_reviewer_continues(setup):
    api=API(negative=True); r=Reviews(); s=run(setup,api,r)
    assert s['reason']=='diagnostic_gate_closed' and len(api.posts)==1 and len(r.requests)==2
    assert 'policy' not in s['results']

def test_review_stops(setup):
    api=API(); s=run(setup,api,Reviews(('joint','stop')))
    assert s['reason']=='diagnostic_review_stopped' and len(api.posts)==1 and api.posts[0]['candidate']=='joint'

def test_selection_stops(setup):
    api=API(); s=run(setup,api,Reviews(('stop',)))
    assert s['reason']=='selection_stopped' and not api.posts

@pytest.mark.parametrize('kwargs',[dict(timeout=True),dict(duplicate=True),dict(corrupt=True),dict(failed=True)])
def test_uncertain_or_invalid_stops(setup,kwargs):
    api=API(**kwargs); s=run(setup,api,Reviews())
    assert s['reason'].startswith('blocked:') and len(api.posts)==1 and s['revoked']
    with pytest.raises(FileExistsError): run(setup,api,Reviews())
    assert len(api.posts)==1

def test_204_discovery(setup):
    api=API(returned=False); s=run(setup,api,Reviews(('magnitude','stop')))
    assert s['reason']=='diagnostic_review_stopped' and len(api.posts)==1

def test_wrong_approval(setup):
    a=API()
    with pytest.raises(c.ContractError,match='EXACT_GRANT_REQUIRED'): m.Runtime(setup,a,Reviews(),research_stop="research.json",mixed_stop="mixed.json").run('0'*64)
    assert not a.posts and not m.Path(setup.root).exists()

def test_expiry(setup):
    g=replace(setup,created_unix=int(time.time())-100,expires_unix=int(time.time())-1)
    with pytest.raises(c.ContractError,match='GRANT_EXPIRED'): run(g,API(),Reviews())

def test_invalid_review(setup):
    class Bad(Reviews):
        def review(self,r): return dict(request_sha256='0'*64,decision='magnitude',receipt_sha256='b'*64)
    api=API(); s=run(setup,api,Bad())
    assert s['reason'].startswith('blocked:') and not api.posts

def test_poll_budget(setup,monkeypatch):
    class Pending(API):
        def runs(self,t): return []
        def dispatch_once(self,i): self.posts.append(i); return None
    monkeypatch.setattr(m.time,'sleep',lambda _:None)
    api=Pending(); s=run(replace(setup,max_polls=2),api,Reviews())
    assert s['reason'].startswith('blocked:') and len(api.posts)==1

def test_journal_tamper(setup):
    run(setup,API(),Reviews(('stop',)))
    with m.sqlite3.connect(m.Path(setup.root)/'campaign.sqlite3') as db: db.execute("UPDATE events SET body=? WHERE seq=1",(b'{}',))
    with pytest.raises(c.ContractError,match='JOURNAL_CHAIN'): m.status(setup.root)

def test_profile_checks(monkeypatch):
    raw=b'test payload'
    p=m.profile(); p['files']=[dict(path='example',sha256=w.sha(raw),git_blob=m.git_blob(raw),size=len(raw))]
    monkeypatch.setattr(m,'profile',lambda:p)
    class P:
        def repository(self): return dict(id=w.REPO_ID,full_name=w.REPO,default_branch='main',archived=False)
        def actor(self): return w.ACTOR
        def head(self): return m.HEAD
        def workflow(self): return dict(id=m.WORKFLOW_ID,path=w.WORKFLOW,state='active')
        def blob(self,path): return raw
    assert m.verify_profile(P())==m.PROFILE_SHA
    class Changed(P):
        def blob(self,path): return b'changed'
    with pytest.raises(c.ContractError,match='DEPLOYED_BYTES_CHANGED'): m.verify_profile(Changed())
    class Moved(P):
        n=0
        def head(self): self.n+=1; return m.HEAD if self.n==1 else '0'*40
    with pytest.raises(c.ContractError,match='HEAD_CHANGED_DURING_PREFLIGHT'): m.verify_profile(Moved())


def test_crash_seal(setup):
    journal=m.Journal(setup,setup.digest)
    assert m.status(setup.root)['state']=='active'
    with pytest.raises(c.ContractError,match='PREVIOUS_OWNER_STOP_REQUIRED'): m.seal(setup.root,setup.digest)
    with pytest.raises(c.ContractError,match='EXACT_SEAL_REQUIRED'): m.seal(setup.root,'0'*64,previous_owner_stopped=True)
    stop=m.seal(setup.root,setup.digest,previous_owner_stopped=True)
    assert stop['reason']=='operator_sealed_no_replay' and m.status(setup.root)['state']=='revoked'
    assert m.seal(setup.root,setup.digest,previous_owner_stopped=True)==stop
    with pytest.raises(c.ContractError,match='CAMPAIGN_NOT_ACTIVE'): journal.event('poll_intent',{})


def test_durable_policy_gate(setup):
    j=m.Journal(setup,setup.digest)
    with pytest.raises(c.ContractError,match='DISPATCH_ORDER'): j.event('dispatch_intent',dict(phase='policy',inputs={}))
    with pytest.raises(c.ContractError,match='DISPATCH_REVIEW_GATE'): j.event('dispatch_intent',dict(phase='diagnostic',inputs={'candidate':'joint'}))


def test_basis_mismatch(setup,monkeypatch):
    monkeypatch.setattr(c,'basis',lambda *a:dict(basis_sha256='0'*64))
    with pytest.raises(c.ContractError,match='BASIS_CHANGED'): run(setup,API(),Reviews())
    assert not m.Path(setup.root).exists()


def test_stop_export_mismatch(setup):
    run(setup,API(),Reviews(('stop',)))
    (m.Path(setup.root)/'campaign-stop.json').write_bytes(b'{}')
    with pytest.raises(c.ContractError,match='STOP_EXPORT_CHANGED'): m.status(setup.root)

@pytest.mark.parametrize('code,body,expected',[(204,b'',None),(200,b'{"workflow_run_id":321}',321),(201,b'{"id":322}',322)])
def test_dispatch_exact_http(monkeypatch,code,body,expected):
    from io import BytesIO
    api=m.GitHubPort('test-token'); calls=[]
    class Resp(BytesIO): status=code
    class Opener:
        def open(self,r,timeout):
            calls.append(r); return Resp(body)
    api.opener=Opener()
    inputs=dict(campaign_id='a'*64,phase='diagnostic',candidate='joint',prior_run_id='none',prior_artifact_sha256='none',prior_result_sha256='none',confirmation=w.confirmation('a'*64,'diagnostic','joint','none'))
    assert api.dispatch_once(inputs)==expected and len(calls)==1
    assert calls[0].get_method()=='POST' and calls[0].full_url.endswith('/439665871/dispatches')
    assert c.strict_json(calls[0].data)==dict(ref='main',inputs=inputs)
    with pytest.raises(c.ContractError): api.dispatch_once({**inputs,'confirmation':'wrong'})
    assert len(calls)==1


def test_dispatch_timeout_no_retry():
    api=m.GitHubPort('test-token'); calls=[]
    class Opener:
        def open(self,r,timeout): calls.append(r); raise TimeoutError()
    api.opener=Opener()
    i=dict(campaign_id='a'*64,phase='diagnostic',candidate='joint',prior_run_id='none',prior_artifact_sha256='none',prior_result_sha256='none',confirmation=w.confirmation('a'*64,'diagnostic','joint','none'))
    with pytest.raises(TimeoutError): api.dispatch_once(i)
    assert len(calls)==1

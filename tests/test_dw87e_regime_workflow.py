import io
import stat
import zipfile
from dataclasses import replace
from urllib.error import HTTPError
from email.message import Message
import pytest
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87e_regime_workflow_v1 as w
from test_dw87e_regime_campaign import trace


def ident(phase='diagnostic',run_id=101,candidate='magnitude'):
    return w.Identity('c'*64,phase,candidate,'a'*40,'b'*64,987,run_id)

def zip_data(files):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for name,raw in files.items(): z.writestr(name,raw)
    return out.getvalue()

@pytest.fixture(scope='module')
def db():
    i=ident(); t=trace(); files=w.bundle(t,i); raw=zip_data(files)
    return i,t,files,raw,w.sha(raw),c.strict_json(files['result.json'])['result_sha256']

@pytest.fixture(scope='module')
def pb(db):
    di,dt,_,dr,ds,dresult=db
    i=ident('policy',102); link=w._prior_link(i,di,ds,dresult)
    files=w.bundle(trace('policy'),i,prior_trace=dt,prior=link); raw=zip_data(files)
    return i,files,raw,w.sha(raw)

def run_metadata(i):
    return dict(id=i.run_id,workflow_id=i.workflow_id,run_attempt=1,event='workflow_dispatch',head_branch='main',head_sha=i.head_sha,path=w.WORKFLOW,repository={'id':w.REPO_ID},head_repository={'id':w.REPO_ID},actor={'login':w.ACTOR},triggering_actor={'login':w.ACTOR},display_title='AR-DIAG-01 '+i.campaign_id+' '+i.phase,status='completed',conclusion='success')

def artifact_metadata(i,raw):
    return dict(total_count=1,artifacts=[dict(id=999,name=w.artifact_name(i.phase),expired=False,size_in_bytes=len(raw),digest='sha256:'+w.sha(raw),workflow_run=dict(id=i.run_id,repository_id=w.REPO_ID,head_repository_id=w.REPO_ID,head_branch='main',head_sha=i.head_sha))])

def test_diagnostic(db):
    i,t,_,raw,s,r=db; v=w.verify_archive(raw,i,s)
    assert v['result']['result']=='diagnostic_pass' and v['result']['result_sha256']==r and v['trace']==t
    assert v['manifest']['model_steps']==98304 and not v['manifest']['execution_authorized']

def test_policy(db,pb):
    di,_,_,dr,ds,dresult=db; i,_,raw,s=pb
    v=w.verify_archive(raw,i,s,prior_raw=dr,prior_identity=di,prior_zip_sha=ds,prior_result_sha=dresult)
    assert v['result']['result']=='policy_pass' and v['manifest']['prior']['run_id']==di.run_id

@pytest.mark.parametrize('change,value',[('campaign_id','d'*64),('candidate','joint'),('head_sha','e'*40),('workflow_id',3),('workflow_sha256','f'*64),('run_id',5)])
def test_identity(db,change,value):
    i,_,_,raw,s,_=db
    with pytest.raises(c.ContractError): w.verify_archive(raw,replace(i,**{change:value}),s)

@pytest.mark.parametrize('change',['trace','result','manifest','extra','missing','zip_sha'])
def test_tamper(db,change):
    i,_,original,raw,s,_=db; files=dict(original)
    if change=='zip_sha':
        with pytest.raises(c.ContractError,match='ZIP_DIGEST'): w.verify_archive(raw,i,'0'*64)
        return
    if change=='extra': files['../evil']=b'1'
    elif change=='missing': del files['manifest.json']
    else:
        name=change+'.json'; value=c.strict_json(files[name]); value['execution_authorized']=True; files[name]=w.raw_json(value)
    altered=zip_data(files)
    with pytest.raises(c.ContractError): w.verify_archive(altered,i,w.sha(altered))

def test_rehashed_forgery(db):
    i,_,files,_,_,_=db; files=dict(files)
    v=c.strict_json(files['result.json']); v['evaluation_counts']['target-0.8']['positives']=179; v['result_sha256']=c.digest({k:x for k,x in v.items() if k!='result_sha256'}); files['result.json']=w.raw_json(v)
    m=c.strict_json(files['manifest.json']); m['result_sha256']=v['result_sha256'];m['result_file_sha256']=w.sha(files['result.json']); files['manifest.json']=w.raw_json(m)
    z=zip_data(files)
    with pytest.raises(c.ContractError,match='EVIDENCE_RECOMPUTATION_MISMATCH'): w.verify_archive(z,i,w.sha(z))

def test_policy_requires_passing_prior(pb,db):
    i,_,raw,s=pb; di,_,_,dr,ds,dresult=db
    with pytest.raises(c.ContractError,match='PRIOR_REQUIRED'): w.verify_archive(raw,i,s)
    with pytest.raises(c.ContractError,match='PRIOR_IDENTITY'): w.verify_archive(raw,i,s,prior_raw=dr,prior_identity=replace(di,campaign_id='d'*64),prior_zip_sha=ds,prior_result_sha=dresult)
    bad=w.bundle(trace(bad_eval=True),di); br=zip_data(bad); r=c.strict_json(bad['result.json'])['result_sha256']
    with pytest.raises(c.ContractError,match='DIAGNOSTIC_GATE_CLOSED'): w.verify_archive(raw,i,s,prior_raw=br,prior_identity=di,prior_zip_sha=w.sha(br),prior_result_sha=r)

def test_negative():
    i=ident(); raw=zip_data(w.bundle(trace(bad_eval=True),i)); r=w.verify_archive(raw,i,w.sha(raw))['result']; assert r['result']=='diagnostic_fail' and r['next_action']=='stop_negative'

def test_zip_limits():
    good={n:b'{}' for n in w.LIMITS}; out=io.BytesIO()
    with zipfile.ZipFile(out,'w') as z:
        for n,b in good.items():
            f=zipfile.ZipInfo(n);f.create_system=3;f.external_attr=(stat.S_IFLNK|0o777)<<16;z.writestr(f,b)
    with pytest.raises(c.ContractError,match='ZIP_MEMBER_TYPE'): w.read_zip(out.getvalue())
    good['trace.json']=b'0'*(c.MAX_TRACE_BYTES+1)
    with pytest.raises(c.ContractError,match='ZIP_MEMBER_SIZE'): w.read_zip(zip_data(good))
    with pytest.raises(c.ContractError,match='ZIP_SIZE'): w.read_zip(b'0'*(w.MAX_ZIP+1))

@pytest.mark.parametrize('key,value',[('run_attempt',2),('event','pull_request'),('head_sha','0'*40),('head_branch','other'),('workflow_id',2),('actor',{'login':'other'}),('display_title','other'),('conclusion','failure')])
def test_run_binding(key,value):
    i=ident(); r=run_metadata(i);r[key]=value
    with pytest.raises(c.ContractError): w.verify_run(r,i)

@pytest.mark.parametrize('key,value',[('expired',True),('name','other'),('digest',None),('size_in_bytes',w.MAX_ZIP+1),('workflow_run',{})])
def test_artifact_binding(db,key,value):
    i,_,_,raw,_,_=db;a=artifact_metadata(i,raw);a['artifacts'][0][key]=value
    with pytest.raises(c.ContractError): w.verify_artifact_list(a,i)

def test_fetch_verified(db):
    i,_,_,raw,s,_=db
    class API:
        def __init__(self): self.calls=[]
        def run(self,r): self.calls.append('run'); assert r==i.run_id; return run_metadata(i)
        def artifacts(self,r): self.calls.append('artifacts'); return artifact_metadata(i,raw)
        def archive(self,a): self.calls.append('archive'); assert a==999; return raw
    api=API(); assert w.fetch_verified(api,i,expected_zip_sha=s)[1]['result']['result']=='diagnostic_pass'
    assert api.calls==['run','artifacts','archive','run','artifacts']
    class Changed(API):
        def artifacts(self,r):
            result=super().artifacts(r)
            if self.calls.count('artifacts')>1: result['artifacts'][0]['id']=1000
            return result
    with pytest.raises(c.ContractError): w.fetch_verified(Changed(),i)

def test_confirmation():
    e=dict(AR_PHASE='diagnostic',AR_CANDIDATE='joint',AR_CAMPAIGN='c'*64,AR_PRIOR_RUN='none',AR_PRIOR_ZIP='none',AR_PRIOR_RESULT='none',AR_CONFIRM=w.confirmation('c'*64,'diagnostic','joint','none'))
    assert w.inputs(e)==('c'*64,'diagnostic','joint','none','none','none')
    with pytest.raises(c.ContractError): w.inputs({**e,'AR_CONFIRM':'RUN'})
    with pytest.raises(c.ContractError): w.inputs({**e,'AR_PRIOR_RUN':'1'})
    e.update(AR_PHASE='policy',AR_PRIOR_RUN='101',AR_PRIOR_ZIP='a'*64,AR_PRIOR_RESULT='b'*64,AR_CONFIRM=w.confirmation('c'*64,'policy','joint','b'*64))
    assert w.inputs(e)[1]=='policy'
    with pytest.raises(c.ContractError): w.inputs({**e,'AR_PRIOR_RUN':'-1'})

def test_wrong_actor():
    with pytest.raises(c.ContractError,match='WORKFLOW_ENVIRONMENT'): w.runner_main({})

def test_redirect_no_token(monkeypatch):
    api=w.ReadAPI('synthetic-token'); calls=[]
    def op(url,headers):
        calls.append((url,headers))
        if len(calls)==1:
            h=Message();h['Location']='https://example.blob.core.windows.net/artifact?secret=synthetic'
            raise HTTPError(url,302,'redirect',h,io.BytesIO(b''))
        return io.BytesIO(b'archive')
    monkeypatch.setattr(api,'_open',op)
    assert api.archive(1)==b'archive'
    assert 'Authorization' in calls[0][1] and 'Authorization' not in calls[1][1]

def test_redirect_host_denied(monkeypatch):
    api=w.ReadAPI('synthetic-token')
    def op(url,headers):
        h=Message();h['Location']='https://example.blob.core.windows.net.evil.example/a';raise HTTPError(url,302,'redirect',h,io.BytesIO(b''))
    monkeypatch.setattr(api,'_open',op)
    with pytest.raises(c.ContractError,match='ARTIFACT_REDIRECT_HOST'): api.archive(1)

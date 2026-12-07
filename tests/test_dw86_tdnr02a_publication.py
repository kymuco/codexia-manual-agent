import base64
import pytest
from tools import dw86_tdnr02a_publication_v1 as p, dw86_tdnr02a_report_v1 as c
from tools.dw86_research_evidence_v1 import sha,digest,EvidenceError
from test_dw86_research_report import finished,pins
from test_dw86_synthesis_live import session
from test_dw86_research_synthesis import scope,validated
from test_dw86_tdnr02a_evidence import evidence

HEAD='f'*40
class Remote:
    def __init__(self,plan):self.plan=plan;self.calls=[];self.mutations=[];self.branch=None;self.created=False;self.main=p.MAIN;self.fail_at=0;self.bad_bytes=False;self.fail_readback=False
    def pr(self,number,branch,head,base,base_sha):
        return dict(number=number,state='open',draft=True,merged_at=None,changed_files=1,title=self.plan['title'],body=self.plan['body'],head=dict(ref=branch,sha=head,repo=dict(full_name=p.REPO)),base=dict(ref=base,sha=base_sha,repo=dict(full_name=p.REPO)))
    def call(self,method,endpoint,body=None,*,not_found=False):
        self.calls.append((method,endpoint,body));s=endpoint.removeprefix('repos/'+p.REPO+'/');plan=self.plan;file=plan['files'][0];blob=p.pub.blob_sha(file['content'])
        if method=='GET':
            if s=='git/ref/heads/main':return {'object':{'sha':self.main}}
            if s=='git/ref/heads/'+p.BASE_BRANCH:return {'object':{'sha':p.BASE}}
            if s=='pulls/71':return self.pr(71,p.BASE_BRANCH,p.BASE,'codexia/adaptive-reservoir-d3d740f961fb','bb45fd76fac81fdcacc8f1bbf33301de9a97eed4')
            if s=='git/ref/heads/'+plan['branch']:return {'object':{'sha':self.branch}} if self.branch else None
            if s.startswith('contents/') and not_found:return None
            if s=='pulls/72' and self.created:
                if self.fail_readback:raise p.gate.GateStop('read unavailable')
                return self.pr(72,plan['branch'],HEAD,p.BASE_BRANCH,p.BASE)
            if s=='compare/'+p.BASE+'...'+HEAD:return dict(status='ahead',base_commit={'sha':p.BASE},merge_base_commit={'sha':p.BASE},files=[dict(filename=p.PATH,sha=blob,status='added')])
            if s=='git/commits/'+HEAD:return dict(sha=HEAD,parents=[{'sha':p.BASE}])
            if s=='contents/'+p.PATH+'?ref='+HEAD:return dict(path=p.PATH,type='file',encoding='base64',sha=blob,content=base64.b64encode(b'bad' if self.bad_bytes else file['content'].encode()).decode())
        else:
            self.mutations.append((method,s,body))
            if len(self.mutations)==self.fail_at:raise p.gate.GateStop('ambiguous')
            if method=='POST' and s=='git/refs':self.branch=p.BASE;return {'ref':body['ref']}
            if method=='PUT' and s=='contents/'+p.PATH:self.branch=HEAD;return {'commit':{'sha':HEAD},'content':{'sha':blob}}
            if method=='POST' and s=='pulls':self.created=True;return {'number':72,'draft':True,'head':{'ref':plan['branch']}}
        raise AssertionError((method,s))

@pytest.fixture
def prepared(finished,tmp_path,monkeypatch):
    root,store,sess,provider,out,sends=finished
    f,r=pins(root,out);dest=tmp_path/'export';m=c.export(root,dest,f,r)
    for k,v in dict(REVIEW_FILE=f,REVIEW_RESULT=r,REPORT=m['report_sha256'],MANIFEST=m['manifest_sha256'],BASE=m['research_head']).items():monkeypatch.setattr(p,k,v)
    new=tmp_path/'publication';s=p.prepare(new,root,dest);_,_,g,n,plan=p.load(new)
    return new,s,Remote(plan),dest,root,store,sess,sends

def approval(s):return lambda _: 'PUBLISH '+s['session_digest'][:12]

def test_publish(prepared):
    root,s,api,_,_,store,sess,sends=prepared;ev=store.events(sess['work_id'])
    result=p.run(root,'apply',api,approval(s));assert result['pr_number']==72 and result['head_sha']==HEAD
    assert [m[0] for m in api.mutations]==['POST','PUT','POST'] and api.mutations[-1][2]['draft'] is True
    status=p.run(root,'status');assert status['revoked'] and status['need_state']=='succeeded';assert p.run(root,'recover',api)==result
    assert len(api.mutations)==3 and len(sends)==2 and ev==store.events(sess['work_id'])
    with pytest.raises(EvidenceError):p.run(root,'apply',api,approval(s))

def test_decline(prepared):
    root,s,api,*_=prepared
    with pytest.raises(EvidenceError,match='NOT_APPROVED'):p.run(root,'apply',api,lambda _: 'no')
    assert not api.mutations and not (root/'approval.json').exists()

def test_tampered_export(prepared):
    root,s,api,dest,*_=prepared;(dest/p.NAME).write_bytes(b'changed')
    with pytest.raises(EvidenceError,match='EXPORTED_REPORT_CHANGED'):p.run(root,'apply',api,approval(s))
    assert not api.calls

def test_main_moved(prepared):
    root,s,api,*_=prepared;api.main='a'*40
    with pytest.raises(EvidenceError,match='RESEARCH_FRONTIER_MOVED'):p.run(root,'apply',api,approval(s))
    assert not api.mutations

@pytest.mark.parametrize('i',[1,2,3])
def test_ambiguous_no_replay(prepared,i):
    root,s,api,*_=prepared;api.fail_at=i
    with pytest.raises(Exception):p.run(root,'apply',api,approval(s))
    assert len(api.mutations)==i
    with pytest.raises(Exception):p.run(root,'apply',api,approval(s))
    with pytest.raises(Exception):p.run(root,'recover',api)
    assert len(api.mutations)==i

def test_readback_recovery(prepared):
    root,s,api,*_=prepared;api.fail_readback=True
    with pytest.raises(Exception):p.run(root,'apply',api,approval(s))
    assert len(api.mutations)==3;api.fail_readback=False
    assert p.run(root,'recover',api)['pr_number']==72 and len(api.mutations)==3

def test_bytes_recovery(prepared):
    root,s,api,*_=prepared;api.bad_bytes=True
    with pytest.raises(EvidenceError,match='REPORT_BYTES_CHANGED'):p.run(root,'apply',api,approval(s))
    assert not (root/'published.json').exists();api.bad_bytes=False
    assert p.run(root,'recover',api)['pr_number']==72 and len(api.mutations)==3

def test_expired(prepared,monkeypatch):
    root,s,api,*_=prepared
    monkeypatch.setattr(p.time,'time',lambda:s['grant']['expires_unix']+1)
    with pytest.raises(EvidenceError,match='PUBLICATION_ALREADY_ADMITTED_OR_INACTIVE'):p.run(root,'apply',api,approval(s))
    assert not api.calls

def test_drift_after_first_write(prepared):
    root,s,api,*_=prepared;original=api.call
    def change(method,endpoint,body=None,*,not_found=False):
        r=original(method,endpoint,body,not_found=not_found)
        if method=='POST' and endpoint.endswith('git/refs'):api.main='a'*40
        return r
    api.call=change
    with pytest.raises(Exception):p.run(root,'apply',api,approval(s))
    assert len(api.mutations)==1
    with pytest.raises(Exception):p.run(root,'apply',api,approval(s))
    assert len(api.mutations)==1

def test_status_no_external_calls(prepared):
    root,s,api,*_=prepared
    assert p.run(root,'status',api)['need_state']=='pending' and not api.calls

"""DW9.1 tests: real native SQLite work/authority, mock GitHub and model ports."""
import base64
import copy
import hashlib
import json
from uuid import uuid4

import pytest
from tools import dw91_product_v1 as p
from tools import dw89_program_v1 as k
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn


def oid(v):return hashlib.sha1(k.canonical(v).encode()).hexdigest()

class FakeAPI(p.API):
    def __init__(self,monkeypatch,mode='ok'):
        super().__init__(self.route);self.mode=mode;self.writes=[];self.refs={'main':p.BASE};self.pr=None;self.trees={};self.commits={};self.blobs={};self.runs={};self.heads=[];self.basefiles={x:'# fixture\n' for x in p.PATHS+p.REFERENCE}
        self.basefiles[p.CORE]='LOCAL_SESSION_REPEATABILITY_MIN_TAKES = 5\n\ndef _measurement_repeatability_stats(values):\n    return sum(values)\n\ndef run_local_session_repeatability():\n    return 0\n'
        self.basefiles[p.TEST]='def test_existing():\n    assert True\n';self.basefiles[p.RUNNER]='def main():\n    return 0\n';self.basefiles[p.WF]='name: ci\n'
        monkeypatch.setattr(p,'WF_BLOB',p.blob(self.basefiles[p.WF].encode()))
        t={}
        for name,content in self.basefiles.items():
            h=p.blob(content.encode());self.blobs[h]=content.encode();t[name]=dict(mode='100644',type='blob',sha=h)
        self.trees[p.TREE]=t;self.commits[p.BASE]=dict(sha=p.BASE,tree=dict(sha=p.TREE),parents=[])
    def route(self,method,endpoint,body=None):
        if endpoint=='user':return dict(login='wrong' if self.mode=='wrong-actor' else 'kymuco')
        prefix='repos/'+p.REPO;assert endpoint.startswith(prefix);path=endpoint[len(prefix):]
        if method=='GET':
            if path=='':return dict(id=p.REPO_ID,full_name=p.REPO,default_branch='main')
            if path=='/actions/workflows/'+str(p.WF_ID):return dict(id=p.WF_ID,path=p.WF,state='active')
            if path.startswith('/git/ref/heads/'):
                branch=path.removeprefix('/git/ref/heads/');h=self.refs.get(branch);return dict(ref='refs/heads/'+branch,object=dict(type='commit',sha=h)) if h else None
            if path.startswith('/git/commits/'):return copy.deepcopy(self.commits[path.split('/')[-1]])
            if path.startswith('/git/trees/'):
                h=path.split('/')[-1].split('?')[0];t=self.trees[h];return dict(sha=h,truncated=False,tree=[dict(path=name,**x) for name,x in t.items()])
            if path.startswith('/git/blobs/'):
                h=path.split('/')[-1];raw=self.blobs[h];return dict(sha=h,size=len(raw),encoding='base64',content=base64.b64encode(raw).decode())
            if path=='/pulls/7':return copy.deepcopy(self.pr)
            if '/runs?' in path:
                from urllib.parse import parse_qs
                head=parse_qs(path.split('?')[1])['head_sha'][0];rid=self.heads.index(head)+100;branch=self.pr['head']['ref'];fail=self.mode=='ci-fail' and rid==100
                r=dict(id=rid,workflow_id=p.WF_ID,path=p.WF,head_sha=head,head_branch=branch,event='pull_request',repository=dict(id=p.REPO_ID),head_repository=dict(id=p.REPO_ID),run_attempt=1,actor=dict(login='kymuco'),triggering_actor=dict(login='kymuco'),status='completed',conclusion='failure' if fail else 'success');self.runs[rid]=r;return dict(total_count=1,workflow_runs=[r])
            if '/jobs?' in path:
                rid=int(path.split('/')[3]);r=self.runs[rid];steps=[dict(name=s,status='completed',conclusion='failure' if r['conclusion']=='failure' and s=='Lint' else 'success') for s in p.STEPS]
                if self.mode=='missing-step':steps.pop()
                return dict(total_count=1,jobs=[dict(name='test (3.11)',head_sha=r['head_sha'],run_id=rid,status='completed',conclusion=r['conclusion'],steps=steps)])
            raise AssertionError(path)
        self.writes.append((method,path,body))
        if path=='/git/blobs':
            if self.mode=='lost-write':raise TimeoutError('mock lost write')
            raw=base64.b64decode(body['content']);h=p.blob(raw);self.blobs[h]=raw;return dict(sha=h)
        if path=='/git/trees':
            tree=copy.deepcopy(self.trees[body['base_tree']]);tree.update({x['path']:{a:b for a,b in x.items() if a!='path'} for x in body['tree']})
            if self.mode=='extra-file':tree['evil.py']=dict(mode='100644',type='blob',sha='a'*40)
            h=oid(tree);self.trees[h]=tree;return dict(sha=h)
        if path=='/git/commits':
            h=oid(body);self.commits[h]=dict(sha=h,tree=dict(sha=body['tree']),parents=[dict(sha=x) for x in body['parents']]);return dict(sha=h)
        if path=='/git/refs':
            branch=body['ref'].removeprefix('refs/heads/');assert branch not in self.refs and branch.startswith('codexia/dw91-');self.refs[branch]=body['sha'];self.heads.append(body['sha']);return dict(ref=body['ref'])
        if path=='/pulls':
            branch=body['head'];assert body['draft'] and body['base']=='main';self.pr=dict(number=7,state='open',draft=True,merged=False,head=dict(ref=branch,sha=self.refs[branch],repo=dict(id=p.REPO_ID)),base=dict(ref='main',sha=p.BASE,repo=dict(id=p.REPO_ID)));return copy.deepcopy(self.pr)
        if path.startswith('/git/refs/heads/') and method=='PATCH':
            branch=path.removeprefix('/git/refs/heads/');assert branch.startswith('codexia/dw91-') and body['force'] is False;assert self.commits[body['sha']]['parents']==[dict(sha=self.refs[branch])];self.refs[branch]=body['sha'];self.pr['head']['sha']=body['sha'];self.heads.append(body['sha']);return dict(ref='refs/heads/'+branch)
        raise AssertionError(path)

class History:
    def __init__(self):
        self.state={};self.initial={}
        for role,marker in p.MARKERS.items():
            chat=str(uuid4());a=dict(conversation_id=chat,parent_message_id=str(uuid4()),response_sha256=k.sha(marker));self.state[chat]=(a,marker);self.initial[role]=a
    def get(self):return self

class Transport:
    def __init__(self,h,mode):self.h,self.mode=h,mode;self.calls=[];self.rejects=0
    def send_once(self,g,prompt):
        v=json.loads(json.loads(prompt)['context']);req=v['request'];self.calls.append(req['stage']);orig=req.get('original_request',req);stage=orig['stage'];x=dict(request_sha256=v['request_sha256'])
        if self.mode=='lost-model':raise TimeoutError('mock lost model')
        if stage=='plan':
            i=orig['cycle'];a=f'    return {i}\n';b=f'    return {i+1}\n';test='def test_existing():\n    assert True\n';edits=[dict(path=p.CORE,before=a,after=b),dict(path=p.TEST,before=test,after=test+f'\n\ndef test_added_{i}():\n    assert True\n')]
            if self.mode=='invalid' and len(self.calls)==1:edits[0]['path']='.github/workflows/ci.yml'
            x.update(decision='plan',proposal=dict(task='fixture change',criteria=['fixture criterion'],edits=edits))
        elif stage in ('critique','review'):
            reject=self.mode=='always-reject' or (self.mode==stage+'-reject-once' and self.rejects==0)
            if reject:self.rejects+=1
            x.update(decision='reject' if reject else 'approve',rationale='fixture review')
        else:
            ci=orig['ci']['passed'];x.update(decision='achieved' if orig['cycle']==1 and ci else 'continue',criteria=[dict(criterion=c,status='met' if i==3 and ci or orig['cycle']==1 and ci else 'unmet' if i==3 else 'partial',evidence='fixture evidence') for i,c in enumerate(p.CRITERIA)],limitations='fixture only')
        raw='<CodeBlock language="json" editable={false}>'+json.dumps(x)+'</CodeBlock>';mid=str(uuid4());self.h.state[g.conversation_id]=(dict(conversation_id=g.conversation_id,parent_message_id=mid,response_sha256=k.sha(raw)),raw)
        return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),mid,k.sha(prompt),k.sha(raw),raw,'stop')

@pytest.mark.parametrize('model_mode,api_mode,reason,sends,pubs',[
 ('ok','ok','CANDIDATE_GOAL_REVIEWED',8,2),('invalid','ok','CANDIDATE_GOAL_REVIEWED',9,2),('critique-reject-once','ok','CANDIDATE_GOAL_REVIEWED',10,2),('review-reject-once','ok','CANDIDATE_GOAL_REVIEWED',10,2),('always-reject','ok','PLAN_REJECTED',4,0),('ok','ci-fail','CANDIDATE_GOAL_REVIEWED',8,2),('ok','lost-write','BLOCKED',2,0),('ok','extra-file','BLOCKED',2,0),('ok','missing-step','BLOCKED',2,1),('lost-model','ok','BLOCKED',1,0)])
def test_native_program(tmp_path,monkeypatch,model_mode,api_mode,reason,sends,pubs):
    api=FakeAPI(monkeypatch,api_mode);h=History();t=Transport(h,model_mode);monkeypatch.setattr(p.live,'latest',lambda client,chat:client.state[chat]);root=tmp_path/'session';s=p.prepare(root,p.basis_for(api),h.initial,{})
    result=p.run(root,s,api,h,s['session_sha256'],transport_factory=lambda *_:t,sleep=lambda _:None)
    assert result['reason']==reason,result['error'];assert result['used']['sends']==sends and len(t.calls)==sends and len(result['publications'])==pubs;assert result['all_native_revoked'] and not result['product_delivered'] and not result['merge_authorized'];assert api.refs['main']==p.BASE
    if pubs==2:
        assert len(api.heads)==2 and api.commits[api.heads[-1]]['parents']==[dict(sha=api.heads[0])];assert api.pr['draft'] and len([x for x in api.writes if x[1]=='/pulls'])==1
    if api_mode=='lost-write':assert len(api.writes)==1 and result['pending_intents']==['cycle/0/publish']
    before=len(api.writes)
    with pytest.raises(k.Blocked,match='EXACT_APPROVAL'):p.run(root,s,api,h,s['session_sha256'])
    assert len(api.writes)==before

@pytest.mark.parametrize('edit',[{'path':'.github/workflows/ci.yml','before':'name: ci','after':'name: bad'}, {'path':p.CORE,'before':'MIN_TAKES = 5','after':'MIN_TAKES = 1'}, {'path':p.TEST,'before':'assert True','after':'pass'}, {'path':p.DOC,'before':'missing','after':'new'}])
def test_scope(tmp_path,monkeypatch,edit):
    a=FakeAPI(monkeypatch)
    with pytest.raises(k.Blocked,match='MODEL_FIELDS'):p.compile_patch(dict(task='fixture',criteria=['fixture'],edits=[edit]),a.snapshot(p.BASE))


def test_wrong_actor(monkeypatch):
    a=FakeAPI(monkeypatch,'wrong-actor')
    with pytest.raises(k.Blocked,match='ACTOR_CHANGED'):p.basis_for(a)
    assert not a.writes

@pytest.mark.parametrize('method,expected',[('GET',3),('POST',1),('PATCH',1)])
def test_transport_no_write_retry(monkeypatch,method,expected):
    import subprocess
    calls=[]
    def fail(*a,**kw):
        calls.append(a);return subprocess.CompletedProcess(a,1,'','HTTP 503')
    monkeypatch.setattr(p.subprocess,'run',fail);monkeypatch.setattr(p.time,'sleep',lambda _:None)
    with pytest.raises(k.Blocked):p.call_gh(method,'repos/'+p.REPO+'/git/refs',{} if method!='GET' else None)
    assert len(calls)==expected


def test_review_projection_binds_bytes(monkeypatch):
    a=FakeAPI(monkeypatch);s=a.snapshot(p.BASE);patch=p.compile_patch(dict(task='test',criteria=['one'],edits=[dict(path=p.DOC,before='# fixture',after='# improved')]),s)
    v=p.review_projection(patch)
    assert v['plan_sha256']==k.digest(patch) and 'text' not in v['files'][p.DOC] and v['edits']==patch['edits']

"""Private project admission and multi-file native Work; all effects mocked."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from tools import dw92d_project_v1 as project, dw92c_admission_v1 as a, dw92c_registry_v1 as r, dw92c_host_v1 as h
from tools import dw92d_adaptive_session_v1 as adaptive, dw92d_native_transport_v1 as u, dw89_program_v1 as j
from test_dw92c_admission import env, ReadApi
from test_dw92b_adaptive import TwoDraftApi
from test_dw92b_execution import xp
from test_dw92b_preparation import Transport
from test_dw92d_native_transport import Client, fake_confirm
from test_dw92d_execution_consolidation import finish
import test_dw92b_preparation as fixtures

class PrivateApi(ReadApi):
    def __init__(self):
        super().__init__();self.visibility=True
        raw=b'def double(x):\n    return x\n';self.read.raw['src/extra.py']=raw
        oid=a.prep.oid(raw)
        self.git=a.prep.GitProfile.restore(dict(self.git.manifest,private=True,files=[*self.git.manifest['files'],['src/extra.py',oid]],edit_paths=['src/math.py','src/extra.py']))
        self.read.profile=self.git;self.base['src/extra.py']=dict(path='src/extra.py',sha=oid,mode='100644',type='blob')
    def __call__(self,method,path,body=None):
        v=super().__call__(method,path,body)
        return dict(v,private=self.visibility) if path=='repos/example/project' else v

class PrivateTwo(TwoDraftApi):
    def __init__(self):
        super().__init__('repair')
        for label in ('first','second'):
            prior=getattr(self,label);api=PrivateApi();api.mode=prior.mode;api.new_head=prior.new_head;api.new_tree=prior.new_tree
            setattr(self,label,api)
        self.current=self.first


def spec(env):
    auth=env[2]['transport']['auth_file'];paths=['src/math.py','src/extra.py','tests/test_math.py']
    return dict(schema=project.SPEC,project='pi',repository='example/project',repository_private=True,allow_model_source=True,allow_candidate_ci=True,source_paths=paths,edit_paths=paths[:2],default_paths=paths,default_edit_paths=paths[:2],execution=xp().manifest,repair_steps=[['test (3.11)','Tests']],auth_file=auth,max_rounds=2)


def prep(env,monkeypatch,api=None):
    registry,_,request,_,responses=env;api=PrivateApi() if api is None else api
    monkeypatch.setattr(u,'check_settings',lambda value:u.validate_settings(value))
    p=project.create_project(registry,spec(env),api=api);assert project.read_project(registry,'pi')==p
    q=project.request_for(p,'Correct both math helpers.',request['chats']['worker'],request['chats']['controller'])
    return registry,p,q,api,responses


def test_project_prepare_private(env,monkeypatch):
    reg,p,q,api,responses=prep(env,monkeypatch)
    assert q['repository_private'] and len(q['edit_paths'])==2
    result=project.prepare(reg,'pi',q,api=api,latest=responses.__getitem__)
    assert result['execution_authorized'] is False and not api.writes
    view=r.status(reg,result['work_id']);assert view['observed_phase']=='approval_required' and not view['grant_admitted']
    s,*_=r.load_session(result['root']);assert s['profile']['basis']['profile']['private'] is True
    assert s['config']['registry'][0]['max_writes']==12
    assert project.project_status(reg,'pi')['works'][0]['work_id']==result['work_id']
    saved=json.loads(Path(result['plan_path']).read_bytes());assert saved['request']['project_sha256']==p['project_sha256']
    assert 'DO_NOT_EXPORT_AUTH_BYTES' not in j.canonical(saved)

@pytest.mark.parametrize('field',['allow_model_source','allow_candidate_ci','repository_private'])
def test_explicit_project_approval(env,field):
    s=spec(env);s[field]=False
    with pytest.raises(j.Blocked):project.create_project(env[0],s,api=PrivateApi())
    assert not r.ids(env[0])


def test_private_pin_and_legacy_public(env,monkeypatch):
    reg,p,q,api,responses=prep(env,monkeypatch)
    with pytest.raises(j.Blocked,match='ADMISSION_PUBLIC_MAIN_REQUIRED'):a.pin(copy.deepcopy(env[2]),api)
    for changes in ({'repository_id':999},{'repository_private':False}):
        with pytest.raises(j.Blocked):a.pin(dict(q,**changes),api)
    profile,_=a.pin(q,api);git=profile.git;assert git.private and a.prep.GitProfile.restore(git.manifest)==git
    original=env[3].git;assert 'private' not in original.manifest and a.prep.GitProfile.restore(original.manifest)==original
    api.visibility=False
    with pytest.raises(j.Blocked,match='REPO_CHANGED_OR_NOT_PUBLIC'):adaptive.e.Port(git,profile.execution,api).check_base(lambda:None)
    assert not api.writes


def test_policy_tampering_and_scope(env,monkeypatch):
    reg,p,q,api,responses=prep(env,monkeypatch)
    with pytest.raises(j.Blocked,match='PROJECT_WORK_OUTSIDE_SCOPE'):project.request_for(p,'test',q['chats']['worker'],q['chats']['controller'],edits=['tests/test_math.py'])
    with pytest.raises(j.Blocked,match='PROJECT_REQUEST_CHANGED'):project.prepare(reg,'pi',dict(q,repository_id=456),api=api,latest=responses.__getitem__)
    path=project.project_dir(reg)/'pi.json';value=json.loads(path.read_bytes());value['spec']['allow_model_source']=False;path.write_text(json.dumps(value))
    with pytest.raises(j.Blocked,match='PROJECT_RECORD_CHANGED'):project.read_project(reg,'pi')
    assert not api.writes


def test_project_discovery_is_metadata_only():
    calls=[];head='a'*40;tree='b'*40
    rows={
        '':dict(full_name='example/project',id=123,private=True,archived=False,default_branch='main'),
        '/git/ref/heads/main':dict(ref='refs/heads/main',object=dict(sha=head,type='commit')),
        '/git/commits/'+head:dict(sha=head,tree=dict(sha=tree)),
        '/git/trees/'+tree+'?recursive=1':dict(sha=tree,truncated=False,tree=[dict(path='src/a.py',type='blob',mode='100644',size=20),dict(path='.env',type='blob',mode='100644',size=100),dict(path='src/large.py',type='blob',mode='100644',size=100000)]),
        '/actions/workflows?per_page=100':dict(total_count=1,workflows=[dict(id=17,name='CI',path='.github/workflows/ci.yml',state='active')]),
    }
    def run(args,**kwargs):
        calls.append(args);assert args[5:]==['--method','GET'];return SimpleNamespace(returncode=0,stdout=json.dumps(rows[args[2][len('repos/example/project'):]]))
    result=project.discover('example/project',run=run);assert result['repository_private'] and result['source_blobs_read']==0
    assert [x['path'] for x in result['eligible_source_files']]==['src/a.py','src/large.py'] and not result['eligible_source_files'][1]['fits_current_single_file']
    assert len(calls)==5


def test_private_multifile_adaptive_native(env,monkeypatch):
    reg,p,q,api,responses=prep(env,monkeypatch,PrivateTwo())
    result=project.prepare(reg,'pi',q,api=api,latest=responses.__getitem__);wid=result['work_id'];root=Path(result['root'])
    api.first.allow_effects=api.second.allow_effects=True
    original_patch=fixtures.patch
    def multi():
        v=original_patch();v['edits'].append(dict(path='src/extra.py',before='return x\n',after='return x+x\n'));return v
    monkeypatch.setattr(fixtures,'patch',multi)
    model=Transport('continue');model.anchors={cid:dict(pair[0]) for cid,pair in responses.items()};texts={cid:pair[1] for cid,pair in responses.items()}
    monkeypatch.setattr(u,'latest',lambda settings,cid:(model.latest(cid),texts[cid]))
    cls=adaptive.e.GhApi;original=cls.__init__
    def run(args,**kw):
        method=args[6];body=json.loads(kw['input']) if method=='POST' else None
        return SimpleNamespace(returncode=0,stdout=json.dumps(api(method,args[2],body)))
    monkeypatch.setattr(cls,'__init__',lambda self,repo,**kw:original(self,repo,run=kw.get('run',run)))
    monkeypatch.setattr(adaptive.e.time,'sleep',lambda _:None)
    calls=[]
    def child(args,timeout,**kw):
        calls.append(args[4]);session,store,pending,g,ledger,intent=u.request_binding(root,args[4],active=True)
        assert session['profile']['basis']['profile']['private'] is True
        prompt=u.render_prompt(pending.request);answer=model.send_once(g,prompt);texts[g.conversation_id]=answer.response_text
        c=Client(g,prompt,u.record_path(store,g.request_id),text=answer.response_text,assistant=answer.assistant_message_id,user=answer.user_message_id)
        u.perform(c,g,prompt,u.record_path(store,g.request_id),intent,guard=lambda:u.request_binding(root,g.request_id,active=True),confirm=fake_confirm)
    monkeypatch.setattr(u,'run_child',child)
    assert not api.writes and not calls
    h.arm(reg,wid,result['session_sha256']);assert not api.writes and not calls
    assert finish(reg,wid)['observed_phase']=='completed'
    view=r.status(reg,wid);assert view['revoked'] and not view['pending_intents'] and len(api.writes)==12 and len(calls)==6
    assert [x['writes'] for x in view['publications']]==[6,6]
    assert [x['conclusion'] for x in view['ci_runs']]==['failure','success']
    assert api.first.refs['main']==api.second.refs['main']==api.git.commit
    for candidate in (api.first.next_tree,api.second.next_tree):
        assert candidate['tests/test_math.py']==api.first.base['tests/test_math.py']
        assert candidate['src/extra.py']['sha']!=api.first.base['src/extra.py']['sha']


def test_project_snapshot_large_file_and_many_paths():
    import dataclasses
    from test_dw92b_preparation import Read
    reader=Read()
    reader.raw['src/math.py']=b'#'+b'x'*20000+b'\ndef square(x):\n    return x\n'
    for n in range(13):reader.raw['src/f'+str(n)+'.py']=b'x=1\n'
    files=tuple((k,a.prep.oid(v)) for k,v in reader.raw.items())
    reader.profile=dataclasses.replace(reader.profile,files=files,project_sha256='a'*64)
    git=reader.profile;basis=a.prep.snapshot(git,reader)
    assert len(basis['files'])>12 and len(basis['files'][0]['text'].encode())>16000
    compiled=a.prep.compile_patch(git,basis,fixtures.patch())
    assert len(compiled['files']['src/math.py']['text'].encode())>16000
    assert a.prep.GitProfile.restore(git.manifest).project_sha256=='a'*64
    assert a.prep.verify_patch(git,basis,fixtures.patch(),compiled)==compiled


@pytest.mark.parametrize('approved',[False,True])
def test_project_launch_exact_single_start(env,monkeypatch,approved):
    reg,p,q,api,responses=prep(env,monkeypatch)
    result=project.prepare(reg,'pi',q,api=api,latest=responses.__getitem__)
    wid=result['work_id'];digest=result['session_sha256'];calls=[]
    monkeypatch.setattr('builtins.input',lambda prompt:'START '+digest if approved else 'NO')
    monkeypatch.setattr(h,'arm',lambda registry,work,sha:(calls.append(('arm',work,sha)) or {'armed':True}))
    monkeypatch.setattr(h,'tick',lambda registry,work,steps:(calls.append(('tick',work,steps)) or {'reason':'yielded'}))
    if approved:
        project.execute_new(reg,result)
        assert calls==[('arm',wid,digest),('tick',wid,8)]
    else:
        with pytest.raises(j.Blocked,match='PROJECT_START_DECLINED'):project.execute_new(reg,result)
        assert calls==[]
    assert not api.writes

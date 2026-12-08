import base64
import copy
import hashlib
from pathlib import Path
from uuid import uuid4
import pytest
from tools import dw92c_admission_v1 as a, dw92c_registry_v1 as r, dw89_program_v1 as j
from test_dw92b_execution import Api,xp


class ReadApi(Api):
    def __init__(self):
        super().__init__();self.workflow=b'name: CI\non: pull_request\n';oid=a.prep.oid(self.workflow)
        self.git=a.prep.GitProfile.restore(dict(self.git.manifest,workflow_blob=oid));self.read.profile=self.git
        self.base[self.git.workflow_path]['sha']=oid;self.allow_effects=False
    def __call__(self,method,path,body=None):
        if method=='POST' and self.allow_effects:return super().__call__(method,path,body)
        assert method=='GET' and body is None
        if path=='repos/example/project':return dict(super().__call__(method,path,body),archived=False,default_branch='main')
        if path.endswith('/git/blobs/'+self.git.workflow_blob):return dict(sha=self.git.workflow_blob,encoding='base64',size=len(self.workflow),content=base64.b64encode(self.workflow).decode())
        return super().__call__(method,path,body)


@pytest.fixture
def env(tmp_path,monkeypatch):
    pilots=tmp_path/'pilots';pilots.mkdir();registry=r.init(tmp_path/'registry',pilots);api=ReadApi()
    supervisor=tmp_path/'supervisor.py';supervisor.write_bytes(b'fixture');auth=tmp_path/'auth.json';auth.write_text('DO_NOT_EXPORT_AUTH_BYTES')
    monkeypatch.setattr(a.live,'SUP',hashlib.sha256(supervisor.read_bytes()).hexdigest())
    chats={k:str(uuid4()) for k in a.dev.MARKERS};responses={cid:(dict(conversation_id=cid,parent_message_id=str(uuid4()),response_sha256=a.dev.old.sha(a.dev.MARKERS[k])),a.dev.MARKERS[k]) for k,cid in chats.items()}
    request=dict(schema=a.REQUEST,pack='reviewed-draft',purpose='Correct square, keep tests unchanged.',repository='example/project',paths=['src/math.py','tests/test_math.py'],edit_paths=['src/math.py'],execution=xp().manifest,max_rounds=2,chats=chats,transport=dict(supervisor_file=str(supervisor),auth_file=str(auth)))
    return registry,pilots,request,api,responses


def plan(env):
    registry,_,request,api,responses=env;return a.make_plan(registry,request,api=api,latest=responses.__getitem__,now=100)


def submit(env,p,approval=None,now=101):
    registry,_,_,api,responses=env;return a.submit(registry,p,p['plan_sha256'] if approval is None else approval,api=api,latest=responses.__getitem__,now=now)


def test_admission_and_registry(env,monkeypatch):
    registry,pilots,_,api,_=env;p=plan(env);assert not list(pilots.iterdir()) and not r.ids(registry) and not api.writes
    assert p['profile']['basis']['profile']['commit']==api.git.commit and p['workflow']['text']==api.workflow.decode() and 'DO_NOT_EXPORT_AUTH_BYTES' not in j.canonical(p)
    # For historical timestamp fixture, align registry's wall-clock for its observation.
    monkeypatch.setattr(r.time,'time',lambda:101)
    out=submit(env,p);assert out['execution_authorized'] is False and out['model_sends']==out['github_writes']==0
    view=r.status(registry,out['work_id']);assert view['observed_phase']=='approval_required' and not view['grant_admitted'];assert len(r.ids(registry))==1 and not api.writes
    with pytest.raises(j.Blocked,match='ADMISSION_ROOT_EXISTS'):submit(env,p)
    assert len(list(pilots.iterdir()))==1


@pytest.mark.parametrize('change',['digest','expired','changed-head','changed-workflow','changed-anchor','wrong-marker','supervisor'])
def test_plan_revalidation(env,change):
    _,pilots,request,api,responses=env;p=plan(env);approval=None;now=101
    if change=='digest':approval='0'*64
    if change=='expired':now=1900
    if change=='changed-head':api.refs['main']='d'*40
    if change=='changed-workflow':api.base[api.git.workflow_path]['sha']='d'*40
    if change=='changed-anchor':responses[request['chats']['worker']][0]['parent_message_id']=str(uuid4())
    if change=='wrong-marker':responses[request['chats']['worker']]=(responses[request['chats']['worker']][0],'other')
    if change=='supervisor':Path(request['transport']['supervisor_file']).write_bytes(b'changed')
    with pytest.raises(Exception):submit(env,p,approval,now)
    assert not list(pilots.iterdir()) and not api.writes


@pytest.mark.parametrize('change',['unsupported','extra-field','path-escape','multiple-edits','same-chat'])
def test_invalid_request(env,change):
    registry,pilots,request,api,responses=env
    if change=='unsupported':request['pack']='reviewed-research'
    if change=='extra-field':request['authority']='yes'
    if change=='path-escape':request['paths']=['../secret.py'];request['edit_paths']=request['paths']
    if change=='multiple-edits':request['edit_paths']=request['paths']
    if change=='same-chat':request['chats']['worker']=request['chats']['controller']
    before=len(api.calls)
    with pytest.raises(Exception):a.make_plan(registry,request,api=api,latest=responses.__getitem__,now=100)
    assert len(api.calls)==before and not list(pilots.iterdir())


def test_chat_collision(env,monkeypatch):
    registry,pilots,_,api,_=env;p=plan(env);other=plan(env);monkeypatch.setattr(r.time,'time',lambda:101);submit(env,p)
    with pytest.raises(j.Blocked,match='ADMISSION_CHAT_IN_USE'):submit(env,other)
    with pytest.raises(j.Blocked,match='ADMISSION_CHAT_IN_USE'):plan(env)
    assert len(list(pilots.iterdir()))==1 and not api.writes


def test_registration_failure_no_new_grant(env,monkeypatch):
    registry,pilots,_,api,_=env;p=plan(env);monkeypatch.setattr(r.time,'time',lambda:101)
    original=r.register
    with monkeypatch.context() as m:
        def interrupted(*args,**kw):raise RuntimeError('registration interrupted')
        m.setattr(r,'register',interrupted)
        with pytest.raises(RuntimeError,match='registration interrupted'):submit(env,p)
    root=next(pilots.iterdir());session,*_=r.load_session(root)
    assert not r.ids(registry) and not r.inspect(root)['grant_admitted']
    with pytest.raises(j.Blocked,match='ADMISSION_ROOT_EXISTS'):submit(env,p)
    original(registry,root,session['session_sha256']);assert r.status(registry,session['work_id'])['observed_phase']=='approval_required' and not api.writes


def test_plan_content_tamper(env):
    p=plan(env);p['profile']['purpose']='Different task'
    with pytest.raises(j.Blocked,match='ADMISSION_EXACT_PLAN_REQUIRED'):submit(env,p)
    assert not list(env[1].iterdir())


def test_other_registry(env,tmp_path):
    p=plan(env);pilots=tmp_path/'other-pilots';pilots.mkdir();other=r.init(tmp_path/'other-registry',pilots)
    with pytest.raises(j.Blocked,match='ADMISSION_REGISTRY_CHANGED'):a.submit(other,p,p['plan_sha256'],api=env[3],latest=env[4].__getitem__,now=101)
    assert not list(pilots.iterdir())


def test_cli_plan_submit_and_registry_route(env,tmp_path,monkeypatch,capsys):
    import json
    registry,pilots,request,api,responses=env
    request_path=tmp_path/'request.json';plan_path=tmp_path/'plan.json';a.rt.write_new(request_path,request)
    monkeypatch.setattr(a,'adapters',lambda request:dict(api=api,latest=responses.__getitem__))
    a.main(['plan','--registry',str(registry),'--request',str(request_path),'--plan',str(plan_path)])
    info=json.loads(capsys.readouterr().out);assert info['execution_authorized'] is False and not list(pilots.iterdir())
    a.main(['submit','--registry',str(registry),'--plan',str(plan_path),'--plan-sha256',info['plan_sha256']])
    out=json.loads(capsys.readouterr().out);assert out['observed_phase']=='approval_required'
    calls=[];monkeypatch.setattr(a.dev,'main',lambda argv:calls.append(argv))
    r.invoke(registry,out['work_id'],'start',approval=out['session_sha256']);assert calls==[['start','--root',out['root']]]
    assert not api.writes


def test_expiry_during_revalidation(env,monkeypatch):
    registry,pilots,_,api,responses=env;p=plan(env);times=iter([101,1900]);monkeypatch.setattr(a.time,'time',lambda:next(times))
    with pytest.raises(j.Blocked,match='ADMISSION_PLAN_EXPIRED'):a.submit(registry,p,p['plan_sha256'],api=api,latest=responses.__getitem__)
    assert not list(pilots.iterdir()) and not api.writes


def test_workflow_bytes_rejected(env):
    _,pilots,_,api,_=env;p=plan(env);api.workflow=b'changed bytes'
    with pytest.raises(j.Blocked,match='BLOB_BYTES'):submit(env,p)
    assert not list(pilots.iterdir()) and not api.writes


def test_admitted_work_completes_via_existing_executor(env,monkeypatch):
    from test_dw92b_execution import Transport
    registry,_,request,api,responses=env;p=a.make_plan(registry,request,api=api,latest=responses.__getitem__);out=a.submit(registry,p,p['plan_sha256'],api=api,latest=responses.__getitem__)
    t=Transport();t.anchors={cid:dict(pair[0]) for cid,pair in responses.items()}
    root=Path(out['root']);api.allow_effects=True
    from types import SimpleNamespace
    import json
    def run(args,**kw):
        assert args[:2]==['gh','api'] and args[3:6]==['--hostname','github.com','--method']
        method=args[6];body=json.loads(kw['input']) if method=='POST' else None
        return SimpleNamespace(returncode=0,stdout=json.dumps(api(method,args[2],body)))
    gh=a.ex.GhApi(request['repository'],run=run)
    with pytest.raises(j.Blocked,match='EXEC_EXACT_APPROVAL_REQUIRED'):
        a.dev.run(root,'start',transport=t,latest=t.latest,api=gh,approved='0'*64,sleep=lambda _:None)
    assert not api.writes and not t.calls
    result=a.dev.run(root,'start',transport=t,latest=t.latest,api=gh,approved=out['session_sha256'],sleep=lambda _:None)
    assert result['work_id']==out['work_id'] and result['state']=='completed' and result['revoked'] and len(api.writes)==5 and len(t.calls)==4
    assert r.status(registry,out['work_id'])['completion_id']==result['completion_id']


def test_native_admission_requires_common_host(env,monkeypatch):
    from tools import dw92d_native_transport_v1 as unified
    registry,_,request,api,responses=env
    del request['transport']['supervisor_file']
    monkeypatch.setattr(unified,'check_settings',unified.validate_settings)
    p=a.make_plan(registry,request,api=api,latest=responses.__getitem__)
    out=a.submit(registry,p,p['plan_sha256'],api=api,latest=responses.__getitem__)
    wid=out['work_id'];before=r.status(registry,wid)
    monkeypatch.setattr(a.dev,'main',lambda argv:pytest.fail('legacy executor entered'))
    with pytest.raises(j.Blocked,match='USE_COMMON_HOST'):
        r.invoke(registry,wid,'start',approval=out['session_sha256'])
    assert r.status(registry,wid)==before and not api.writes


@pytest.mark.parametrize('action',['start','resume'])
@pytest.mark.parametrize('entrypoint',['cli','run'])
def test_direct_native_progress_requires_common_host(env,monkeypatch,action,entrypoint):
    from tools import dw92d_native_transport_v1 as unified
    registry,_,request,api,responses=env
    del request['transport']['supervisor_file']
    monkeypatch.setattr(unified,'check_settings',unified.validate_settings)
    p=a.make_plan(registry,request,api=api,latest=responses.__getitem__)
    out=a.submit(registry,p,p['plan_sha256'],api=api,latest=responses.__getitem__)
    root=Path(out['root']);wid=out['work_id'];before=r.status(registry,wid)
    def forbidden(*args,**kwargs):pytest.fail('legacy route reached approval or external adapter')
    monkeypatch.setattr('builtins.input',forbidden)
    monkeypatch.setattr(a.dev.native,'transport_for',forbidden)
    with pytest.raises(j.Blocked,match='USE_COMMON_HOST'):
        if entrypoint=='cli':
            a.dev.main([action,'--root',str(root),'--previous-owner-stopped'])
        else:
            a.dev.run(root,action,transport=None,latest=forbidden,api=forbidden,
                      approved=out['session_sha256'])
    assert r.status(registry,wid)==before and not api.writes

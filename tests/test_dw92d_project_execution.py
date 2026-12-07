"""Real Git fixtures + common Host, fake model and fixture-only runner.
No live CWA, Docker, remote network or GitHub effects.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
import pytest
from tools import dw92d_project_execution_v1 as project,dw92d_project_execution_ports_v1 as ports,dw92d_project_execution_pack_v1 as p
from tools import dw92c_registry_v1 as r,dw92c_host_v1 as h,dw92d_native_transport_v1 as u,dw89_program_v1 as j,dw92c_workspace_v1 as ws
from test_dw92c_admission import env
from test_dw92d_native_transport import Client,fake_confirm


def git(root,*args):return subprocess.check_output(['git','-C',str(root),*args],stderr=subprocess.STDOUT,env=ports.git_env()).decode().strip()

@pytest.fixture
def local(env,tmp_path,monkeypatch):
    root=tmp_path/'private-pi';root.mkdir();git(root,'init');git(root,'config','user.name','Fixture');git(root,'config','user.email','fixture@example.invalid');git(root,'config','core.autocrlf','false')
    files={'src/mathutil.py':'def square(x):\n    return x\n','src/extra.py':'def double(x):\n    return x\n','tests/test_math.py':'import unittest\nfrom src.mathutil import square\nfrom src.extra import double\nclass TestMath(unittest.TestCase):\n    def test_values(self):\n        self.assertEqual(square(3),9)\n        self.assertEqual(double(3),6)\n','docs/large.md':'あ'*10000+'\n'+'last\n','pyproject.toml':'[project]\nname="fixture"\n','.env':'fixture-secret\n'}
    for path,text in files.items():
        file=root/path;file.parent.mkdir(exist_ok=True);file.write_bytes(text.encode())
    git(root,'add','-f','.');git(root,'commit','-m','base');head=git(root,'rev-parse','HEAD');(root/'src/mathutil.py').write_bytes(b'# dirty local edit\n');(root/'untracked.txt').write_text('not snapshot')
    reg,_,request,_,responses=env
    recipe=dict(image='sha256:'+'1'*64,argv=['python','-B','-m','unittest','discover','-s','tests'],timeout_seconds=60,memory_mb=1024,cpus=2,max_tree_bytes=20_000_000)
    spec=dict(schema=project.SPEC,project='pi-local',repository_path=str(root),source_patterns=['src/*','tests/*','docs/*','pyproject.toml','*'],edit_patterns=['src/*'],allow_model_source=True,allow_candidate_execution=True,recipe=recipe,auth_file=request['transport']['auth_file'],budget=dict(sends=30,dispatches=16,steps=16,cycles=12,repairs=4),lifetime_seconds=3600)
    monkeypatch.setattr(u,'check_settings',lambda v:u.validate_settings(v));monkeypatch.setattr(ports,'preflight',lambda v:dict(image=v['image'],local_daemon=True))
    rec=project.register(reg,spec);assert rec['pin']['commit']==head and rec['containers_started']==0
    profile=project.profile_for(project.load_project(reg,'pi-local'),'Fix square and double. Keep independent tests unchanged.')
    return reg,root,head,request,responses,profile


def test_paged_source_and_exact_pin(local):
    _,root,head,_,_,profile=local;v=profile.manifest
    a=ports.listing(v,dict(query='',offset=0));paths=[x['path'] for x in a['rows']]
    assert [x['path'] for x in ports.searching(v,dict(query='return x',offset=0))['rows']]==['src/extra.py','src/mathutil.py']
    assert not ports.searching(v,dict(query='fixture-secret',offset=0))['rows']
    assert 'pyproject.toml' in paths and '.env' not in paths and 'untracked.txt' not in paths
    first=ports.reading(v,dict(path='docs/large.md',offset=0));second=ports.reading(v,dict(path='docs/large.md',offset=first['next_offset']));assert first['end']==6000 and second['next_offset'] is None and first['text']+second['text']=='あ'*10000+'\nlast\n'
    assert ports.reading(v,dict(path='src/mathutil.py',offset=0))['text']=='def square(x):\n    return x\n'
    assert git(root,'rev-parse','HEAD')==head and (root/'src/mathutil.py').read_text()=='# dirty local edit\n'
    with pytest.raises(j.Blocked):ports.reading(v,dict(path='.env',offset=0))

@pytest.mark.parametrize('path',['../x.py','a/../b','a//b','C:/x','a\\b','a/.git/x','NUL.txt','x.'])
def test_paths(path):
    with pytest.raises(j.Blocked):ports.safe_name(path)


def test_scope_and_read_evidence(local):
    *_,profile=local;v=profile.manifest;read=ports.reading(v,dict(path='src/mathutil.py',offset=0));edit=dict(path='src/mathutil.py',before='return x',after='return x*x')
    assert p.validate_action(profile,'test',dict(edits=[edit]),[read])['edits']==[edit]
    with pytest.raises(j.Blocked,match='PROJECT_EDIT_REQUIRES_SOURCE_EVIDENCE'):p.validate_action(profile,'test',dict(edits=[edit]),[])
    with pytest.raises(j.Blocked,match='PROJECT_EDIT_SCOPE'):p.validate_action(profile,'test',dict(edits=[dict(edit,path='tests/test_math.py')]),[read])
    with pytest.raises(j.Blocked):p.validate_action(profile,'test',dict(edits=[edit],command=['rm']),[read])


def test_container_command(local,tmp_path):
    *_,profile=local;recipe=profile.manifest['recipe'];src=tmp_path/'candidate';src.mkdir();args=ports.command(recipe,src,'fixture')
    assert '--network=none' in args and '--read-only' in args and '--cap-drop=ALL' in args and '--pull=never' in args and '--user=65534:65534' in args
    assert args[args.index('--mount')+1]==f'type=bind,source={src.resolve()},target=/work,readonly' and args[-len(recipe['argv'])+1:]==recipe['argv'][1:]
    assert '--privileged' not in args and '--env-file' not in args


def setup(local,monkeypatch,*,interrupt=None,unknown=False):
    reg,root,head,request,responses,profile=local;result=project.prepare(reg,'pi-local','Fix square and double. Keep independent tests unchanged.',request['chats']['worker'],request['chats']['controller'],latest=responses.__getitem__)
    work=Path(result['root']);wid=result['work_id'];anchors={cid:dict(pair[0]) for cid,pair in responses.items()};texts={cid:pair[1] for cid,pair in responses.items()};calls=[];runs=[]
    monkeypatch.setattr(u,'latest',lambda value,cid:(anchors[cid],texts[cid]))
    def child(args,timeout,**kw):
        session,store,pending,g,ledger,intent=u.request_binding(work,args[4],active=True);assert session['schema']==project.SCHEMA
        context=json.loads(pending.request.context);stage=context['stage'];calls.append(context);decision='approve' if stage=='critique' else 'valid' if stage=='interpret' else 'complete';params=None
        if stage=='plan':
            ix=context['round'];seq=[('search',dict(query='return x',offset=0)),('read',dict(path='src/mathutil.py',offset=0)),('read',dict(path='src/extra.py',offset=0)),('test',dict(edits=[dict(path='src/mathutil.py',before='return x',after='return x+x'),dict(path='src/extra.py',before='return x',after='return x+x')])),('read',dict(path='tests/test_math.py',offset=0)),('test',dict(edits=[dict(path='src/mathutil.py',before='return x',after='return x*x'),dict(path='src/extra.py',before='return x',after='return x+x')]))];decision,params=seq[ix]
            if ix==4:assert any(a['observation'].get('result',{}).get('exit_code')==1 for a in context['recent'])
        text=j.canonical(dict(response_binding=context['response_binding'],decision=decision,params=params));assistant=str(uuid4());user=str(uuid4());prompt=u.render_prompt(pending.request)
        c=Client(g,prompt,u.record_path(store,g.request_id),text=text,assistant=assistant,user=user)
        u.perform(c,g,prompt,u.record_path(store,g.request_id),intent,guard=lambda:u.request_binding(work,g.request_id,active=True),confirm=fake_confirm)
        anchors[g.conversation_id]=dict(conversation_id=g.conversation_id,parent_message_id=assistant,response_sha256=u.sha(text));texts[g.conversation_id]=text
        if interrupt=='model' and len(calls)==1:raise RuntimeError('simulated interruption after saved native receipt')
    monkeypatch.setattr(u,'run_child',child)
    def runner(recipe,src,guard,checkpoint,name):
        # Only known synthetic fixture code; real tests, not a real Docker run.
        guard();checkpoint('container/intent',dict(name=name,argv_sha256=j.digest(ports.command(recipe,src,name)),image=recipe['image']));runs.append(name)
        if unknown:raise j.Blocked('fixture unknown execution')
        assert not (src/'.git').exists() and not (src/'untracked.txt').exists()
        proc=subprocess.run([sys.executable,*recipe['argv'][1:]],cwd=src,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),capture_output=True,timeout=30);raw=proc.stdout+proc.stderr
        out=dict(exit_code=proc.returncode,output=raw.decode(errors='replace'),output_sha256=hashlib.sha256(raw).hexdigest(),output_bytes=len(raw),truncated=False,image=recipe['image']);checkpoint('container/receipt',dict(name=name,result_sha256=j.digest(out)));return out
    monkeypatch.setattr(ports,'run_container',runner)
    assert not calls and not runs and r.status(reg,wid)['observed_phase']=='approval_required'
    h.arm(reg,wid,result['session_sha256']);assert not calls and not runs
    return reg,work,wid,calls,runs


def finish(reg,wid):
    for _ in range(40):
        out=h.tick(reg,wid,steps=16)
        if out['reason']!='bound_exhausted':return out
    raise AssertionError('not terminal')


def test_dynamic_project_native_and_real_fixture_tests(local,monkeypatch):
    reg,work,wid,calls,runs=setup(local,monkeypatch);out=finish(reg,wid);assert out['observed_phase']=='completed',out
    view=r.status(reg,wid);assert view['revoked'] and view['source_reads']==3 and [x['exit_code'] for x in view['project_attempts']]==[1,0] and len(set(runs))==2 and not view['pending_intents']
    assert git(local[1],'rev-parse','HEAD')==local[2] and (local[1]/'src/mathutil.py').read_text()=='# dirty local edit\n'
    attempt=work/view['project_attempts'][-1]['attempt'];assert (attempt/'source/src/mathutil.py').read_text()=='def square(x):\n    return x*x\n';assert (attempt/'source/tests/test_math.py').read_bytes()==ports.blob(local[-1].manifest,ports.check_pin(local[-1].manifest),'tests/test_math.py')
    assert ws.observe(reg,wid,detail=True)['project_attempts']==view['project_attempts'];before=(len(calls),len(runs));assert h.tick(reg,wid)['reason']=='completed' and before==(len(calls),len(runs))


def test_unknown_execution_blocks_replay(local,monkeypatch):
    reg,work,wid,calls,runs=setup(local,monkeypatch,unknown=True)
    for _ in range(20):
        out=h.sweep(reg,steps=16)[0]
        if out['reason']=='host_blocked':break
    assert len(runs)==1;view=r.status(reg,wid);assert view['observed_phase']=='recovery_required' and view['pending_intents'] and view['pending_post_intents']
    pending=h.tick(reg,wid);assert pending['reason']=='slice_recovery_required'
    with pytest.raises(j.Blocked):h.reconcile(reg,wid,pending['intent_sha256'],previous_owner_stopped=True)
    assert len(runs)==1


def test_native_receipt_recovery(local,monkeypatch):
    reg,work,wid,calls,runs=setup(local,monkeypatch,interrupt='model')
    for _ in range(8):
        out=h.sweep(reg,steps=4)[0]
        if out['reason']=='host_blocked':break
    assert len(calls)==1 and not runs;pending=h.tick(reg,wid);assert pending['reason']=='slice_recovery_required'
    h.reconcile(reg,wid,pending['intent_sha256'],previous_owner_stopped=True);assert len(calls)==1 and not runs
    assert finish(reg,wid)['observed_phase']=='completed'

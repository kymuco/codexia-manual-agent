import hashlib,json,os,subprocess,sys
from pathlib import Path
from uuid import uuid4
import pytest
from test_dw92d_project_execution import local,env,git,Client,fake_confirm
from tools import dw92e_developer_session_v2 as project,dw92e_developer_pack_v2 as p,dw92e_developer_ports_v2 as ports,dw92e_developer_v1 as cli
from tools import dw92c_registry_v1 as r,dw92c_host_v1 as h,dw92d_native_transport_v1 as u,dw89_program_v1 as j

def setup_v2(local,monkeypatch,*,interrupt=None,unknown=False):
    monkeypatch.setattr(ports,'preflight',lambda v:dict(image=v['image'],local_daemon=True))
    reg,root,head,request,responses,profile=local;result=project.prepare(reg,'pi-local','Fix square and double. Keep independent tests unchanged.',request['chats']['worker'],request['chats']['controller'],latest=responses.__getitem__)
    work=Path(result['root']);wid=result['work_id'];anchors={cid:dict(pair[0]) for cid,pair in responses.items()};texts={cid:pair[1] for cid,pair in responses.items()};calls=[];runs=[]
    monkeypatch.setattr(u,'latest',lambda value,cid:(anchors[cid],texts[cid]))
    def child(args,timeout,**kw):
        session,store,pending,g,ledger,intent=u.request_binding(work,args[4],active=True);assert session['schema']==project.SCHEMA
        context=json.loads(pending.request.context);stage=context['stage'];calls.append(context);decision='approve' if stage=='critique' else 'valid' if stage=='interpret' else 'complete';params=None
        if stage=='plan':
            ix=context['round'];seq=[('search',dict(query='return x',offset=0)),('read',dict(path='src/mathutil.py',offset=0)),('read',dict(path='src/extra.py',offset=0)),('test',dict(edits=[dict(path='src/mathutil.py',before='return x',after='return x+x'),dict(path='src/extra.py',before='return x',after='return x+x')])),('read',dict(path='tests/test_math.py',offset=0)),('test',dict(edits=[dict(path='src/mathutil.py',before='return x',after='return x*x'),dict(path='src/extra.py',before='return x',after='return x+x'),dict(op='create',path='src/new.py',text='VALUE = 3\n')]))];decision,params=seq[ix]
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



def test_full_v2_work_and_delivery(local,monkeypatch,tmp_path):
    reg,work,wid,calls,runs=setup_v2(local,monkeypatch);out=finish(reg,wid);assert out['observed_phase']=='completed',out
    dest=tmp_path/'delivery';receipt=cli.deliver(reg,wid,dest)
    assert (dest/'source/src/new.py').read_text()=='VALUE = 3\n'
    assert receipt['changes']['src/new.py']['before_blob'] is None
    assert git(local[1],'rev-parse','HEAD')==local[2] and not (local[1]/'src/new.py').exists()
    with pytest.raises(j.Blocked):cli.deliver(reg,wid,dest)
    (work/r.status(reg,wid)['project_attempts'][-1]['attempt']/'source/src/new.py').write_text('tampered')
    with pytest.raises(j.Blocked):cli.deliver(reg,wid,tmp_path/'tampered')
    assert not (tmp_path/'tampered').exists()


def test_create_delete_rename(local):
    *_,profile=local;v=profile.manifest;files=ports.check_pin(v);read=ports.reading(v,dict(path='src/mathutil.py',offset=0));read2=ports.reading(v,dict(path='src/extra.py',offset=0))
    edits=[dict(op='delete',path=read['path'],blob=read['blob']),dict(op='rename',path=read2['path'],to='src/sub/extra.py',blob=read2['blob']),dict(op='create',path='src/hello.py',text='hello')]
    ports.validate_edits(v,edits,[read,read2]);expected,changes,(raws,modes)=ports.compile_edits(v,files,edits)
    assert read['path'] not in expected and read2['path'] not in expected and expected['src/sub/extra.py']==read2['blob'] and changes['src/hello.py']['before_blob'] is None
    assert changes[read['path']]['after_blob'] is None
    with pytest.raises(j.Blocked):ports.validate_edits(v,edits,[])

@pytest.mark.parametrize('path',['src/mathutil.py','src/MATHUTIL.py','src/mathutil.py/nested','SRC/new.py','src/.env','src/../escape'])
def test_create_denied(local,path):
    *_,profile=local;v=profile.manifest
    with pytest.raises(j.Blocked):ports.compile_edits(v,ports.check_pin(v),[dict(op='create',path=path,text='x')])


def test_new_project(tmp_path):
    path=tmp_path/'new';out=cli.init_project(path,'Hackathon');assert out['pin']['file_count']==1 and (path/'README.md').read_text()=='# Hackathon\n'
    with pytest.raises(j.Blocked):cli.init_project(path,'overwrite')


def test_bootstrap_candidate_from_scratch(tmp_path):
    repo=tmp_path/'empty';cli.init_project(repo,'Empty project')
    root=tmp_path/'attempts';root.mkdir()
    profile=dict(repository_path=str(repo),pin=ports.pin(repo),source_patterns=['*'],edit_patterns=['*'],recipe=dict(image='sha256:'+'a'*64,argv=['python','-B','-m','unittest','discover','-s','tests'],timeout_seconds=30,memory_mb=512,cpus=1,max_tree_bytes=100000))
    edits=[dict(op='create',path='answer.py',text='def answer():\n    return 42\n'),dict(op='create',path='tests/test_answer.py',text='import unittest\nfrom answer import answer\nclass Test(unittest.TestCase):\n    def test_answer(self):\n        self.assertEqual(answer(),42)\n')]
    def runner(recipe,src,guard,checkpoint,name):
        r=subprocess.run([sys.executable,*recipe['argv'][1:]],cwd=src,capture_output=True,timeout=20,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'));raw=r.stdout+r.stderr
        return dict(exit_code=r.returncode,output=raw.decode(),output_sha256=hashlib.sha256(raw).hexdigest(),output_bytes=len(raw),truncated=False,image=recipe['image'])
    result=ports.test_candidate(profile,dict(edits=edits),root,'scratch',lambda:None,lambda *_:None,runner=runner)
    assert result['result']['exit_code']==0 and 'Ran 1 test' in result['result']['output']
    assert not (repo/'answer.py').exists()


def test_configure_requires_explicit_approval(local):
    reg,repo,_,request,_,profile=local
    with pytest.raises(j.Blocked):cli.configure(reg,'new',repo,request['transport']['auth_file'],profile.manifest['recipe'])
    rec=cli.configure(reg,'new',repo,request['transport']['auth_file'],profile.manifest['recipe'],approved=True)
    assert rec['model_sends']==rec['containers_started']==0 and rec['project']=='new'


def test_verified_git_patch(local,tmp_path):
    *_,profile=local;v=profile.manifest;files=ports.check_pin(v);first=ports.reading(v,dict(path='src/mathutil.py',offset=0));second=ports.reading(v,dict(path='src/extra.py',offset=0));edits=[dict(op='delete',path=first['path'],blob=first['blob']),dict(op='rename',path=second['path'],to='src/sub/extra.py',blob=second['blob']),dict(op='create',path='src/new.py',text='value=5\n')]
    patch,tree=ports.verified_patch(v,files,edits);assert b'diff --git a/src/new.py b/src/new.py' in patch and len(tree)==40
    assert git(local[1],'rev-parse','HEAD')==local[2] and not (local[1]/'src/new.py').exists()

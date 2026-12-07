import json
import time
from uuid import uuid4
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from codexia_manual_agent.role_core import project_role_runs, project_cognition_handoffs
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn, PORT_ID
from tools import dw92b_native_host_v1 as n, dw92b_repository_profile_v1 as repo, dw92b_dynamic_work_v1 as p, dw92b_capabilities_v1 as c, dw89_program_v1 as j, dw84_host_composition_v1 as h

class Transport:
    def __init__(self,mode='normal'):
        self.anchors={k:dict(conversation_id=k,parent_message_id='ready-'+k,response_sha256=c.sha_bytes(b'ready')) for k in ('worker','controller')};self.calls=[];self.mode=mode
    def latest(self,cid):return dict(self.anchors[cid])
    def send_once(self,g,prompt):
        assert g.parent_message_id==self.anchors[g.conversation_id]['parent_message_id'];ctx=json.loads(json.loads(prompt)['context']);self.calls.append((g,ctx))
        if self.mode=='unknown':raise TimeoutError('unknown')
        stage=ctx['stage'];keys=[s['key'] for s in ctx['profile']['specs']];v=dict(response_binding=ctx['response_binding'])
        if stage=='plan':v.update(decision='choose',key=next(k for k in keys if k not in ctx['covered']))
        elif stage=='critique':v['decision']='reject' if self.mode=='reject' and ctx['round']==0 else 'approve'
        elif stage=='interpret':v['decision']='valid'
        else:v['decision']='complete' if len(ctx['covered'])+1==len(keys) else 'continue'
        if self.mode=='wrong':v['response_binding']='0'*64
        text='not json' if self.mode=='repair' and stage=='plan' and ctx['repair'] is None and ctx['round']==0 else j.canonical(v)
        mid=str(uuid4());sha=c.sha_bytes(text.encode());self.anchors[g.conversation_id]=dict(conversation_id=g.conversation_id,parent_message_id=mid,response_sha256=sha)
        return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),mid,g.prompt_sha256,sha,text,'stop')

def make(tmp,mode='normal',count=1,budget=None,**kw):
    root=tmp/'repo';root.mkdir();names=[]
    for i in range(count):
        name=f'module{i}.py';(root/name).write_text(f'answer = {i}\n');names.append(name)
    profile=repo.pin(root,purpose='Review selected source files.',paths=names);s=SqliteWorkStore(tmp/'work.sqlite');v=p.Provider(profile)
    wid=h.ComposedWorkHost(store=s,selector=v.selector,plugin_service=v).start(objective=profile.objective,source_id='native-dynamic')['work']['work_id'];t=Transport(mode)
    scope=dict(mode='fixture-transport',anchors=json.loads(j.canonical(t.anchors)),transport={},reasoning_effort='medium');now=int(time.time());cfg=n.config_for(s,v,wid,root,scope,budget=budget or j.Budget(20,5,5,4,4),created=now,expires=now+1800)
    a=n.NativeHost.admit_native(s,v,wid,cfg,approved_digest=j.digest(cfg),root=root,scope=scope,transport=t,latest=t.latest,**kw);return a,t

def reopen(a,t,**kw):
    return n.NativeHost(SqliteWorkStore(a.store.path),p.Provider(repo.restore(a.provider.profile.manifest)),a.wid,j.Journal(a.journal.path,a.journal.config),root=a.root,scope=a.scope,transport=t,latest=t.latest,**kw)

def finish(a):
    for _ in range(5):
        r=a.drive(max_steps=64)
        if r['reason']!='bound_exhausted':return r
    raise AssertionError('unsettled')

@pytest.mark.parametrize('mode,count,sends,cycles,repairs',[('normal',1,4,1,0),('normal',2,8,2,0),('repair',1,5,1,1),('reject',1,6,2,0)])
def test_native_dynamic(tmp_path,mode,count,sends,cycles,repairs):
    a,t=make(tmp_path,mode,count);assert a.drive(max_steps=8)['reason']=='bound_exhausted';a=reopen(a,t);assert finish(a)['reason']=='yielded'
    ev=a.store.events(a.wid);assert a.store.snapshot(a.wid).state is WorkState.COMPLETED and project_work_completion(ev)
    assert len(t.calls)==len(project_role_runs(ev))==sends and all(g.work_id==a.wid for g,_ in t.calls)
    assert len(project_cognition_handoffs(ev))==sends and all(x.port_id==PORT_ID for x in project_cognition_handoffs(ev))
    assert a.journal.usage()==dict(sends=sends,dispatches=count+1,steps=count+1,cycles=cycles,repairs=repairs)
    assert a.journal.events()[-1]['kind']=='stop'
    before=a.journal.events();assert finish(reopen(a,t))['reason']=='yielded' and a.journal.events()==before and len(t.calls)==sends

def test_native_receipt_recovery(tmp_path):
    def crash():raise RuntimeError('after receipt')
    a,t=make(tmp_path,after_native_receipt=crash)
    with pytest.raises(Exception):finish(a)
    assert len(t.calls)==1;b=reopen(a,t);before=b.journal.events();assert b.recover() and b.journal.events()==before and len(t.calls)==1
    assert finish(b)['reason']=='yielded' and len(t.calls)==4

def test_unknown_no_replay(tmp_path):
    a,t=make(tmp_path,'unknown')
    with pytest.raises(Exception):finish(a)
    t.mode='normal';b=reopen(a,t);before=b.store.events(b.wid)
    with pytest.raises(j.Blocked,match='NATIVE_RECEIPT_MISSING_NO_REPLAY'):finish(b)
    assert len(t.calls)==1 and b.store.events(b.wid)==before

def test_wrong_binding(tmp_path):
    a,t=make(tmp_path,'wrong')
    with pytest.raises(j.Blocked,match='ROLE_RESPONSE_BINDING'):finish(a)
    assert len(t.calls)==1 and not project_capability_needs(a.store.events(a.wid))

def test_anchor_changed(tmp_path):
    a,t=make(tmp_path);t.anchors['worker']['parent_message_id']='changed'
    with pytest.raises(j.Blocked,match='NATIVE_ANCHOR_CHANGED'):finish(a)
    assert not t.calls and a.journal.usage()['sends']==0

def test_repair_budget(tmp_path):
    a,t=make(tmp_path,'repair',budget=j.Budget(8,5,5,4,0));assert finish(a)['reason']=='authority_required'
    assert len(t.calls)==1 and a.journal.usage()['repairs']==0
    a.revoke();assert finish(reopen(a,t))['reason']=='authority_inactive' and len(t.calls)==1

def test_repository_pin_restore_and_scope(tmp_path):
    root=tmp_path; (root/'main.py').write_bytes(b'answer=42\n');(root/'auth_data.txt').write_text('not for export')
    profile=repo.pin(root,purpose='Review main',paths=['main.py']);assert repo.restore(profile.manifest)==profile
    for path in ['auth_data.txt','../main.py','.git/config','main.py:secret','missing.json']:
        with pytest.raises(j.Blocked):repo.pin(root,purpose='Review',paths=[path])
    with pytest.raises(j.Blocked):repo.pin(root,purpose='Review',paths=['main.py','MAIN.py'])
    manifest=profile.manifest;manifest['objective']='different'
    with pytest.raises(j.Blocked):repo.restore(manifest)

def test_changed_file_blocks_completion(tmp_path):
    a,t=make(tmp_path);(a.root/'module0.py').write_bytes(b'changed\n');finish(a)
    ev=a.store.events(a.wid);assert not project_work_completion(ev);assert len(t.calls)==2
    assert project_capability_needs(ev)[0].state.value=='failed'

def test_parent_reservation_crash_no_send(tmp_path,monkeypatch):
    a,t=make(tmp_path)
    with monkeypatch.context() as m:
        def crash(*args,**kwargs):raise RuntimeError('after parent reservation')
        m.setattr(n.Ledger,'admit',crash)
        with pytest.raises(RuntimeError,match='after parent reservation'):finish(a)
    assert not t.calls and a.journal.usage()['sends']==1
    b=reopen(a,t)
    with pytest.raises(j.Blocked,match='NATIVE_RESERVATION_EXISTS_NO_REPLAY'):finish(b)
    assert not t.calls and b.journal.usage()['sends']==1

def test_capability_receipt_recovery(tmp_path):
    def crash(kind):
        if kind=='capability':raise RuntimeError('after capability receipt')
    a,t=make(tmp_path,after_receipt=crash)
    with pytest.raises(Exception):finish(a)
    assert len(t.calls)==2;b=reopen(a,t);before=b.journal.events();assert b.recover() and b.journal.events()==before
    assert finish(b)['reason']=='yielded' and len(t.calls)==4 and b.journal.usage()['dispatches']==2

"""Common admission, durable slices, CWA child receipts and adaptive Pack.
All external effects in these tests are fixtures; no live model or GitHub calls.
"""
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from tools import dw92c_admission_v1 as a, dw92c_host_v1 as h, dw92c_registry_v1 as r
from tools import dw92d_native_transport_v1 as u, dw92d_adaptive_session_v1 as adaptive
from tools import dw92c_workspace_v1 as workspace, dw89_program_v1 as j
from test_dw92c_admission import env, ReadApi
from test_dw92b_adaptive import TwoDraftApi
from test_dw92b_preparation import Transport
from test_dw92d_native_transport import Client, fake_confirm


class ReadTwoDraftApi(TwoDraftApi):
    def __init__(self,mode):
        super().__init__(mode)
        for label in ('first','second'):
            prior=getattr(self,label);api=ReadApi();api.mode=prior.mode;api.new_head=prior.new_head;api.new_tree=prior.new_tree
            api.basis=a.prep.snapshot(api.git,lambda path:api('GET',path,None))
            setattr(self,label,api)
        self.current=self.first


def setup(env,monkeypatch,mode='repair',interrupt=None):
    registry,pilots,request,_,responses=env
    request['pack']='adaptive-development';request['repair_steps']=[['test (3.11)','Tests']];del request['transport']['supervisor_file']
    monkeypatch.setattr(u,'check_settings',lambda value:u.validate_settings(value))
    api=ReadTwoDraftApi(mode)
    p=a.make_plan(registry,request,api=api,latest=responses.__getitem__)
    assert p['profile']['repair_steps']==request['repair_steps'] and p['scope']['mode']==u.MODE
    assert not api.writes
    out=a.submit(registry,p,p['plan_sha256'],api=api,latest=responses.__getitem__)
    root=Path(out['root']);wid=out['work_id'];api.first.allow_effects=api.second.allow_effects=True
    model=Transport('continue' if mode in ('repair','both-fail') else 'normal')
    model.anchors={cid:dict(pair[0]) for cid,pair in responses.items()};latest_text={cid:pair[1] for cid,pair in responses.items()}
    monkeypatch.setattr(u,'latest',lambda value,cid:(model.latest(cid),latest_text[cid]))
    cls=adaptive.e.GhApi;original=cls.__init__
    def run(args,**kw):
        method=args[6];body=json.loads(kw['input']) if method=='POST' else None
        return SimpleNamespace(returncode=0,stdout=json.dumps(api(method,args[2],body)))
    monkeypatch.setattr(cls,'__init__',lambda self,repo,**kw:original(self,repo,run=kw.get('run',run)))
    # No actual sleep or child launch. Real request binding and native transport receipts.
    monkeypatch.setattr(adaptive.e.time,'sleep',lambda _:None)
    calls=[]
    def child(args,timeout,**kw):
        assert args[:3]==['send','--root',str(root)]
        calls.append(args[4]);session,store,pending,g,ledger,intent=u.request_binding(root,args[4],active=True)
        assert session['schema']==adaptive.SCHEMA and u.read_sealed(u.record_path(store,g.request_id)/'intent.json')==intent
        prompt=u.render_prompt(pending.request);result=model.send_once(g,prompt);latest_text[g.conversation_id]=result.response_text
        c=Client(g,prompt,u.record_path(store,g.request_id),text=result.response_text,assistant=result.assistant_message_id,user=result.user_message_id)
        u.perform(c,g,prompt,u.record_path(store,g.request_id),intent,guard=lambda:u.request_binding(root,g.request_id,active=True),confirm=fake_confirm)
        if interrupt=='saved' and len(calls)==1:raise RuntimeError('simulated crash after receipt')
    monkeypatch.setattr(u,'run_child',child)
    assert r.status(registry,wid)['observed_phase']=='approval_required' and not calls and not api.writes
    return registry,root,wid,out,api,model,calls


def finish(registry,wid):
    for _ in range(40):
        result=h.tick(registry,wid,steps=8)
        if result['reason']!='bound_exhausted':return result
    raise AssertionError('no terminal yield')


def test_adaptive_live_mode_with_fixtures(env,monkeypatch):
    registry,root,wid,out,api,model,calls=setup(env,monkeypatch)
    h.arm(registry,wid,out['session_sha256']);assert not calls and not api.writes
    assert finish(registry,wid)['observed_phase']=='completed'
    view=r.status(registry,wid);assert view['kind']=='adaptive-development' and view['completion_id'] and view['revoked']
    assert len(calls)==len(set(calls))==6 and len(api.writes)==10
    assert view['usage']==dict(sends=6,dispatches=7,steps=7,cycles=2,repairs=0)
    assert [x['pr'] for x in view['publications']]==[7,8]
    assert [x['conclusion'] for x in view['ci_runs']]==['failure','success']
    assert view['publication']['head']==view['ci']['head'] and model.calls[2][1]['feedback']=='VERIFIED_REQUIRED_CI_FAILURE'
    assert len(list(root.glob('cwa-unified-*')))==6 and api.first.refs['main']==api.second.refs['main']==api.git.commit
    assert not view['pending_intents'] and not view['pending_post_intents']
    observed=workspace.observe(registry,wid,detail=True);assert observed['publications']==view['publications'] and observed['ci_runs']==view['ci_runs']
    before=(len(calls),len(api.calls));assert h.tick(registry,wid)['reason']=='completed';assert before==(len(calls),len(api.calls))


def test_offline_reconcile_adaptive_child(env,monkeypatch):
    registry,root,wid,out,api,model,calls=setup(env,monkeypatch,interrupt='saved')
    h.arm(registry,wid,out['session_sha256'])
    for _ in range(10):
        result=h.sweep(registry,steps=4)[0]
        if result['reason']=='host_blocked':break
    assert len(calls)==1 and not api.writes
    pending=h.tick(registry,wid);assert pending['reason']=='slice_recovery_required'
    before=len(api.calls)
    with monkeypatch.context() as m:
        m.setattr(u,'run_child',lambda *a,**k:pytest.fail('offline recovery launched child'))
        h.reconcile(registry,wid,pending['intent_sha256'],previous_owner_stopped=True)
    assert len(api.calls)==before and len(calls)==1
    assert finish(registry,wid)['observed_phase']=='completed' and len(api.writes)==10 and len(calls)==6


def test_unknown_second_post_stops(env,monkeypatch):
    registry,root,wid,out,api,model,calls=setup(env,monkeypatch)
    api.second.mode='unknown';h.arm(registry,wid,out['session_sha256'])
    for _ in range(40):
        result=h.sweep(registry,steps=8)[0]
        if result['reason']=='host_blocked':break
    assert len(api.writes)==6 and r.status(registry,wid)['pending_post_intents']
    pending=h.tick(registry,wid);assert pending['reason']=='slice_recovery_required'
    with pytest.raises(Exception):h.reconcile(registry,wid,pending['intent_sha256'],previous_owner_stopped=True)
    assert h.tick(registry,wid)['reason']=='slice_recovery_required' and len(api.writes)==6


@pytest.mark.parametrize('invalid',['supervisor','empty','unknown','duplicate','extra'])
def test_invalid_adaptive_request(env,invalid):
    registry,pilots,request,api,responses=env
    request['pack']='adaptive-development';request['repair_steps']=[['test (3.11)','Tests']]
    if invalid!='supervisor':del request['transport']['supervisor_file']
    if invalid=='empty':request['repair_steps']=[]
    if invalid=='unknown':request['repair_steps']=[['test (3.11)','Unknown']]
    if invalid=='duplicate':request['repair_steps']*=2
    if invalid=='extra':request['authority']='yes'
    with pytest.raises(j.Blocked):a.make_plan(registry,request,api=api,latest=responses.__getitem__)
    assert not api.calls and not list(pilots.iterdir())

"""Research admission and shared host, with synthetic transport/remote evidence only."""
import copy
from pathlib import Path
import pytest
from tools import dw92c_admission_v1 as a, dw92c_host_v1 as h, dw92c_registry_v1 as r
from tools import dw92d_native_transport_v1 as u, dw92d_research_session_v1 as research
from tools import dw92c_workspace_v1 as workspace, dw89_program_v1 as j
from codexia_manual_agent.standalone_host import research_deployment as pinned
from test_dw92c_admission import env
from test_dw92d_native_transport import Client, fake_confirm
from test_dw92d_execution_consolidation import finish
import test_dw92b_research as fixtures


def deployment():
    pub=pinned.publication();pins=pinned.pins_for(pub)
    return pinned.validate(dict(head=pinned.MERGE,workflow_id=pinned.AUDIT_ID,workflow_sha256=pub['plan']['files'][pinned.WORKFLOW]['sha256'],tree=pub['plan']['tree'],pins=pins,pr=76,audit_run=pinned.AUDIT_RUN,ci_run=pinned.CI_RUN,audit_archive=pinned.AUDIT_META,audit_sha256='b'*64))


def setup(env,monkeypatch,mode='normal'):
    registry,pilots,request,_,responses=env
    request=dict(schema=research.REQUEST,pack='reviewed-research',purpose='Bounded synthetic research.',predecessor_sha256='d'*64,max_rounds=2,chats=request['chats'],transport={'auth_file':request['transport']['auth_file']})
    responses={a.live.chat_id(cid):(dict(responses[a.live.chat_id(cid)][0],response_sha256=a.dev.old.sha(research.MARKERS[lane])),research.MARKERS[lane]) for lane,cid in request['chats'].items()}
    full=deployment();monkeypatch.setattr(fixtures,'SCOPE',research.ports.deployment_identity(full));remote=fixtures.Api(mode)
    monkeypatch.setattr(u,'check_settings',lambda value:u.validate_settings(value))
    # Patch the actual installed dependency shared by Admission, RuntimeFactory
    # and PinnedDw89Transport, not the historical CLI's re-exported names.
    original=pinned.api_for
    def factory(*,offline=False):
        api=original(offline=True)
        if not offline:api.token='fixture-live'
        return api
    monkeypatch.setattr(pinned,'api_for',factory)
    def verify(api):
        assert api.token=='fixture-live';remote.calls.append('pinned-preflight');return copy.deepcopy(full)
    monkeypatch.setattr(pinned,'verified',verify)
    for name in ('matching','dispatch_once','run','jobs','artifacts','archive'):
        def method(self,*args,_name=name):
            assert self.api.token=='fixture-live','external call during recovery'
            return getattr(remote,_name)(*args)
        monkeypatch.setattr(research.ports.PinnedDw89Transport,name,method)
    api=factory();plan=a.make_plan(registry,request,api=api,latest=responses.__getitem__)
    assert plan['workflow']==full and not remote.dispatches
    out=a.submit(registry,plan,plan['plan_sha256'],api=api,latest=responses.__getitem__);root=Path(out['root']);wid=out['work_id']
    model=fixtures.Cognition('continue');model.anchors={cid:dict(pair[0]) for cid,pair in responses.items()};latest_text={cid:pair[1] for cid,pair in responses.items()}
    monkeypatch.setattr(u,'latest',lambda value,cid:(model.latest(cid),latest_text[cid]));calls=[]
    def child(args,timeout,**kw):
        assert args[:3]==['send','--root',str(root)];calls.append(args[4]);session,store,pending,g,ledger,intent=u.request_binding(root,args[4],active=True)
        assert session['schema']==research.SCHEMA
        prompt=u.render_prompt(pending.request);result=model.send_once(g,prompt);latest_text[g.conversation_id]=result.response_text
        client=Client(g,prompt,u.record_path(store,g.request_id),text=result.response_text,assistant=result.assistant_message_id,user=result.user_message_id)
        u.perform(client,g,prompt,u.record_path(store,g.request_id),intent,guard=lambda:u.request_binding(root,g.request_id,active=True),confirm=fake_confirm)
    monkeypatch.setattr(u,'run_child',child)
    assert r.status(registry,wid)['observed_phase']=='approval_required';h.arm(registry,wid,out['session_sha256']);assert not calls and not remote.dispatches
    return registry,root,wid,remote,calls


def test_research_live_route_synthetic(env,monkeypatch):
    registry,root,wid,api,calls=setup(env,monkeypatch)
    assert finish(registry,wid)['observed_phase']=='completed'
    view=r.status(registry,wid);assert view['kind']=='reviewed-research' and view['revoked'] and view['completion_id']
    assert len(calls)==len(set(calls))==8 and len(api.dispatches)==2
    assert view['usage']==dict(sends=8,dispatches=5,steps=98307,cycles=2,repairs=0)
    assert len(view['research_runs'])==2 and all(x['assessment']=='hypothesis_fail' and x['scientific_validity_verified'] is False for x in view['research_runs'])
    assert len(list(root.glob('dw92b-research-*.zip')))==2 and len(list(root.glob('cwa-unified-*')))==8
    assert not view['pending_post_intents'] and not view['pending_intents']
    assert workspace.observe(registry,wid,detail=True)['research_runs']==view['research_runs']
    before=len(api.calls);assert h.tick(registry,wid)['reason']=='completed' and len(api.calls)==before


def test_unknown_research_dispatch(env,monkeypatch):
    registry,root,wid,api,calls=setup(env,monkeypatch,'unknown')
    for _ in range(30):
        if h.sweep(registry,steps=8)[0]['reason']=='host_blocked':break
    assert len(api.dispatches)==1 and r.status(registry,wid)['pending_post_intents']
    pending=h.tick(registry,wid);assert pending['reason']=='slice_recovery_required'
    before=len(api.calls)
    with pytest.raises(j.Blocked):h.reconcile(registry,wid,pending['intent_sha256'],previous_owner_stopped=True)
    assert len(api.dispatches)==1 and len(api.calls)==before and h.tick(registry,wid)['reason']=='slice_recovery_required'


@pytest.mark.parametrize('field,value',[('head','f'*40),('workflow_id',123),('audit_run',1),('audit_sha256','bad'),('pins',{})])
def test_pinned_deployment_changed(field,value):
    full=deployment();full[field]=value
    with pytest.raises(j.Blocked):pinned.validate(full)

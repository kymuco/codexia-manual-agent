"""No real model calls, auth, GitHub writes or remote reads."""
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from tools import dw92d_native_transport_v1 as u, dw92c_host_v1 as h, dw92c_registry_v1 as r, dw89_program_v1 as j
from tools import dw92c_admission_v1 as a
from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnGrant
from test_dw92c_admission import env
from test_dw92b_execution import Transport as ModelFixture


def grant(prompt='test prompt'):
    d='a'*64
    return SingleTurnGrant('work',d,'workflow',d,'role',d,'request',d,'dw92b-plan','chat','parent',u.sha(prompt),2000000000)


def payload(g,prompt,user='user',assistant='assistant',text='answer'):
    def node(mid,role,parts,parent,**fields):
        return dict(parent=parent,message=dict(id=mid,author=dict(role=role),content=dict(content_type='text',parts=parts),**fields))
    return dict(conversation_id=g.conversation_id,current_node=assistant,mapping={
        g.parent_message_id:node(g.parent_message_id,'assistant',['ready'],None),
        user:node(user,'user',[prompt],g.parent_message_id),
        assistant:node(assistant,'assistant',[text],user,recipient='all',channel='final',end_turn=True,status='finished_successfully',metadata={'finish_details':{'type':'stop'}})})


def fake_confirm(p,*,conversation_id,user_message_id,parent_message_id):
    assert p['conversation_id']==conversation_id
    node=p['mapping'][p['current_node']];assert node['parent']==user_message_id
    assert p['mapping'][user_message_id]['parent']==parent_message_id
    assert node['message']['metadata']['finish_details']['type']=='stop'
    return SimpleNamespace(message_id=node['message']['id'],text=node['message']['content']['parts'][0])


class Client:
    def __init__(self,g,prompt,path,mode='ok',text='answer',assistant='assistant',user='user'):
        self.g,self.prompt,self.path,self.mode=g,prompt,path,mode;self.calls=0;self.posts=0;self.reads=0
        self.identity=dict(conversation_id=g.conversation_id,user_message_id=user,parent_message_id=g.parent_message_id,temporary=False)
        self.answer=SimpleNamespace(conversation=SimpleNamespace(conversation_id=g.conversation_id,message_id=assistant),submitted_user_message_id=user,text=text)
        self.payload=payload(g,prompt,user=user,assistant=assistant,text=text)
    def send(self,prompt,**kw):
        self.calls+=1;assert prompt==self.prompt and kw['verify_final_text'] is True and kw['reconcile_stalled_stream'] is True and kw['temporary'] is False
        if self.mode=='before':raise TimeoutError()
        ident=dict(self.identity)
        if self.mode=='wrong-parent':ident['parent_message_id']='other'
        assert kw['on_dispatch_identity'](ident) is None
        assert (self.path/'dispatch.json').is_file()
        event=dict(type='request_payload_prepared',payload=dict(conversation_id=ident['conversation_id'],parent_message_id=ident['parent_message_id'],messages=[dict(id=ident['user_message_id'],author={'role':'user'},content={'parts':['bad' if self.mode=='wrong-prompt' else prompt]})]))
        kw['on_event'](event);kw['on_event']({'type':'stream_started'})
        if self.mode=='duplicate':kw['on_dispatch_identity'](ident)
        self.posts+=1
        if self.mode=='after':raise TimeoutError()
        if self.mode=='wrong-return':self.answer.text='other'
        return self.answer
    def _get_conversation_payload(self,cid):
        self.reads+=1;assert cid==self.g.conversation_id
        if self.mode=='read-timeout':raise TimeoutError()
        if self.mode=='wrong-read':self.payload['mapping'][self.identity['user_message_id']]['message']['content']['parts']=['bad']
        return self.payload


def prepare(tmp,g):
    intent=u.seal(dict(schema=u.SCHEMA,grant_sha256=g.digest,request_id=g.request_id));u.rt.write_new(tmp/'intent.json',intent);return intent


@pytest.mark.parametrize('mode',['ok','after'])
def test_verified_turn_and_no_second_send(tmp_path,mode):
    g=grant();i=prepare(tmp_path,g);c=Client(g,'test prompt',tmp_path,mode);guards=[]
    t=u.perform(c,g,'test prompt',tmp_path,i,guard=lambda:guards.append(1),confirm=fake_confirm)
    assert c.calls==c.posts==c.reads==1 and len(guards)==3 and u.saved_turn(tmp_path,i,g)==t
    assert u.read_sealed(tmp_path/'receipt.json')['method']==('readback-after-error' if mode=='after' else 'verified-send-readback')
    with pytest.raises(FileExistsError):u.perform(c,g,'test prompt',tmp_path,i,guard=lambda:None,confirm=fake_confirm)
    assert c.calls==1


@pytest.mark.parametrize('mode,posts,reads',[('before',0,0),('wrong-parent',0,0),('wrong-prompt',0,0),('duplicate',0,0),('wrong-read',1,1),('wrong-return',1,1)])
def test_ambiguous_and_invalid_results_never_admitted(tmp_path,mode,posts,reads):
    g=grant();i=prepare(tmp_path,g);c=Client(g,'test prompt',tmp_path,mode)
    with pytest.raises(Exception):u.perform(c,g,'test prompt',tmp_path,i,guard=lambda:None,confirm=fake_confirm)
    assert c.posts==posts and c.reads==reads and not (tmp_path/'receipt.json').exists()
    with pytest.raises(FileExistsError):u.perform(c,g,'test prompt',tmp_path,i,guard=lambda:None,confirm=fake_confirm)
    assert c.calls==1


def test_receipt_tamper(tmp_path):
    g=grant();i=prepare(tmp_path,g);c=Client(g,'test prompt',tmp_path);u.perform(c,g,'test prompt',tmp_path,i,guard=lambda:None,confirm=fake_confirm)
    p=tmp_path/'receipt.json';body=json.loads(p.read_text());body['turn']['user_message_id']='other';body=u.seal({k:v for k,v in body.items() if k!='sha256'});p.write_text(j.canonical(body),encoding='utf-8')
    with pytest.raises(j.Blocked,match='RECEIPT_IDENTITY'):u.saved_turn(tmp_path,i,g)


def test_actual_cwa_canonical_contract(tmp_path):
    pytest.importorskip('chatgpt_web_adapter');u.preflight.inspect_distribution()
    from chatgpt_web_adapter.direct_stream_reconciliation import confirmed_answer
    from chatgpt_web_adapter.response_integrity import canonical_turn_text
    g=grant();i=prepare(tmp_path,g);c=Client(g,'test prompt',tmp_path)
    t=u.perform(c,g,'test prompt',tmp_path,i,guard=lambda:None,confirm=confirmed_answer)
    anchor,text=u.latest_from_payload(c.payload,g.conversation_id,canonical_turn_text)
    assert text==t.response_text and anchor['parent_message_id']==t.assistant_message_id
    c.payload['mapping']['assistant']['message']['metadata']['finish_details']['type']='length'
    with pytest.raises(Exception):u.canonical_observation(c,c.identity,g,'test prompt',confirmed_answer)


def test_actual_child_without_intent_fails_closed(tmp_path):
    with pytest.raises(j.Blocked,match='CHILD_STOPPED'):u.run_child(['send','--root',str(tmp_path),'--request','absent'],15)


def test_mode_requires_exact_version(tmp_path):
    path=tmp_path/'auth.json';path.write_text('{}');s=u.settings(path);u.validate_settings(s)
    for change in ({'cwa_version':'0.4.1'},{'cwa_commit':'bad'},{'supervisor_file':'legacy'}):
        with pytest.raises(j.Blocked):u.validate_settings(dict(s,**change))


def integration(env,monkeypatch,*,interrupt=False):
    registry,pilots,request,api,responses=env;del request['transport']['supervisor_file'];monkeypatch.setattr(u,'check_settings',lambda v:u.validate_settings(v))
    p=a.make_plan(registry,request,api=api,latest=responses.__getitem__);assert p['scope']['mode']==u.MODE and 'supervisor_file' not in p['scope']['transport']
    out=a.submit(registry,p,p['plan_sha256'],api=api,latest=responses.__getitem__);root=Path(out['root']);wid=out['work_id'];api.allow_effects=True
    model=ModelFixture();model.anchors={cid:dict(pair[0]) for cid,pair in responses.items()};latest_text={cid:pair[1] for cid,pair in responses.items()}
    def latest(value,cid):return model.latest(cid),latest_text[cid]
    monkeypatch.setattr(u,'latest',latest)
    cls=a.ex.GhApi;original=cls.__init__
    def run(args,**kw):
        method=args[6];body=json.loads(kw['input']) if method=='POST' else None
        return SimpleNamespace(returncode=0,stdout=json.dumps(api(method,args[2],body)))
    monkeypatch.setattr(cls,'__init__',lambda self,repo,**kw:original(self,repo,run=kw.get('run',run)))
    monkeypatch.setattr(a.ex.time,'sleep',lambda _:None)
    calls=[];observed=[];last_payload={}
    def child(args,timeout,**kw):
        if args[0]=='_observe':
            assert args[2]==str(root);observed.append(args[4]);s,store,pending,g,ledger,intent=u.request_binding(root,args[4],active=False);path=u.record_path(store,g.request_id)
            reader=SimpleNamespace(_get_conversation_payload=lambda cid:last_payload[g.request_id]);u.observe(reader,g,u.render_prompt(pending.request),path,intent,confirm=fake_confirm);return
        assert args[:2]==['send','--root'];assert args[2]==str(root);calls.append(args[4]);s,store,pending,g,ledger,intent=u.request_binding(root,args[4],active=True);path=u.record_path(store,g.request_id)
        assert u.read_sealed(path/'intent.json')==intent
        prompt=u.render_prompt(pending.request);result=model.send_once(g,prompt);latest_text[g.conversation_id]=result.response_text
        c=Client(g,prompt,path,mode='read-timeout' if interrupt=='missing' and len(calls)==1 else 'ok',text=result.response_text,assistant=result.assistant_message_id,user=result.user_message_id)
        last_payload[g.request_id]=c.payload
        u.perform(c,g,prompt,path,intent,guard=lambda:u.request_binding(root,g.request_id,active=True),confirm=fake_confirm)
        if interrupt=='saved' and len(calls)==1:raise RuntimeError('simulated parent crash after child receipt')
    monkeypatch.setattr(u,'run_child',child)
    h.arm(registry,wid,out['session_sha256']);assert not calls and not api.writes
    # An admitted grant does not authorize the retired direct progression path.
    before=r.status(registry,wid);before_api=len(api.calls)
    def forbidden(*args,**kwargs):pytest.fail('legacy resume reached external adapter')
    with monkeypatch.context() as m:
        m.setattr(a.dev.native,'transport_for',forbidden)
        with pytest.raises(j.Blocked,match='USE_COMMON_HOST'):
            a.dev.main(['resume','--root',str(root),'--previous-owner-stopped'])
        with pytest.raises(j.Blocked,match='USE_COMMON_HOST'):
            a.dev.run(root,'resume',transport=None,latest=forbidden,api=forbidden)
    assert r.status(registry,wid)==before and len(api.calls)==before_api and not calls and not api.writes
    if interrupt:
        for _ in range(10):
            result=h.sweep(registry,steps=4)[0]
            if result['reason']=='host_blocked':break
        assert len(calls)==1 and not api.writes and r.status(registry,wid)['role_handoffs_unresolved']
        pending=h.tick(registry,wid);assert pending['reason']=='slice_recovery_required'
        if interrupt=='missing':
            with pytest.raises(j.Blocked,match='CONFIRM_PREVIOUS_OWNER_STOPPED'):u.observe_remote(registry,wid,pending['intent_sha256'])
            with pytest.raises(j.Blocked,match='EXACT_INTERRUPTED_SLICE'):u.observe_remote(registry,wid,'0'*64,previous_owner_stopped=True)
            with pytest.raises(j.Blocked,match='NATIVE_RECEIPT_MISSING_NO_REPLAY'):h.reconcile(registry,wid,pending['intent_sha256'],previous_owner_stopped=True)
            assert not observed and len(calls)==1
            out=u.observe_remote(registry,wid,pending['intent_sha256'],previous_owner_stopped=True);assert out['model_sends']==0 and len(observed)==1 and len(calls)==1
            with pytest.raises(j.Blocked,match='USE_LOCAL_RECONCILE'):u.observe_remote(registry,wid,pending['intent_sha256'],previous_owner_stopped=True)
        with monkeypatch.context() as m:
            m.setattr(u,'run_child',lambda *a,**k:pytest.fail('recovery launched a child'))
            h.reconcile(registry,wid,pending['intent_sha256'],previous_owner_stopped=True)
        assert len(calls)==1 and not api.writes
    for _ in range(30):
        result=h.tick(registry,wid,steps=8)
        if result['reason']!='bound_exhausted':break
    view=r.status(registry,wid)
    assert view['state']=='completed' and view['revoked'] and view['completion_id'] and len(calls)==len(set(calls))==4 and len(api.writes)==5
    assert len(list(root.glob('cwa-unified-*')))==4
    assert h.tick(registry,wid)['reason']=='completed'


def test_unified_admission_host_completion(env,monkeypatch):integration(env,monkeypatch)


def test_unified_offline_child_receipt_recovery(env,monkeypatch):integration(env,monkeypatch,interrupt='saved')


def test_unified_remote_read_recovery(env,monkeypatch):integration(env,monkeypatch,interrupt='missing')


def test_known_contract_conflict_blocks_observation(tmp_path):
    g=grant();i=prepare(tmp_path,g);c=Client(g,'test prompt',tmp_path,'wrong-return')
    with pytest.raises(j.Blocked):u.perform(c,g,'test prompt',tmp_path,i,guard=lambda:None,confirm=fake_confirm)
    assert (tmp_path/'conflict.json').is_file() and c.reads==1
    with pytest.raises(j.Blocked,match='TRANSPORT_CONFLICT'):u.observe(c,g,'test prompt',tmp_path,i,confirm=fake_confirm)
    assert c.calls==1 and c.reads==1

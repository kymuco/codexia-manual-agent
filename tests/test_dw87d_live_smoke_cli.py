"""Offline CLI wiring with native WorkStore and mocked Supervisor/GitHub."""
import json,time,sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import pytest
from tools import dw87d_live_smoke_cli_v1 as cli
from tools import dw87d_live_mixed_runtime_v1 as m
from test_dw87d_live_smoke import live,row,SRC

@pytest.fixture
def setup(tmp_path,monkeypatch):
    root=tmp_path/'new'; source=tmp_path/'old'; source.mkdir()
    messages={}; anchors={}; roles=[]; ids={}
    def chat(text):
        cid,pid=str(uuid4()),str(uuid4()); messages[cid]=SimpleNamespace(role='assistant',message_id=pid,finish_reason='stop',text=text)
        return cid,pid
    for k in ('worker','controller'):
        cid,pid=chat('Historical '+k); anchors[k]=dict(conversation_id=cid,parent_message_id=pid); roles.append(dict(conversation_id=cid,assistant_message_id=pid,response_sha256=cli.c.sha(messages[cid].text)))
    for k,marker in cli.MARKERS.items(): ids[k]=chat(marker)[0]
    reports=[row(0,cli.hist.RUNS['negative'],source=cli.hist.HEAD),row(1,cli.hist.RUNS['positive'],source=cli.hist.HEAD)]; metrics=cli.smoke.validate_pair(reports)
    h=dict(schema='codexia.dw87d.smoke-history.v1',work_id=cli.hist.WID,grant_digest=cli.hist.GRANT,source_head=cli.hist.HEAD,source_grant_revoked=True,execution_authorized=False,anchors=anchors,roles=roles,reports=reports,metrics=metrics,comparison_catalog=cli.smoke.comparison_catalog(metrics))
    h['basis_sha256']=cli.c.sha(cli.c.canonical(h)); monkeypatch.setattr(cli,'HISTORY_BASIS',h['basis_sha256'])
    settings=dict(auth_file=str(tmp_path/'auth.json'),supervisor_file=str(tmp_path/'supervisor.py'),supervisor_sha256=cli.SUP)
    calls=[]
    class Client:
        def get_messages(self,chat,**kw): calls.append(chat); return [messages[chat]]
    class History:
        def __init__(self,*a): pass
        def get(self): return Client()
    monkeypatch.setattr(cli.hist,'reconstruct',lambda _:h); monkeypatch.setattr(cli,'transport_settings',lambda _:settings); monkeypatch.setattr(cli.smoke,'remote_preflight',lambda:None); monkeypatch.setattr(cli.rt,'LazyHistory',History); monkeypatch.setattr(cli.rt,'check_live_settings',lambda _:None)
    def prepare(): return cli.prepare(root,source,ids,client_factory=History)
    return SimpleNamespace(root=root,source=source,ids=ids,h=h,messages=messages,calls=calls,prepare=prepare,client=Client(),settings=settings)

def test_prepare_no_grants_and_exact_scope(setup):
    x=setup; sess=x.prepare(); actual,store,scope,base,plan,p=cli.load(x.root)
    assert sess==actual and scope.digest==sess['program_digest'] and scope.max_model_sends==12
    assert len(x.calls)==6 and len(set(x.calls))==6
    assert not (x.root/'approval.json').exists() and not cli.build(actual,store,scope,base,plan,p).path.exists()
    cli.verify_start(sess); assert len(x.calls)==12
    assert len(base.value['comparisons'])==3 and scope.initial.effects.child_grants[0].worker_parent==x.h['anchors']['worker']['parent_message_id']
    with pytest.raises(Exception,match='ROOT_ALREADY_EXISTS'): x.prepare()

@pytest.mark.parametrize('kind',['collision','marker','historical','incomplete'])
def test_prepare_bad_anchors(setup,kind):
    x=setup
    if kind=='collision': x.ids['pre_controller']=x.ids['pre_worker']
    if kind=='marker': x.messages[x.ids['pre_worker']].text='other'
    if kind=='historical': x.messages[x.h['anchors']['worker']['conversation_id']].text='changed'
    if kind=='incomplete': x.messages[x.ids['post_controller']].finish_reason=None
    with pytest.raises(Exception): x.prepare()
    assert not x.root.exists()

def test_drift_before_start(setup):
    x=setup; sess=x.prepare(); x.messages[x.ids['post_worker']].message_id=str(uuid4())
    with pytest.raises(Exception,match='CHAT_ANCHORS_CHANGED'): cli.verify_start(sess)
    assert not (x.root/'approval.json').exists()

def test_session_scope_edit_with_rehashed_digest(setup):
    x=setup; sess=x.prepare(); sess['max_model_sends']=99; sess['session_digest']=cli.c.sha(cli.c.canonical({k:v for k,v in sess.items() if k!='session_digest'})); (x.root/'session.json').write_text(cli.c.canonical(sess),encoding='utf-8')
    with pytest.raises(Exception,match='SESSION_SCOPE_CHANGED'): cli.load(x.root)

def test_exact_approval_and_no_replay_after_rejection(setup,live,monkeypatch):
    x=setup; sess=x.prepare(); native=live.runtime(); live.controls.reject=True
    calls=[]
    class Supervisor:
        def __init__(self,**kw): self.request=kw['request']
        def send_once(self,g,prompt):
            g.verify_request(self.request); assert cli.render_prompt(self.request)==prompt; calls.append(g.request_id)
            role=next(b for b in cli.cont.Provider(cli.pre_material(x.h)[0],cli.pre_material(x.h)[1],'pre').roles if b.role_id==g.role_id)
            return native.pre_transports['pre'][role.binding_digest].send_once(g,prompt)
    monkeypatch.setattr(cli.supervisor,'SupervisorCognitionTransport',Supervisor)
    real_build=cli.build; monkeypatch.setattr(cli,'build',lambda *a,**kw:real_build(*a,apis=native.apis,**kw))
    monkeypatch.setattr(sys,'argv',['cli','start','--root',str(x.root)])
    monkeypatch.setattr('builtins.input',lambda _: 'wrong')
    with pytest.raises(Exception,match='EXACT_SESSION_APPROVAL_REQUIRED'): cli.main()
    assert not (x.root/'approval.json').exists() and not calls
    monkeypatch.setattr('builtins.input',lambda _: 'RUN '+sess['session_digest']); cli.main()
    out=json.loads((x.root/'mixed-stop.json').read_bytes()); assert out['reason']=='pre_not_approved_stop' and out['master_revoked'] and len(calls)==2 and not live.sends
    with pytest.raises(Exception,match='SESSION_ALREADY_APPROVED_NO_REPLAY'): cli.main()
    assert len(calls)==2

def test_cli_full_native_wiring(setup,live,monkeypatch):
    x=setup; sess=x.prepare(); native=live.runtime(); actual,store,scope,base,plan,p=cli.load(x.root)
    calls=[]; pr=cli.cont.Provider(base,plan,'pre'); digests={b.role_id:b.binding_digest for b in pr.roles}
    class Supervisor:
        def __init__(self,**kw): self.request=kw['request']
        def send_once(self,g,prompt):
            g.verify_request(self.request); assert cli.render_prompt(self.request)==prompt; calls.append(g.request_id)
            if g.role_id in digests:
                if g.conversation_id in {x.ids['pre_worker'],x.ids['pre_controller']}: t=native.pre_transports['pre'][digests[g.role_id]]
                else: t=native.post_transports[digests[g.role_id]]
            else: t=native.effect_transports[g.role_id]
            return t.send_once(g,prompt)
    monkeypatch.setattr(cli.supervisor,'SupervisorCognitionTransport',Supervisor)
    r=cli.build(actual,store,scope,base,plan,p,apis=native.apis); r.admit(scope.digest); out=r.run()
    assert out['reason']=='post_review_approved_stop',out.get('error') or out['results'].get('effect_reason')
    assert len(calls)==12 and len(set(calls))==12 and cli.acceptance(out)
    assert live.final[0]['evidence']['source']['bridge']==out['results']['effect_evidence']
    cli.export(x.root,out); cli.export(x.root,out); assert r.run()==out and len(calls)==12

@pytest.mark.parametrize('kind',['historical_run','nonzero_mae'])
def test_not_accepted_even_with_positive_review(kind):
    runs=[456,457]; offset=0
    if kind=='historical_run': runs[0]=cli.hist.RUNS['negative']
    if kind=='nonzero_mae': offset=1
    reports=[row(0,runs[0]),row(1,runs[1],offset=offset)]
    out={'reason':'post_review_approved_stop','error':None,'results':{'effect_evidence':{'reports':reports,'metrics':cli.smoke.validate_pair(reports)}}}
    assert not cli.acceptance(out)

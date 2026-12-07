import json
import time
from uuid import uuid4
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from codexia_manual_agent.role_core import project_role_runs, project_cognition_handoffs
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn, PORT_ID
from tools import dw92a_native_cognition_v1 as n, dw92a_iterative_work_v1 as p, dw92a_fixture_host_v1 as f, dw89_program_v1 as j, dw84_host_composition_v1 as h

class Transport:
    def __init__(self):
        self.anchors={k:dict(conversation_id=k,parent_message_id='ready-'+k,response_sha256=p.sha('ready')) for k in ('worker','controller')};self.calls=[];self.fail=False;self.wrong=False
    def latest(self,chat):return dict(self.anchors[chat])
    def send_once(self,g,prompt):
        assert g.parent_message_id==self.anchors[g.conversation_id]['parent_message_id']
        c=json.loads(prompt)['context'];value=json.loads(c)
        result=j.strict(f.decision(c));del result['context_sha256'];result['response_binding']='0'*64 if self.wrong else value['response_binding']
        self.calls.append((g,prompt))
        if self.fail:raise TimeoutError('unknown')
        text=j.canonical(result);mid=str(uuid4());self.anchors[g.conversation_id]=dict(conversation_id=g.conversation_id,parent_message_id=mid,response_sha256=p.sha(text))
        return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),mid,g.prompt_sha256,p.sha(text),text,'stop')

def make(tmp,kind='research',budget=None,**kwargs):
    s=SqliteWorkStore(tmp/'work.sqlite');v=p.Provider(p.FixtureProfile(kind,'native-smoke-v1'));wid=h.ComposedWorkHost(store=s,selector=v.selector,plugin_service=v).start(objective=v.profile.objective,source_id='native')['work']['work_id'];t=Transport()
    scope=dict(mode='fixture-transport',anchors=json.loads(j.canonical(t.anchors)),transport={},reasoning_effort='medium');now=int(time.time());cfg=n.config_for(s,v,wid,scope,budget=budget or j.Budget(8,4,4,2,0),created=now,expires=now+600)
    return n.NativeHost.admit_native(s,v,wid,cfg,approved_digest=j.digest(cfg),scope=scope,transport=t,latest=t.latest,**kwargs),t

def reopen(a,t,**kwargs):
    s=SqliteWorkStore(a.store.path);v=p.Provider(a.provider.profile);return n.NativeHost(s,v,a.wid,j.Journal(a.journal.path,a.journal.config),scope=a.scope,transport=t,latest=t.latest,**kwargs)

def finish(a,t):
    for _ in range(3):
        out=a.drive(max_steps=64)
        if out['reason']!='bound_exhausted':break
    assert out['reason']=='yielded',out
    ev=a.store.events(a.wid);assert a.store.snapshot(a.wid).state is WorkState.COMPLETED and project_work_completion(ev)
    assert len(project_role_runs(ev))==8 and len(project_capability_needs(ev))==4
    assert len(project_cognition_handoffs(ev))==8 and all(x.port_id==PORT_ID for x in project_cognition_handoffs(ev))
    assert len(t.calls)==8 and all(g.work_id==a.wid for g,_ in t.calls)
    assert len(list(a.store.path.parent.glob('work.sqlite.dw8-*.sqlite3')))==8
    assert a.journal.usage()==dict(sends=8,dispatches=4,steps=4,cycles=2,repairs=0)

@pytest.mark.parametrize('kind',['research','development'])
def test_native_two_cycles(tmp_path,kind):
    a,t=make(tmp_path,kind);assert a.drive(max_steps=10)['reason']=='bound_exhausted';finish(reopen(a,t),t)

def test_native_receipt_recovery(tmp_path):
    def crash():raise RuntimeError('after receipt')
    a,t=make(tmp_path,after_native_receipt=crash)
    with pytest.raises(Exception):a.drive(max_steps=64)
    before=a.journal.events();assert len(t.calls)==1
    b=reopen(a,t);assert b.recover() and b.journal.events()==before and len(t.calls)==1
    finish(b,t)

def test_native_unknown_no_replay(tmp_path):
    a,t=make(tmp_path);t.fail=True
    with pytest.raises(Exception):a.drive(max_steps=64)
    before=a.store.events(a.wid);b=reopen(a,t);t.fail=False
    with pytest.raises(j.Blocked,match='NATIVE_RECEIPT_MISSING_NO_REPLAY'):b.drive(max_steps=64)
    assert len(t.calls)==1 and b.store.events(b.wid)==before

def test_wrong_response_binding_no_effect(tmp_path):
    a,t=make(tmp_path);t.wrong=True
    with pytest.raises(j.Blocked,match='ROLE_RESPONSE_BINDING'):a.drive(max_steps=64)
    assert len(t.calls)==1 and not project_capability_needs(a.store.events(a.wid)) and not project_work_completion(a.store.events(a.wid))

def test_changed_anchor_no_send(tmp_path):
    a,t=make(tmp_path);t.anchors['worker']['parent_message_id']='changed'
    with pytest.raises(j.Blocked,match='NATIVE_ANCHOR_CHANGED'):a.drive(max_steps=64)
    assert not t.calls and a.journal.usage()['sends']==0

def test_budget_and_revoke(tmp_path):
    a,t=make(tmp_path,budget=j.Budget(1,4,4,2,0));assert a.drive(max_steps=64)['reason']=='authority_required';assert len(t.calls)==1
    a.revoke();assert reopen(a,t).drive(max_steps=64)['reason']=='authority_inactive';assert len(t.calls)==1

def test_cli_requires_approval_then_completes(tmp_path):
    from tools import dw92a_native_smoke_cli_v1 as cli
    root=tmp_path/'session';t=Transport();scope=dict(mode='fixture-transport',anchors=json.loads(j.canonical(t.anchors)),transport={},reasoning_effort='medium')
    s=cli.create(root,'research',scope);assert cli.status(root)['grant_admitted'] is False
    with pytest.raises(j.Blocked,match='EXACT_NEW_SESSION_APPROVAL_REQUIRED'):cli.run(root,'start',transport=t,latest=t.latest,approved='wrong')
    assert not t.calls
    out=cli.run(root,'start',transport=t,latest=t.latest,approved=s['session_sha256']);assert out['state']=='completed' and out['completion_id'] and out['revoked'] and len(t.calls)==8
    out=cli.run(root,'resume',transport=t,latest=t.latest);assert out['state']=='completed' and len(t.calls)==8

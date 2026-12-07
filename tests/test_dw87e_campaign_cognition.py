import json
from pathlib import Path
from uuid import uuid4
import pytest
from tools import dw87e_campaign_cognition_v1 as m
from tools import dw87e_campaign_runtime_v1 as e
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87b_program_cognition_host_v1 as n
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
from test_dw87e_campaign_runtime import API

class Transport:
    def __init__(self, *, reject=None, invalid=False, lost=False, unsafe=False):
        self.sends=[]; self.reject=reject; self.invalid=invalid; self.lost=lost; self.unsafe=unsafe
    def send_once(self,g,prompt):
        self.sends.append(g)
        if self.lost: raise TimeoutError('uncertain send')
        v=json.loads(json.loads(prompt)['context']); slot=v['request']['slot']
        if 'worker_sha256' in v:
            response=dict(request_sha256=v['request_sha256'],worker_sha256=v['worker_sha256'],decision='reject' if self.reject==slot else 'approve',rationale='synthetic review')
        else:
            decision='magnitude' if slot=='select' else 'continue' if 'continue' in v['allowed_decisions'] else 'stop'
            if self.unsafe and slot=='diagnostic': decision='continue'
            response=dict(request_sha256=v['request_sha256'],decision=decision,assessment=v['assessment'],rationale='synthetic rationale',limitations='synthetic limitations',next_hypothesis='synthetic next hypothesis')
        raw='{}' if self.invalid else n.canonical(response)
        return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),str(uuid4()),n.sha(prompt),n.sha(raw),raw,'stop')

@pytest.fixture
def env(tmp_path,monkeypatch):
    monkeypatch.setattr(e,'verify_profile',lambda _:e.PROFILE_SHA)
    monkeypatch.setattr(c,'basis',lambda *a:dict(basis_sha256=e.BASIS_SHA))
    grant=e.new_grant(tmp_path/'campaign'); store=m.SqliteWorkStore(tmp_path/'work.sqlite3')
    work=m.Work.create(objective=m.OBJECTIVE,ingress=m.WorkIngressBinding.create(source_namespace='standalone.api',source_id='ar-diag:'+grant.digest,payload_digest=n.sha(m.OBJECTIVE))); store.create(work)
    anchors={k:dict(conversation_id=str(uuid4()),parent_message_id=str(uuid4()),response_sha256=n.sha(k)) for k in m.MARKERS}
    scope=m.make_scope(store,work.work_id,grant,anchors)
    return grant,store,scope,anchors

def run(env,api,t):
    grant,store,scope,_=env; port=m.NativeReviewPort(store,scope,grant,t)
    stop=m.run_campaign(grant,api,port,research_stop='r.json',mixed_stop='m.json',approved_digest=grant.digest)
    return stop,port

def test_positive_native(env):
    t=Transport(); api=API(); stop,port=run(env,api,t)
    assert stop['reason']=='policy_reviewed',stop
    assert len(t.sends)==6 and len(api.posts)==2
    assert port.authority.status()['revoked'] and e.status(env[0].root)['state']=='revoked'
    for k in m.SLOTS:
        v=c.load_json(Path(env[0].root)/(k+'-native-review.json'))
        assert v['receipt_sha256']==c.digest({a:b for a,b in v.items() if a!='receipt_sha256'}) and len(v['receipts'])==2
        assert all(x['turn']['finish_reason']=='stop' for x in v['receipts'])
    with pytest.raises(FileExistsError): run(env,api,t)
    assert len(t.sends)==6 and len(api.posts)==2

def test_negative_native(env):
    t=Transport(); api=API(negative=True); stop,port=run(env,api,t)
    assert stop['reason']=='diagnostic_gate_closed',stop
    assert len(t.sends)==4 and len(api.posts)==1 and port.authority.status()['revoked']

def test_reject_selection(env):
    t=Transport(reject='select'); api=API(); stop,port=run(env,api,t)
    assert stop['reason']=='selection_stopped' and len(t.sends)==2 and not api.posts

def test_reject_diagnostic(env):
    t=Transport(reject='diagnostic'); api=API(); stop,port=run(env,api,t)
    assert stop['reason']=='diagnostic_review_stopped' and len(t.sends)==4 and len(api.posts)==1

def test_unsafe_decision(env):
    t=Transport(unsafe=True); api=API(negative=True); stop,port=run(env,api,t)
    assert stop['reason'].startswith('blocked:') and len(t.sends)==3 and len(api.posts)==1 and port.authority.status()['revoked']

@pytest.mark.parametrize('kwargs',[dict(invalid=True),dict(lost=True)])
def test_bad_turn(env,kwargs):
    t=Transport(**kwargs); api=API(); stop,port=run(env,api,t)
    assert stop['reason'].startswith('blocked:') and len(t.sends)==1 and not api.posts and port.authority.status()['revoked']

def test_no_campaign_intent(env):
    g,s,sc,_=env; p=m.NativeReviewPort(s,sc,g,Transport())
    with pytest.raises(c.ContractError): p.review(dict(slot='select',grant_sha256=g.digest,campaign_id=g.campaign_id,context={}))
    assert p.authority is None

def test_wrong_intent(env):
    g,s,sc,_=env; p=m.NativeReviewPort(s,sc,g,Transport()); j=e.Journal(g,g.digest)
    r=dict(slot='select',grant_sha256=g.digest,campaign_id=g.campaign_id,context={'x':1}); j.event('review_intent',dict(request=r,request_sha256=c.digest(r)))
    with pytest.raises(c.ContractError,match='REVIEW_INTENT_NOT_CURRENT'): p.review(dict(r,context={'x':2}))
    assert p.authority is None

def test_duplicate_chats(env):
    g,s,sc,a=env; a['select_controller']=a['select_worker']
    with pytest.raises(c.ContractError,match='CHAT_COLLISION'): m.make_scope(s,sc.parent_id,g,a)

def test_no_calibration_rule(env):
    g,*_=env; r=dict(slot='diagnostic',grant_sha256=g.digest,campaign_id=g.campaign_id,context={'result':{'result':'no_calibration_rule'}})
    assert m.allowed(r)==(['stop'],'no_calibration_rule')

def test_prior_context(env):
    class T(Transport):
        def send_once(self,g,prompt):
            v=json.loads(json.loads(prompt)['context']); k=v['request']['slot']; assert [x['slot'] for x in v['history']]==list(m.SLOTS[:m.SLOTS.index(k)])
            for h in v['history']: assert h['receipt_sha256'] and h['proposal'] and h['review']
            return super().send_once(g,prompt)
    s,p=run(env,API(),T()); assert s['reason']=='policy_reviewed',s

def test_prior_review_tampering_blocks_next_send(env):
    g,*_=env
    class BadAPI(API):
        def dispatch_once(self,inputs):
            p=Path(g.root)/'select-native-review.json'; v=c.load_json(p); v['proposal']['rationale']='tampered'; p.write_bytes(c.canonical(v))
            return super().dispatch_once(inputs)
    t=Transport(); api=BadAPI(); s,p=run(env,api,t)
    assert s['reason']=='blocked:PRIOR_REVIEW_CHANGED' and len(t.sends)==2 and len(api.posts)==1 and p.authority.status()['revoked']

def test_prepare_and_load(tmp_path,monkeypatch):
    from types import SimpleNamespace
    root=tmp_path/'session'; old=tmp_path/'old'; old.mkdir(); research=old/'r.json'; mixed=old/'m.json'; research.touch(); mixed.touch()
    monkeypatch.setattr(c,'basis',lambda *a:dict(basis_sha256=e.BASIS_SHA)); monkeypatch.setattr(e,'verify_profile',lambda _:e.PROFILE_SHA); monkeypatch.setattr(m.rt,'check_live_settings',lambda _:None)
    settings=dict(auth_file=str(tmp_path/'auth.json'),supervisor_file=str(tmp_path/'super.py'),supervisor_sha256=m.live.SUP)
    ids={k:str(uuid4()) for k in m.MARKERS}; messages={v:SimpleNamespace(role='assistant',finish_reason='stop',text=m.MARKERS[k],message_id=str(uuid4())) for k,v in ids.items()}
    class Client:
        def get_messages(self,chat,**kw): return [messages[chat]]
    value=m.prepare(root,research,mixed,settings,ids,object(),Client()); v,g,store,scope=m.load(root); assert v==value and scope.digest==v['program_sha256']
    assert not Path(g.root).exists() and not n.ProgramAuthority.ledger_path(store,scope.parent_id).exists()
    m.prestart(v,g,store,object(),Client()); messages[ids['select_worker']].message_id=str(uuid4())
    with pytest.raises(c.ContractError,match='ANCHORS_CHANGED'): m.prestart(v,g,store,object(),Client())

def test_existing_live_transport_composition(env,monkeypatch):
    from types import SimpleNamespace
    grant,store,scope,_=env; t=Transport(); checked=[]
    class Supervisor:
        def __init__(self,**kw): checked.append(kw['request'].request_id)
        def send_once(self,g,prompt): return t.send_once(g,prompt)
    monkeypatch.setattr(m.live.supervisor,'SupervisorCognitionTransport',Supervisor); monkeypatch.setattr(m.rt,'check_live_settings',lambda _:None)
    real_adapter=m.live.LiveTransport(store,dict(supervisor_file='stub',auth_file='stub'),SimpleNamespace(get=lambda:object()))
    stop,port=run(env,API(),real_adapter)
    assert stop['reason']=='policy_reviewed',stop
    assert len(checked)==len(t.sends)==6 and len(set(checked))==6

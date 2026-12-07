"""Offline tests; exact accepted archive test uses explicit operator-provided path."""
import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import pytest
from tools import dw88_protocol_revision_v1 as g
from tools import dw88_revision_planning_v1 as m
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87b_program_cognition_host_v1 as n
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn

@pytest.fixture(scope='session')
def accepted():
    path=Path(os.environ['DW88_ACCEPTED_EVIDENCE'])
    return path,g.request(g.evidence(path,Path(__file__).parent/'fixtures/dw88_revision/rejected-stop.json'))

def proposal(req):
    def schedule(modes,lengths): return [dict(mode=k,samples=v) for k,v in zip(modes,lengths,strict=True)]
    return dict(request_sha256=c.digest(req),decision='propose',hypothesis='Frozen selector follows target entry and exit after settling',rationale='Counterbalance the mode order',limitations='Synthetic, three seeds',schedules=[schedule(['clean','target-0.8','input-0.8','clean'],[1024]*4),schedule(['clean','input-0.8','target-0.8','clean'],[768,1280,1280,768])])

def test_actual_evidence(accepted):
    _,r=accepted; b=r['basis']['accepted']; assert b['diagnostic_result']['result']=='diagnostic_pass' and b['policy_result']['result']=='policy_pass' and len(b['reviews'])==3
    assert r['bounds']['max_model_steps']==49152

def test_compilation(accepted):
    _,r=accepted; p=proposal(r); v=g.compile_protocol(r,p); assert v['model_steps']==49152 and v['selector']['thresholds']==r['basis']['accepted']['diagnostic_result']['calibration']['thresholds']
    assert v['protocol_sha256']==c.digest({k:x for k,x in v.items() if k!='protocol_sha256'}) and v['seeds']==[409,410,411]
    assert v['execution_authorized'] is False and v['holdout'] is False and v['tdnr02b'] is False
    assert v['schedules'][1][1]==dict(mode='input-0.8',start=768,end=2048,steady_start=960)
    p['schedules'][0][0]['samples']=768;p['schedules'][0][1]['samples']=1280
    assert g.compile_protocol(r,p)['protocol_sha256']!=v['protocol_sha256']

@pytest.mark.parametrize('fault',['bool','negative','short','unaligned','sum','repeat','unknown','same_order','no_target_exit','bad_start','missing_direction','extra_field','extra_plan','digest','stop_nonempty'])
def test_reject(accepted,fault):
    _,r=accepted;p=proposal(r);s=p['schedules'];x=s[0][0]
    if fault=='bool': x['samples']=True
    elif fault=='negative': x['samples']=-1024
    elif fault=='short': x['samples']=256
    elif fault=='unaligned': x['samples']=1025
    elif fault=='sum': x['samples']=1088
    elif fault=='repeat': s[0][1]['mode']='clean'
    elif fault=='unknown': x['mode']='mixed'
    elif fault=='same_order': s[1]=copy.deepcopy(s[0])
    elif fault=='no_target_exit': s[0]=[dict(mode=k,samples=1024) for k in ['clean','input-0.8','clean','target-0.8']]
    elif fault=='bad_start': x['mode']='input-0.8'
    elif fault=='missing_direction': s[1]=[dict(mode=k,samples=1024) for k in ['clean','target-0.8','clean','input-0.8']]
    elif fault=='extra_field': x['shell']='run'
    elif fault=='extra_plan': p['execution_authorized']=True
    elif fault=='digest': p['request_sha256']='0'*64
    elif fault=='stop_nonempty': p['decision']='stop'
    with pytest.raises(c.ContractError): g.compile_protocol(r,p)

def test_stop(accepted):
    _,r=accepted;p=proposal(r);p.update(decision='stop',schedules=[]);assert g.compile_protocol(r,p) is None

def test_bad_evidence(tmp_path):
    p=tmp_path/'archive.zip';p.write_bytes(b'bad')
    with pytest.raises(c.ContractError,match='ACCEPTED_ARCHIVE_CHANGED'): g.evidence(p,p)

class Transport:
    def __init__(self,mode='approve'): self.mode=mode;self.sends=[]
    def send_once(self,grant,prompt):
        self.sends.append(grant); context=json.loads(json.loads(prompt)['context']); req=context['request']
        if 'worker_sha256' not in context:
            v=proposal(req)
            if self.mode=='stop': v.update(decision='stop',schedules=[])
            if self.mode=='invalid': v['schedules'][0][0]['samples']=1
            if self.mode=='lost': raise TimeoutError('lost')
        else:
            v=dict(request_sha256=context['request_sha256'],worker_sha256=context['worker_sha256'],protocol_sha256=context['protocol_sha256'],decision='reject' if self.mode=='reject' else 'approve',rationale='test review')
            if self.mode=='wrong_digest':v['protocol_sha256']='0'*64
        raw=n.canonical(v); return VerifiedTurn(grant.conversation_id,grant.parent_message_id,str(uuid4()),str(uuid4()),n.sha(prompt),n.sha(raw),raw,'stop')

@pytest.fixture
def session(tmp_path,accepted,monkeypatch):
    path,req=accepted; monkeypatch.setattr(m.rt,'check_live_settings',lambda _:None)
    # Verify actual archive once per test session; speed up repeated prepare/load in test only.
    monkeypatch.setattr(g,'evidence',lambda *_:req['basis'])
    ids={k:str(uuid4()) for k in m.MARKERS}; messages={ids[k]:SimpleNamespace(role='assistant',finish_reason='stop',text=v,message_id=str(uuid4())) for k,v in m.MARKERS.items()}
    class Client:
        def get_messages(self,chat,**kw): return [messages[chat]]
    settings=dict(auth_file='stub',supervisor_file='stub',supervisor_sha256=m.live.SUP)
    root=tmp_path/'session';v=m.prepare(root,path,Path(__file__).parent/'fixtures/dw88_revision/rejected-stop.json',settings,ids,Client());v2,r,store,sc=m.load(root);assert v2==v and r==req;m.prestart(v,store,Client());return v,r,store,sc,Client(),messages

@pytest.mark.parametrize('mode,reason,sends',[('approve','reviewed_protocol',2),('reject','review_rejected',2),('stop','reviewed_stop',2),('invalid','blocked',1),('lost','blocked',1),('wrong_digest','blocked',2)])
def test_native(session,mode,reason,sends):
    v,r,store,sc,*_=session;t=Transport(mode);stop=m.run(v,r,store,sc,t,v['session_sha256']);assert stop['reason']==reason,stop;assert len(t.sends)==sends and stop['native']['revoked'] and stop['execution_authorized'] is False
    assert stop['max_dispatches']==0 and stop['stop_sha256']==c.digest({k:x for k,x in stop.items() if k!='stop_sha256'})
    if reason=='reviewed_protocol': assert len(stop['result']['receipts'])==2 and stop['result']['admitted_for_execution'] is False
    with pytest.raises(FileExistsError):m.run(v,r,store,sc,t,v['session_sha256'])
    assert len(t.sends)==sends

def test_wrong_approval(session):
    v,r,store,sc,*_=session;t=Transport()
    with pytest.raises(c.ContractError,match='EXACT_SESSION_APPROVAL'):m.run(v,r,store,sc,t,'bad')
    assert not t.sends and not (Path(v['root'])/'approval.json').exists()

def test_changed_anchor(session):
    v,r,store,sc,client,msg=session;next(iter(msg.values())).message_id=str(uuid4())
    with pytest.raises(c.ContractError,match='ANCHORS_CHANGED'):m.prestart(v,store,client)

def test_anchor_collision(session):
    v,r,store,sc,*_=session;aa=copy.deepcopy(v['anchors']);aa['controller']=aa['worker']
    with pytest.raises(c.ContractError,match='ANCHORS'): m.scope(store,v['parent'],r,aa,v['expires_unix'])

def test_evidence_change_between_turns(session,monkeypatch):
    v,r,store,sc,*_=session;original=g.read_pinned; changed=False
    def guard(path,prior):
        if changed: raise c.ContractError('ACCEPTED_ARCHIVE_CHANGED')
        return original(path,prior)
    monkeypatch.setattr(g,'read_pinned',guard)
    class T(Transport):
        def send_once(self,grant,prompt):
            nonlocal changed
            result=super().send_once(grant,prompt);changed=True;return result
    t=T();stop=m.run(v,r,store,sc,t,v['session_sha256']);assert stop['reason']=='blocked' and len(t.sends)==1 and stop['native']['revoked']

def test_existing_live_adapter(session,monkeypatch):
    v,r,store,sc,*_=session;t=Transport();calls=[]
    class Supervisor:
        def __init__(self,**kw): calls.append(kw['request'].request_id)
        def send_once(self,g,prompt): return t.send_once(g,prompt)
    monkeypatch.setattr(m.live.supervisor,'SupervisorCognitionTransport',Supervisor)
    real=m.live.LiveTransport(store,v['settings'],SimpleNamespace(get=lambda:object()))
    stop=m.run(v,r,store,sc,real,v['session_sha256']);assert stop['reason']=='reviewed_protocol' and len(set(calls))==2

def test_status_scope_survives_missing_original_archive(session,monkeypatch):
    v,r,store,sc,*_=session
    def fail(*_): raise c.ContractError('EVIDENCE_LOST')
    monkeypatch.setattr(g,'evidence',fail)
    with pytest.raises(c.ContractError,match='EVIDENCE_LOST'): m.load(v['root'])
    v2,r2,_,sc2=m.load(v['root'],verify_evidence=False);assert v2==v and r2==r and sc2==sc

def test_fake_basis_rejected(accepted):
    _,r=accepted;b=copy.deepcopy(r['basis']);b['rejected']['reason']='reviewed_protocol';b['rejected']['stop_sha256']=c.digest({k:v for k,v in b['rejected'].items() if k!='stop_sha256'})
    with pytest.raises(c.ContractError,match='REJECTED_STOP_CHANGED'):g.request(b)

def test_exact_rejected_protocol(accepted):
    _,r=accepted; s=r['basis']['rejected']; assert s['reason']=='review_rejected' and s['native']['revoked']; assert s['result']['review']['decision']=='reject'
    p=dict(s['result']['proposal'],request_sha256=c.digest(r)); q=g.compile_protocol(r,p)
    assert q['schedules']==s['result']['compiled_protocol']['schedules'] and q['protocol_sha256']!=s['result']['compiled_protocol']['protocol_sha256']
    assert q['rejected_stop_sha256']==g.REJECTED and q['semantics']['accounting']['steps']==49152 and q['semantics']['accounting']['extra_model_steps']==0
    assert q['execution_authorized'] is False and q['semantics']['implementation_review_required'] is True

def test_semantics_cannot_be_modified(accepted):
    _,r=accepted;r=copy.deepcopy(r);r['semantics']['accounting']['steps']=73728
    with pytest.raises(c.ContractError,match='REVISION_REQUEST_CHANGED'):g.compile_protocol(r,proposal(r))

def test_prior_change(tmp_path,accepted):
    _,r=accepted;s=copy.deepcopy(r['basis']['rejected']);s['native']['revoked']=False;p=tmp_path/'prior.json';p.write_text(json.dumps(s))
    with pytest.raises(c.ContractError,match='REJECTED_STOP_CHANGED'):g.rejected(p)

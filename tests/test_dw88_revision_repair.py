import copy,json,os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import pytest
from tools import dw88_revision_repair_v1 as m
from tools import dw88_protocol_revision_v1 as g
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87b_program_cognition_host_v1 as n
@pytest.fixture(scope='module')
def basis():
    req=g.request(g.evidence(Path(os.environ['DW88_ACCEPTED_EVIDENCE']),Path(__file__).parent/'fixtures/dw88_revision/rejected-stop.json'))
    assert c.digest(req)==m.REQUEST
    p=copy.deepcopy(req['basis']['rejected']['result']['proposal']);p['request_sha256']=m.REQUEST;p['rationale']=m.OLD+' '+('x'*1545)
    assert len(p['rationale'])==1619
    return req,p
@pytest.fixture
def material(basis,monkeypatch):
    req,p=basis;raw=n.canonical(p);monkeypatch.setattr(m,'RAW',n.sha(raw));return m.repair(req,raw)
def test_exact_change(material,basis):
    req,p=basis;q=material['proposal'];assert len(q['rationale'])==1599
    assert all(q[k]==p[k] for k in p if k!='rationale')
    assert material['compiled_protocol']['model_steps']==49152 and not material['compiled_protocol']['execution_authorized']
def test_changed_raw(material):
    with pytest.raises(c.ContractError,match='EXACT_HISTORICAL_RESPONSE'):m.repair(material['request'],material['original_response_text']+' ')
def test_bad_site(basis,monkeypatch):
    req,p=basis;p=dict(p,rationale='x'*1619);raw=n.canonical(p);monkeypatch.setattr(m,'RAW',n.sha(raw))
    with pytest.raises(c.ContractError,match='EXACT_REPAIR_SITE'):m.repair(req,raw)
@pytest.fixture
def session(tmp_path,material,monkeypatch):
    prior=tmp_path/'prior';prior.mkdir();chat=str(uuid4());msg=str(uuid4());marker=m.m.MARKERS['controller'];anchor=dict(conversation_id=chat,parent_message_id=msg,response_sha256=n.sha(marker));s=dict(anchors=dict(controller=anchor),settings=dict(auth_file='stub',supervisor_file='stub',supervisor_sha256=m.live.SUP));monkeypatch.setattr(m,'source',lambda _: (s,material));monkeypatch.setattr(m.rt,'check_live_settings',lambda _:None)
    class Client:
        def get_messages(self,*a,**kw):return [SimpleNamespace(role='assistant',finish_reason='stop',message_id=msg,text=marker)]
    root=tmp_path/'new';v=m.prepare(root,prior,Client());v2,x,store,sc=m.load(root);assert v==v2;m.prestart(v,store,Client());return v,x,store,sc
@pytest.mark.parametrize('mode,reason',[('approve','reviewed_protocol'),('reject','review_rejected'),('wrong','blocked'),('lost','blocked')])
def test_native(session,mode,reason):
    v,x,store,sc=session
    class T:
        sends=0
        def send_once(self,grant,prompt):
            self.sends+=1
            if mode=='lost':raise TimeoutError('lost')
            ctx=json.loads(json.loads(prompt)['context']);assert ctx==x
            out=dict(repair_sha256=x['repair_sha256'],protocol_sha256=x['compiled_protocol']['protocol_sha256'],decision='reject' if mode=='reject' else 'approve',rationale='test review')
            if mode=='wrong':out['repair_sha256']='0'*64
            raw=n.canonical(out);return m.m.VerifiedTurn(grant.conversation_id,grant.parent_message_id,str(uuid4()),str(uuid4()),n.sha(prompt),n.sha(raw),raw,'stop')
    t=T();stop=m.run(v,x,store,sc,t,v['session_sha256']);assert stop['reason']==reason,stop;assert t.sends==1 and stop['native']['revoked'] and not stop['execution_authorized'];assert stop['native']['send_admissions']==1
    if mode=='approve':assert stop['result']['receipt']['turn']['response_sha256']
    with pytest.raises(FileExistsError):m.run(v,x,store,sc,t,v['session_sha256'])
    assert t.sends==1
def test_wrong_approval(session):
    v,x,store,sc=session
    with pytest.raises(c.ContractError,match='EXACT_SESSION_APPROVAL'):m.run(v,x,store,sc,None,'bad')

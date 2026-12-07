from uuid import uuid4
import pytest
from tools import dw86_synthesis_live_v1 as b, dw86_research_synthesis_v1 as s, dw85_standalone_driver_v1 as rt
from tools.dw86_research_evidence_v1 import sha, EvidenceError
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn, SingleTurnCognitionAuthority
from codexia_manual_agent.role_core import CognitionTransportPortError
from test_dw86_research_synthesis import scope, validated, proposal, wrap, review
from test_dw86_tdnr02a_evidence import evidence

@pytest.fixture
def session(tmp_path,monkeypatch,scope):
    provider=s.SynthesisProvider(scope)
    monkeypatch.setattr(b,'EVIDENCE',scope.value['evidence_sha256']);monkeypatch.setattr(b,'PACK',provider.pack.binding_digest);monkeypatch.setattr(b,'MATERIAL',sha(scope.material_json.encode()))
    monkeypatch.setattr(b,'source_material',lambda *args:(provider,{}))
    source=tmp_path/'source';source.mkdir();evidence_file=tmp_path/'evidence.json';evidence_file.write_text('{}');root=tmp_path/'new'
    sess=b.prepare(root,source,evidence_file);rt.write_new(root/'approval.json',dict(session_digest=sess['session_digest']))
    return root,sess,provider

def setup_factory(scope,sends,lost=False):
    w=wrap(proposal(scope)); c=review(scope,w)
    class Fake:
        def send_once(self,g,prompt):
            sends.append(g.role_id)
            if lost:raise RuntimeError('LOST')
            raw=w if g.role_id==s.WORKER else c
            return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),str(uuid4()),sha(prompt.encode()),sha(raw.encode()),raw,'stop')
    return lambda *args:Fake()

def test_live_driver(session,scope):
    root,sess,provider=session;sends=[];_,store,_=b.load(root);factory=setup_factory(scope,sends)
    result=b.drive(root,sess,store,provider,factory=factory);ev=store.events(sess['work_id']);assert sends==[s.WORKER,s.CONTROLLER] and result['result']['review_approved'];assert len(result['receipts'])==2
    _,store,_=b.load(root);assert b.drive(root,sess,store,provider,factory=factory,recover=True)==result;assert store.events(sess['work_id'])==ev and len(sends)==2

def test_ambiguous_no_replay(session,scope):
    root,sess,provider=session;sends=[];_,store,_=b.load(root)
    with pytest.raises(CognitionTransportPortError):b.drive(root,sess,store,provider,factory=setup_factory(scope,sends,True))
    ev=store.events(sess['work_id'])
    with pytest.raises(EvidenceError,match='RECOVERY_REQUIRED'):b.drive(root,sess,store,provider,factory=setup_factory(scope,sends))
    with pytest.raises(EvidenceError,match='RECOVERY_RECEIPT_MISSING'):b.drive(root,sess,store,provider,factory=setup_factory(scope,sends),recover=True)
    assert len(sends)==1 and store.events(sess['work_id'])==ev

def test_revoked(session,scope):
    root,sess,provider=session;sends=[];_,store,_=b.load(root);rt.write_new(root/'revoked.json',dict(session_digest=sess['session_digest']))
    with pytest.raises(EvidenceError,match='GRANT_INACTIVE'):b.drive(root,sess,store,provider,factory=setup_factory(scope,sends))
    assert not sends and len(store.events(sess['work_id']))==2

def test_receipt_recovery(session,scope,monkeypatch):
    root,sess,provider=session;sends=[];_,store,_=b.load(root);factory=setup_factory(scope,sends)
    original=SingleTurnCognitionAuthority.record_verified
    def lose_after_receipt(self,request,turn):
        original(self,request,turn);raise RuntimeError('INTERRUPTED_AFTER_RECEIPT')
    monkeypatch.setattr(SingleTurnCognitionAuthority,'record_verified',lose_after_receipt)
    with pytest.raises(CognitionTransportPortError):b.drive(root,sess,store,provider,factory=factory)
    monkeypatch.setattr(SingleTurnCognitionAuthority,'record_verified',original)
    result=b.drive(root,sess,store,provider,factory=factory,recover=True)
    assert sends==[s.WORKER,s.CONTROLLER] and result['result']['review_approved']

def test_missing_approval(session,scope):
    root,sess,provider=session;sends=[];_,store,_=b.load(root);(root/'approval.json').unlink()
    with pytest.raises(rt.DriverStop,match='MISSING_OR_REDIRECTED_JSON'):b.drive(root,sess,store,provider,factory=setup_factory(scope,sends))
    assert not sends

def test_result_tampering(session,scope):
    root,sess,provider=session;sends=[];_,store,_=b.load(root);factory=setup_factory(scope,sends)
    b.drive(root,sess,store,provider,factory=factory);ev=store.events(sess['work_id']);(root/'reviewed.json').write_text('{}')
    with pytest.raises(EvidenceError,match='RESULT_CHANGED'):b.drive(root,sess,store,provider,factory=factory,recover=True)
    assert len(sends)==2 and store.events(sess['work_id'])==ev

def test_rejected_review_is_not_approved(session,scope):
    root,sess,provider=session;sends=[];_,store,_=b.load(root);w=wrap(proposal(scope));c=review(scope,w,'reject')
    class Fake:
        def send_once(self,g,prompt):
            sends.append(g.role_id);raw=w if g.role_id==s.WORKER else c
            return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),str(uuid4()),sha(prompt.encode()),sha(raw.encode()),raw,'stop')
    result=b.drive(root,sess,store,provider,factory=lambda *args:Fake())
    assert not result['result']['review_approved'] and not result['result']['publication_authorized'] and not result['result']['completion_authorized'] and len(sends)==2

def test_expired_no_send(session,scope,monkeypatch):
    root,sess,provider=session;sends=[];_,store,_=b.load(root)
    monkeypatch.setattr(b.time,'time',lambda:sess['expires_unix']+1)
    with pytest.raises(EvidenceError,match='GRANT_INACTIVE'):b.drive(root,sess,store,provider,factory=setup_factory(scope,sends))
    assert not sends

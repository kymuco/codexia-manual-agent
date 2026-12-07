import json
import pytest
from tools import dw86_tdnr02a_report_v1 as c, dw86_synthesis_live_v1 as b, dw85_standalone_driver_v1 as rt, dw86_research_report_v1 as renderer
from tools.dw86_research_evidence_v1 import sha,digest,EvidenceError
from test_dw86_synthesis_live import session,setup_factory
from test_dw86_research_synthesis import scope,validated
from test_dw86_tdnr02a_evidence import evidence

@pytest.fixture
def finished(session,scope):
    root,sess,provider=session;_,store,_=b.load(root);sends=[]
    out=b.drive(root,sess,store,provider,factory=setup_factory(scope,sends));rt.write_new(root/'revoked.json',dict(session_digest=sess['session_digest']))
    return root,store,sess,provider,out,sends

def pins(root,out):return sha((root/'reviewed.json').read_bytes()),out['result_sha256']

def test_export(finished,tmp_path):
    root,store,sess,provider,out,sends=finished;ev=store.events(sess['work_id']);p=pins(root,out)
    raw,m=c.materialize(root,*p); assert c.materialize(root,*p)==(raw,m)
    d=tmp_path/'export';assert c.export(root,d,*p)==m;assert sha((d/'tdnr02a_exploratory_review.md').read_bytes())==m['report_sha256'];assert len(sends)==2 and store.events(sess['work_id'])==ev
    assert raw.count(b'| alpha-')==32 and not m['publication_authorized']
    with pytest.raises(EvidenceError):c.export(root,d,*p)

def test_bad_pin(finished):
    root,_,_,_,out,_=finished
    with pytest.raises(EvidenceError,match='PINNED_REVIEW_CHANGED'):c.materialize(root,'0'*64,out['result_sha256'])

def test_tamper_rehashed(finished):
    root,_,_,_,out,_=finished;out['result']['proposal']['interpretation']='Changed';out['result']['synthesis_sha256']=digest({k:v for k,v in out['result'].items() if k!='synthesis_sha256'});out['result_sha256']=digest({k:v for k,v in out.items() if k!='result_sha256'});(root/'reviewed.json').write_text(json.dumps(out))
    with pytest.raises(EvidenceError):c.materialize(root,*pins(root,out))

def test_revocation_required(finished):
    root,_,_,_,out,_=finished;(root/'revoked.json').unlink()
    with pytest.raises(rt.DriverStop):c.materialize(root,*pins(root,out))

def test_no_output_in_source(finished):
    root,_,sess,_,out,_=finished
    with pytest.raises(EvidenceError):c.export(root,root/'output',*pins(root,out))

def test_renderer_rejected(finished):
    _,_,_,provider,out,_=finished;out['result']['review_approved']=False;out['result']['synthesis_sha256']=digest({k:v for k,v in out['result'].items() if k!='synthesis_sha256'});out['result_sha256']=digest({k:v for k,v in out.items() if k!='result_sha256'})
    with pytest.raises(EvidenceError,match='APPROVED_DRAFT_REQUIRED'):renderer.render(provider.scope,out)

def test_literal_fence():assert renderer.literal('x```\n<script>')=='````text\nx```\n<script>\n````'

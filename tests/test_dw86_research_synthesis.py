import json,time
from types import SimpleNamespace
from uuid import uuid4
import pytest
from tools import dw86_research_synthesis_v1 as s, dw86_tdnr02a_synthesis_v1 as a, dw84_host_composition_v1 as h, dw84_delegated_probe_pack_v1 as p
from tools.dw86_research_evidence_v1 import canonical,digest,sha,EvidenceError
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.role_core import project_role_runs,project_cognition_handoffs
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnGrant,SingleTurnCognitionAuthority,PersistentCognitionPort,VerifiedTurn,PORT_ID
from test_dw86_tdnr02a_evidence import evidence, audit_setup

@pytest.fixture
def validated(evidence):
    v,rs=evidence
    body=dict(schema='codexia.dw864a.validated-source.v1',source=dict(work_id='fixture',grant_revoked=True,revision=88),validation=v.validate(rs),source_mutated=False,completion_authorized=False,lineage=[])
    return {**body,'evidence_sha256':digest(body)}

@pytest.fixture
def scope(validated): return a.materialize(validated)

def proposal(scope):
    v=scope.value
    return dict(evidence_sha256=v['evidence_sha256'],assessment=v['expected_assessment'],findings=[dict(comparison_id=k,mean_direction=v['comparisons'][k]['mean_direction']) for k in v['required_ids']],interpretation='Observed tradeoff, not universal improvement.',limitations='Exploratory paired observations, no statistical inference.',next_hypothesis='Explore causal adaptive regularization without access to clean targets.')

def wrap(v): return '<escape>'+canonical(v)+'</escape>'
def review(scope,w,decision='approve'):
    return wrap(dict(evidence_sha256=scope.value['evidence_sha256'],worker_sha256=p.sha(w),decision=decision,rationale='Reviewed the evidence and limitations.'))

def test_real_evidence(scope):
    v=scope.value; assert len(v['comparisons'])==144 and len(v['required_ids'])==32 and v['expected_assessment']=='tradeoff'
    assert s.worker(scope,wrap(proposal(scope)))==proposal(scope)
    assert v['comparisons']['alpha-b/target-0.8/early_post/mae/ridge']['lower']==2

@pytest.mark.parametrize('change',[lambda v:v.update(evidence_sha256='0'*64),lambda v:v.update(assessment='improvement'),lambda v:v['findings'].pop(),lambda v:v['findings'].append(v['findings'][0]),lambda v:v['findings'][0].update(mean_direction='equal'),lambda v:v['findings'][0].update(comparison_id='invented'),lambda v:v.update(commands=[]),lambda v:v.update(interpretation=''),lambda v:v['findings'][0].update(value=0)])
def test_invalid_claim(scope,change):
    v=proposal(scope);change(v)
    with pytest.raises(EvidenceError):s.worker(scope,wrap(v))

def test_raw_review(scope):
    w=wrap(proposal(scope)); assert s.controller(scope,review(scope,w),w)['decision']=='approve'
    with pytest.raises(EvidenceError):s.controller(scope,review(scope,w),canonical(proposal(scope)))
    with pytest.raises(EvidenceError):s.controller(scope,review(scope,w,'execute'),w)

def test_source_binding(tmp_path,monkeypatch,validated):
    raw=canonical(validated).encode(); f=tmp_path/'evidence.json'; f.write_bytes(raw)
    monkeypatch.setattr(a.audit,'audit_session',lambda root:validated)
    assert a.load_source(tmp_path,f,sha(raw),validated['evidence_sha256'])==a.materialize(validated)
    with pytest.raises(EvidenceError,match='EVIDENCE_FILE_CHANGED'):a.load_source(tmp_path,f,'0'*64,validated['evidence_sha256'])
    monkeypatch.setattr(a.audit,'audit_session',lambda root:{**validated,'source_mutated':True})
    with pytest.raises(EvidenceError,match='SOURCE_EVIDENCE_CHANGED'):a.load_source(tmp_path,f,sha(raw),validated['evidence_sha256'])

def test_changed_source(validated):
    validated['source']['revision']=89
    with pytest.raises(EvidenceError):a.materialize(validated)

@pytest.fixture
def runtime(tmp_path,scope):
    provider=s.SynthesisProvider(scope);store=SqliteWorkStore(tmp_path/'work.sqlite');ports={};sends=[]
    wid=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider).start(objective='Synthesize verified evidence without effects',source_id='synthesis')['work']['work_id']
    def host():return h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider,instructions=provider,context=s.SynthesisContext(store,wid,provider),cognition_routes=tuple(h.CognitionRoute(r,PORT_ID,lambda role:ports.get(role.request_id)) for r in provider.roles))
    def send(raw, lost=False):
        req=s.prepare(store,wid,provider);assert s.prepare(store,wid,provider)==req
        role=project_role_runs(store.events(wid))[-1]
        grant=SingleTurnGrant.for_request(req,role_id=role.run.binding.role_id,conversation_id=str(uuid4()),parent_message_id=str(uuid4()),expires_unix=int(time.time())+600)
        auth=SingleTurnCognitionAuthority.admit(SingleTurnCognitionAuthority.ledger_path(store,req.request_id),store,grant,approved_digest=grant.digest)
        class Transport:
            def send_once(self,g,prompt):
                sends.append(json.loads(json.loads(prompt)['context']))
                if lost: raise RuntimeError('AMBIGUOUS_TRANSPORT')
                return VerifiedTurn(g.conversation_id,g.parent_message_id,str(uuid4()),str(uuid4()),p.sha(prompt),p.sha(raw),raw,'stop')
        ports[req.request_id]=PersistentCognitionPort(auth,Transport());return host().drive(wid,max_steps=64)
    return SimpleNamespace(provider=provider,store=store,wid=wid,host=host,send=send,sends=sends)

@pytest.mark.parametrize('decision',['approve','reject'])
def test_native_two_roles(runtime,scope,decision):
    r=runtime;assert r.host().drive(r.wid,max_steps=64)['reason']=='authority_required'; assert not r.sends
    w=wrap(proposal(scope));assert r.send(w)['reason']=='authority_required';assert r.send(review(scope,w,decision))['reason']=='quiescent'
    assert len(r.sends)==2 and r.sends[1]['worker_sha256']==p.sha(w) and r.sends[0]['evidence']==r.sends[1]['evidence']
    ev=r.store.events(r.wid);out=s.reviewed_result(r.store,r.wid,r.provider)
    assert out['review_approved']==(decision=='approve') and not out['completion_authorized'] and not out['publication_authorized'] and len(out['findings'])==32
    assert not project_capability_needs(ev) and project_work_completion(ev) is None
    reopened=SqliteWorkStore(r.store.path);assert s.reviewed_result(reopened,r.wid,s.SynthesisProvider(scope))==out
    assert r.host().drive(r.wid,max_steps=64)['reason']=='quiescent' and r.store.events(r.wid)==ev and len(r.sends)==2

def test_invalid_role_no_controller(runtime,scope):
    r=runtime;r.host().drive(r.wid,max_steps=64);w=proposal(scope);w['findings'].pop()
    with pytest.raises(EvidenceError):r.send(wrap(w))
    assert len(r.sends)==1 and len(project_role_runs(r.store.events(r.wid)))==1 and not project_capability_needs(r.store.events(r.wid))

def test_pinned_material(runtime,scope):
    r=runtime;r.host().drive(r.wid,max_steps=64);v=scope.value;v['source']['revision']=89
    with pytest.raises(EvidenceError):s.prepare(r.store,r.wid,s.SynthesisProvider(s.SynthesisScope(canonical(v))))


def test_ambiguous_send_no_replay(runtime,scope):
    r=runtime;r.host().drive(r.wid,max_steps=64)
    from codexia_manual_agent.role_core import CognitionTransportPortError
    with pytest.raises(CognitionTransportPortError,match='durable CognitionHandoff') as error:
        r.send(wrap(proposal(scope)),lost=True)
    assert str(error.value.__cause__)=='AMBIGUOUS_TRANSPORT'
    ev=r.store.events(r.wid)
    assert len(project_cognition_handoffs(ev))==1 and len(r.sends)==1
    assert r.host().drive(r.wid,max_steps=64)['reason']=='recovery_required'
    with pytest.raises(EvidenceError,match='REQUEST_ALREADY_HANDED_OFF'):s.prepare(r.store,r.wid,r.provider)
    assert r.store.events(r.wid)==ev and len(r.sends)==1


def test_source_audit_to_synthesis(audit_setup,tmp_path,monkeypatch):
    src=audit_setup;auth=src.admit(); assert src.drive(auth)['reason']=='quiescent';auth.revoke()
    before=src.store.events(src.wid);validated=a.audit.audit_authority(auth)
    raw=canonical(validated).encode();path=tmp_path/'validated.json';path.write_bytes(raw)
    monkeypatch.setattr(a.audit,'audit_session',lambda root:a.audit.audit_authority(auth))
    scope=a.load_source(tmp_path,path,sha(raw),validated['evidence_sha256'])
    assert scope.value['source']['work_id']==src.wid and scope.value['source']['revision']==len(before)
    assert scope.value['expected_assessment']=='tradeoff' and src.store.events(src.wid)==before


def test_raw_duplicate_and_nested_envelope(scope):
    for bad in ('<escape><escape>{}</escape></escape>', '{"assessment":"tradeoff","assessment":"improvement"}'):
        with pytest.raises((EvidenceError,p.PackStop)):s.worker(scope,bad)

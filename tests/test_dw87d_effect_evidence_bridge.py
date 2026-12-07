from copy import deepcopy
import pytest
from tools import dw87d_effect_evidence_bridge_v1 as bridge
from tools import dw87d_program_effect_authority_v1 as effect
from tools import dw84_unified_research_v1 as u
from test_dw87d_program_effect_authority import env

def test_no_evidence_before_revocation_or_allocation(env):
    a=env.admit(); p=env.mocks[0].provider; g=env.grants[0]
    with pytest.raises(effect.ProgramStop,match='NOT_REVOKED_OR_ALLOCATED'): bridge.reconstruct(a,p,g)
    a.revoke()
    with pytest.raises(effect.ProgramStop,match='NOT_REVOKED_OR_ALLOCATED'): bridge.reconstruct(a,p,g)

def test_no_evidence_from_empty_child(env):
    a=env.admit(); b=env.child(a,0); a.revoke()
    with pytest.raises(effect.ProgramStop,match='REPORT_FRONTIER'): bridge.reconstruct(a,b.provider,b.grant)

def test_full_bridge_and_rejections(env):
    a=env.admit(); b=env.child(a,0); s=env.mocks[0]
    assert s.drive(b)['reason']=='quiescent'; a.revoke()
    events=env.store.events(b.grant.work_id); counts=(len(s.sends),len(s.dispatches),sum(x.posts for x in s.dispatches))
    out=bridge.reconstruct(a,b.provider,b.grant)
    assert out['execution_authorized'] is False and out['source_program_revoked'] is True
    assert [x['run_id'] for x in out['reports']]==[456,457]
    assert len(out['roles'])==8
    assert bridge.verify(a,b.provider,b.grant,out)==out
    changed=deepcopy(out); changed['reports'][0]['report_json_text']='{}'; changed['evidence_sha256']=u.p.sha(u.p.canonical({k:v for k,v in changed.items() if k!='evidence_sha256'}))
    with pytest.raises(effect.ProgramStop,match='EXPORT_CHANGED'): bridge.verify(a,b.provider,b.grant,changed)
    n=next(x for x in u.project_capability_needs(events) if x.need.binding==u.a.BINDING)
    scope=u.a.ArtifactEvidenceScope(work_id=b.grant.work_id,need_digest=n.need.need_digest,store_path=b.grant.store_path,**dict(n.need.parameters))
    port=u.a.GitHubArtifactEvidencePort(store=env.store,scope=scope,api=None)
    _,archive,_=port._paths(bridge.request(events,n)); original=archive.read_bytes()
    archive.write_bytes(original+b'changed')
    with pytest.raises(RuntimeError): bridge.reconstruct(a,b.provider,b.grant)
    archive.write_bytes(original)
    text,projection=bridge.context_material(a,b.provider,b.grant,out,objective='Interpret fixture evidence only')
    assert projection.content_digest==u.p.sha(text) and out['evidence_sha256'] in text
    assert env.store.events(b.grant.work_id)==events
    assert counts==(len(s.sends),len(s.dispatches),sum(x.posts for x in s.dispatches))

"""DW8.6.1 explicit versioned decoding, raw response lineage unchanged."""
from dataclasses import replace
import json
import pytest
from tools import dw86_role_json_decoder_v1 as dec
from tools import dw85_standalone_driver_v1 as rt
from tools import dw84_delegated_probe_pack_v1 as p
from tools import dw84_unified_research_v1 as u
from test_dw84_unified_research import setup
from test_dw85_standalone_driver import config, driver, loop

RAW = '{"choice":0,"rationale":"observed"}'

def envelope(s): return '<escape>'+s+'</escape>'

@pytest.mark.parametrize('text',[RAW,envelope(RAW),' \r\n'+envelope(' \t'+RAW+'\r\n')+'\t'])
def test_decode(text):
    assert p.parse(dec.role_text(text,dec.ESCAPE))==json.loads(RAW)

@pytest.mark.parametrize('text',[envelope(envelope(RAW)),envelope(RAW+RAW), 'prefix '+envelope(RAW),envelope(RAW)+' suffix', '```json\n'+RAW+'\n```', envelope('{"choice":0,"choice":1,"rationale":"x"}'),envelope('{"choice":NaN,"rationale":"x"}'),envelope(RAW+' '*8192),'<escape>'+RAW, envelope('[]'), '\ud800'])
def test_reject(text):
    with pytest.raises(p.PackStop): p.parse(dec.role_text(text,dec.ESCAPE))

def test_literal_escape_in_json_value_not_transformed():
    text=p.canonical(dict(choice=0,rationale='<escape>literal</escape>'))
    assert dec.role_text(text,dec.ESCAPE)==text
    assert p.parse(dec.role_text(envelope(text),dec.ESCAPE))['rationale']=='<escape>literal</escape>'

def test_raw_hash_review(setup):
    worker=envelope(RAW)
    for raw,expected in [(worker,True),(RAW,False)]:
        reply=envelope(p.canonical(dict(worker_sha256=p.sha(raw),decision='approve',rationale='review')))
        if expected: assert p.decision(dec.role_text(reply,dec.ESCAPE),worker)
        else:
            with pytest.raises(p.PackStop,match='DECISION'): p.decision(dec.role_text(reply,dec.ESCAPE),worker)

def test_explicit_config_and_pinned_legacy(setup,tmp_path):
    old=config(setup,tmp_path); new=dict(old,schema=rt.CONFIG_SCHEMA_V2,role_format=dec.ESCAPE)
    v1=rt.provider_for(old); v2=rt.provider_for(new)
    assert v1.pack==setup.provider.pack and v1.roles==setup.provider.roles and v1.selector==setup.provider.selector
    assert v1.binding.version=='1.0.0' and v2.binding.version=='1.1.0' and v1.pack!=v2.pack
    assert v1.role_text(envelope(RAW))==envelope(RAW)
    with pytest.raises(p.PackStop): p.parse(v1.role_text(envelope(RAW)))
    for bad in (dict(old,role_format=dec.ESCAPE),dict(new,role_format=dec.STRICT),dict(new,role_format='unknown')):
        with pytest.raises(rt.DriverStop): rt.provider_for(bad)
    with pytest.raises(p.PackStop): v1.get('codexia:unified-research@1.1.0')
    root=tmp_path/'versioned'; session=rt.prepare_session(root,new); auth=rt.admit_session(root,session['session_digest'])
    with pytest.raises(u.g.AuthorityStop): u.UnifiedAuthority(auth.store,v1,auth.grant)
    assert rt.open_authority(root)[1].provider.pack==v2.pack
    auth.provider.role_format=dec.STRICT
    with pytest.raises(u.g.AuthorityStop,match='POLICY'): auth._view()

@pytest.mark.parametrize('repair',[False,True])
def test_native_envelopes_full_cycle(setup,tmp_path,repair):
    s=setup; s.mode.first='failure' if repair else 'success'
    cfg=dict(config(s,tmp_path),schema=rt.CONFIG_SCHEMA_V2,role_format=dec.ESCAPE)
    root=tmp_path/'versioned'; session=rt.prepare_session(root,cfg); auth=rt.admit_session(root,session['session_digest'])
    for transport in s.ts.values():
        original=transport.send_once
        def wrapped(child,prompt,original=original):
            turn=original(child,prompt); text=envelope(turn.response_text)
            return replace(turn,response_text=text,response_sha256=p.sha(text))
        transport.send_once=wrapped
    result=loop(auth,driver(s,auth)); assert result['reason']=='quiescent'
    ev=auth.store.events(auth.grant.work_id); roles=u.project_role_runs(ev)
    assert len(roles)==(8 if repair else 6) and len(s.dispatches)==2
    assert all(x.output_text.startswith('<escape>') for x in roles)
    for w,c in zip(roles[::2],roles[1::2]):
        assert p.parse(dec.role_text(c.output_text,dec.ESCAPE))['worker_sha256']==p.sha(w.output_text)
    assert [x.posts for x in s.dispatches]==[1,1]
    assert len(s.repairs[0].writes)==int(repair)
    before=auth.status(); reopened=rt.open_authority(root)[1]
    assert loop(reopened,driver(s,reopened))['reason']=='quiescent'
    assert reopened.store.events(auth.grant.work_id)==ev and reopened.status()==before


def test_historical_live_pack_digest():
    # Exact DW854 scope and digest recorded at session preparation. No private chat IDs.
    repo='kymuco/codexia-remote-smoke'; base='eca9f5ec700681b29d104048bddf25b5f006aa60'
    scope=u.dev.DevelopmentScope(repo,'main',base,('experiments/dw854/predictor.py',),30)
    candidates=[dict(actor='kymuco',head_sha=base,inputs_json=p.canonical(dict(mode=mode,source_sha=u.SENTINEL)),ref='main',repository=repo,workflow_id=434410931,workflow_path='.github/workflows/codexia-unified-smoke.yml',workflow_sha256='0bbf541b3f9448c9ace0fa2aed1ebc236243d6823503714768e40228711f2570') for mode in ('negative','positive')]
    probe=p.ProbeScope(p.canonical(candidates),'codexia-unified-evidence',30,65536,131072,4)
    assert u.UnifiedProvider(scope,probe).pack.binding_digest=='75305c087ac41def667926675d4df539d2a734a1f742764b2a6854d59c1e0c32'

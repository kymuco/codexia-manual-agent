"""Separate research base and main workflow, exact pinned identities."""
from dataclasses import replace
import json
import pytest
from tools import dw84_unified_research_v1 as u
from tools import dw85_standalone_driver_v1 as rt
from tools import dw84_delegated_probe_pack_v1 as p
from test_dw84_unified_research import setup, HEAD, repair_fixture
from test_dw85_standalone_driver import config, driver, loop
from test_dw85_receipt_recovery import counts


def v3(s,tmp_path):
    return dict(config(s,tmp_path),schema=rt.CONFIG_SCHEMA_V3,role_format=u.decoder.ESCAPE,deployment_mode=u.SPLIT_MAIN)


@pytest.mark.parametrize('setup',[True],indirect=True)
def test_explicit_version_and_binding(setup,tmp_path):
    s=setup; cfg=v3(s,tmp_path); provider=rt.provider_for(cfg)
    assert provider.pack==s.provider.pack and provider.binding.version=='1.2.0'
    assert provider.probe.candidates[0]['head_sha']!=provider.scope.base_sha
    with pytest.raises(p.PackStop,match='TEMPLATE'):
        u.UnifiedProvider(s.scope,s.probe,role_format=u.decoder.ESCAPE)
    with pytest.raises(p.PackStop,match='DEPLOYMENT_MODE'):
        u.UnifiedProvider(s.scope,s.probe,deployment_mode=u.SPLIT_MAIN)
    for bad in (dict(cfg,schema=rt.CONFIG_SCHEMA_V2),dict(cfg,deployment_mode=u.SAME_REF),dict(cfg,role_format=u.decoder.STRICT)):
        with pytest.raises(rt.DriverStop,match='CONFIG'): rt.provider_for(bad)
    root=tmp_path/'epoch'; session=rt.prepare_session(root,cfg); auth=rt.admit_session(root,session['session_digest']); assert rt.open_authority(root)[1].provider.pack==provider.pack
    assert not auth.status()['reservations']
    auth.provider.deployment_mode=u.SAME_REF
    with pytest.raises((u.g.AuthorityStop,p.PackStop)): auth._view()


@pytest.mark.parametrize('setup',[True],indirect=True)
@pytest.mark.parametrize('key,value',[('ref','other'),('head_sha','8'*40),('workflow_id',99),('workflow_path','.github/workflows/other.yml'),('workflow_sha256','8'*64),('actor','someone-else')])
def test_catalog_must_share_workflow(setup,key,value):
    s=setup; candidates=s.probe.candidates; candidates[1][key]=value
    with pytest.raises(p.PackStop,match='WORKFLOW'):
        u.UnifiedProvider(s.scope,replace(s.probe,candidates_json=p.canonical(candidates)),role_format=u.decoder.ESCAPE,deployment_mode=u.SPLIT_MAIN)


@pytest.mark.parametrize('setup',[True],indirect=True)
@pytest.mark.parametrize('change',['same_branch','same_head','wrong_repo','literal_source'])
def test_reject_invalid_split(setup,change):
    s=setup; scope=s.scope; candidates=s.probe.candidates
    if change=='same_branch': scope=replace(scope,base_branch='main')
    if change=='same_head': candidates=[dict(c,head_sha=scope.base_sha) for c in candidates]
    if change=='wrong_repo': candidates=[dict(c,repository='other/repo') for c in candidates]
    if change=='literal_source': candidates=[dict(c,inputs_json=p.canonical(dict(json.loads(c['inputs_json']),source_sha='1'*40))) for c in candidates]
    with pytest.raises(p.PackStop): u.UnifiedProvider(scope,replace(s.probe,candidates_json=p.canonical(candidates)),role_format=u.decoder.ESCAPE,deployment_mode=u.SPLIT_MAIN)


@pytest.mark.parametrize('setup',[True],indirect=True)
@pytest.mark.parametrize('repair',[False,True])
def test_split_end_to_end(setup,tmp_path,repair):
    s=setup; s.mode.first='failure' if repair else 'success'
    root=tmp_path/'epoch'; session=rt.prepare_session(root,v3(s,tmp_path)); auth=rt.admit_session(root,session['session_digest'])
    assert loop(auth,driver(s,auth))['reason']=='quiescent'
    target=repair_fixture.NEW if repair else HEAD
    wf=s.probe.candidates[0]['head_sha']; assert wf!=target and wf!=s.scope.base_sha
    assert s.remotes[0].plan['base_branch']==s.scope.base_branch
    assert [call[2]['base'] for call in s.remotes[0].calls if call[0]=='POST' and call[1].endswith('/pulls')]==[s.scope.base_branch]
    assert len(s.dispatches)==2 and [d.posts for d in s.dispatches]==[1,1]
    for remote in s.dispatches:
        assert remote.child.ref=='main' and remote.child.head_sha==wf
        assert json.loads(remote.child.inputs_json)['source_sha']==target
    events=auth.store.events(auth.grant.work_id); caps=u.project_capability_needs(events)
    for n in caps:
        if n.need.operation=='read-verified-report': assert json.loads(n.outcome.observation['report_json_text'])['source_sha']==target
    assert len([n for n in caps if n.need.operation=='read-verified-report'])==2
    before=counts(s); ledger=auth.status(); reopened=rt.open_authority(root)[1]
    assert loop(reopened,driver(s,reopened))['reason']=='quiescent'
    assert reopened.store.events(auth.grant.work_id)==events and reopened.status()==ledger and counts(s)==before


@pytest.mark.parametrize('setup',[True],indirect=True)
def test_workflow_drift_blocks_dispatch(setup):
    from codexia_manual_agent.capability_core import CapabilityHostPortError
    s=setup; s.mode.first='success'; s.mode.workflow_drift=True
    auth=s.admit()
    with pytest.raises(CapabilityHostPortError): s.drive(auth)
    assert len(s.dispatches)==1 and s.dispatches[0].posts==0
    assert s.drive(auth)['reason']=='recovery_required'


@pytest.mark.parametrize('setup',[True],indirect=True)
def test_split_dispatch_receipt_restart(setup):
    from test_dw85_receipt_recovery import interrupt,reopen
    from tools import dw85_receipt_recovery_v1 as rec
    s=setup; s.mode.first='success'; auth=s.admit(); interrupt(s,auth,'workflow-dispatch')
    before=counts(s); ledger=auth.status(); revision=s.store.snapshot(s.wid).revision
    auth=reopen(s); assert rec.ReceiptRecovery(auth).recover()['reason']=='recovered'
    assert s.store.snapshot(s.wid).revision==revision+1 and auth.status()==ledger and counts(s)==before
    assert rec.ReceiptRecovery(auth).recover()['reason']=='no_handoff'
    assert s.dispatches[0].posts==1

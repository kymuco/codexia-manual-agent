"""Real Gen2 and legacy gate; fake GitHub only."""
import json
import time
from dataclasses import replace

import pytest

from codexia_manual_agent.capability_core import (
    CapabilityAdmission, CapabilityHostBridge, CapabilityHostPortError, CapabilityHostRequest,
    CapabilityNeed, CapabilityNeedState, project_capability_handoff,
)
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.workflow_core import WorkflowAdmission, WorkflowRun
from tools import dw6_github_pr_gate_v1 as gate
from tools.dw83b_github_publication_v1 import (
    BINDING, OPERATION, GitHubDraftPublicationPort, PublicationGrant, _PublicationApi, blob_sha,
)
from test_dw6_github_pr_gate_v1 import fixture_plan, REPO, BASE, FakeApi
from test_g2_5_capability_host_bridge import _work, _workflow_binding

HEAD = 'f'*40


class Remote(FakeApi):
    def __init__(self, plan):
        super().__init__()
        self.plan = plan
        self.bad_readback = None
        self.readback_failure = False
        self.branch_head = BASE
        self.drift_after_create = False

    def call(self, method, endpoint, body=None, *, not_found=False):
        if method == 'GET' and self.pr_created:
            self.calls.append((method, endpoint, body, not_found))
            if self.readback_failure:
                raise gate.GateStop('read unavailable')
            if '/pulls/58' in endpoint:
                return {'number':58,'state':'open','draft':self.bad_readback != 'draft',
                        'merged_at':None,'changed_files':len(self.plan['files']),
                        'head':{'sha':HEAD if self.bad_readback != 'head' else 'b'*40,
                                'ref':self.plan['branch'],'repo':{'full_name':REPO}},
                        'base':{'sha':BASE if self.bad_readback != 'base' else 'b'*40,
                                'ref':'main','repo':{'full_name':REPO}}}
            if '/compare/' in endpoint:
                files = [{'filename':f['path'],'sha':blob_sha(f['content']), 'status':'added'}
                         for f in self.plan['files']]
                if self.bad_readback == 'extra':
                    files.append({'filename':'extra','sha':'0'*40,'status':'added'})
                if self.bad_readback == 'blob':
                    files[0]['sha']='0'*40
                return {'status':'ahead','base_commit':{'sha':BASE},'merge_base_commit':{'sha':BASE},'files':files}
            if '/git/ref/heads/' in endpoint:
                return {'object':{'sha':HEAD if self.bad_readback != 'branch' else 'b'*40}}
            pytest.fail(endpoint)
        if method == 'GET' and self.branch_exists and '/git/ref/heads/codexia/' in endpoint:
            self.calls.append((method, endpoint, body, not_found))
            return {'object':{'sha':self.branch_head}}
        result=super().call(method, endpoint, body, not_found=not_found)
        if method == 'POST' and endpoint.endswith('git/refs') and self.drift_after_create:
            self.branch_head='b'*40
        if method == 'PUT':
            self.branch_head=HEAD
        return result

    @property
    def mutations(self):
        return [x for x in self.calls if x[0]!='GET']


@pytest.fixture
def setup(tmp_path):
    plan=fixture_plan(); digest=plan['plan_sha256']
    path,receipt,lock=gate._state_paths(tmp_path,digest)
    gate._write_new(path,plan)
    store=SqliteWorkStore(tmp_path/'work.sqlite')
    snap=store.create(_work())
    workflow=WorkflowAdmission(store).admit_start(WorkflowRun.create(snapshot=snap,binding=_workflow_binding()))
    params=dict(repository=REPO,plan_sha256=digest,base_branch='main',base_sha=BASE)
    need=CapabilityNeed.create(workflow=workflow,snapshot=store.snapshot(snap.work.work_id),
                              binding=BINDING,operation=OPERATION,parameters=params)
    pending=CapabilityAdmission(store).admit_need(need)
    grant=PublicationGrant(work_id=need.work_id,need_digest=need.need_digest,
        store_path=str(store.path.resolve()),gate_directory=str(tmp_path.resolve()),
        expires_unix=int(time.time())+600,**params)
    api=Remote(plan)
    port=GitHubDraftPublicationPort(store=store,grant=grant,approved_digest=grant.digest,api=api)
    return store,pending,port,api,receipt


def request_for(store,pending):
    h=project_capability_handoff(store.events(pending.need.work_id),pending.need.need_id)
    return CapabilityHostRequest(handoff=h,need=pending)


def test_success_exact_publication(setup):
    store,pending,port,api,_=setup
    result=CapabilityHostBridge(store).dispatch_once(pending,port)
    assert result.state is CapabilityNeedState.SUCCEEDED
    obs=result.outcome.observation
    assert obs['pr_number']==58 and obs['head_sha']==HEAD
    assert obs['ci_verified'] is False and obs['completion_authorized'] is False
    assert [x[0] for x in api.mutations]==['POST','PUT','PUT','POST']
    assert all(x[2]['branch']==api.plan['branch'] for x in api.mutations[1:-1])
    assert api.mutations[-1][2]['draft'] is True
    count=len(api.calls)
    assert CapabilityHostBridge(store).dispatch_once(pending,port)==result
    assert port.recover(request_for(store,pending))==result
    assert len(api.calls)==count


def test_approval_required(setup):
    store,_,port,api,_=setup
    with pytest.raises(gate.GateStop, match='EXACT_HOST_APPROVAL'):
        GitHubDraftPublicationPort(store=store,grant=port.grant,approved_digest='0'*64,api=api)
    assert not api.calls


@pytest.mark.parametrize('field,value',[('need_digest','0'*64),('repository','other/repo'),('expires_unix',1),('base_sha','0'*40)])
def test_bad_grant_no_calls(setup,field,value):
    store,pending,port,api,_=setup
    grant=replace(port.grant,**{field:value})
    port=GitHubDraftPublicationPort(store=store,grant=grant,approved_digest=grant.digest,api=api)
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    assert not api.calls


@pytest.mark.parametrize('bad',['head','base','draft','extra','blob','branch'])
def test_readback_mismatch_no_replay(setup,bad):
    store,pending,port,api,_=setup
    api.bad_readback=bad
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    assert len(api.mutations)==4
    req=request_for(store,pending)
    with pytest.raises(gate.GateStop):
        port.recover(req)
    assert len(api.mutations)==4
    assert CapabilityHostBridge(store).dispatch_once(pending,port).state is CapabilityNeedState.PENDING


@pytest.mark.parametrize('fail_on',[5,7,9,11])
def test_ambiguous_write_never_replayed(setup,fail_on):
    store,pending,port,api,receipt=setup
    api.fail_on=fail_on
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    assert json.loads(receipt.read_bytes())['phase']=='blocked_ambiguous'
    count=len(api.calls)
    req=request_for(store,pending)
    with pytest.raises(gate.GateStop,match='PUBLICATION_RECEIPT_NOT_FINAL'):
        port.recover(req)
    with pytest.raises(gate.GateStop):
        port.submit(req)
    assert CapabilityHostBridge(store).dispatch_once(pending,port).state is CapabilityNeedState.PENDING
    assert len(api.calls)==count


def test_readback_recovery_after_expiry(setup,monkeypatch):
    store,pending,port,api,_=setup
    api.readback_failure=True
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    assert len(api.mutations)==4
    api.readback_failure=False
    reopened=SqliteWorkStore(store.path)
    recovered=GitHubDraftPublicationPort(store=reopened,grant=port.grant,approved_digest=port.grant.digest,api=api)
    monkeypatch.setattr('tools.dw83b_github_publication_v1.time.time',lambda:port.grant.expires_unix+1)
    result=recovered.recover(request_for(reopened,pending))
    assert result.state is CapabilityNeedState.SUCCEEDED
    count=len(api.calls); rev=reopened.snapshot(pending.need.work_id).revision
    assert recovered.recover(request_for(reopened,pending))==result
    assert len(api.mutations)==4 and len(api.calls)==count
    assert reopened.snapshot(pending.need.work_id).revision==rev


def test_recover_saved_outcome_no_remote(setup):
    store,pending,port,api,_=setup
    class Interrupt:
        host_id=port.host_id
        def submit(self,request):
            port.submit(request)
            raise RuntimeError('after local receipt')
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,Interrupt())
    count=len(api.calls)
    assert port.recover(request_for(store,pending)).state is CapabilityNeedState.SUCCEEDED
    assert len(api.calls)==count


def test_legacy_admission_no_calls(setup):
    store,pending,port,api,receipt=setup
    gate._write_new(receipt,{'phase':'admitted'})
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    assert not api.calls


def test_mutation_fence_denies_wrong_body(setup):
    _,_,_,api,_=setup
    guarded=_PublicationApi(api,api.plan,lambda:None,lambda:None)
    with pytest.raises(gate.GateStop,match='PUBLICATION_WRITE_DENIED'):
        guarded.call('POST',f'repos/{REPO}/git/refs',{'ref':'refs/heads/main','sha':BASE})
    assert not api.calls


def test_plan_changed_mid_publication(setup):
    store,pending,port,api,_=setup
    original=api.call
    def changed(method,endpoint,body=None,*,not_found=False):
        result=original(method,endpoint,body,not_found=not_found)
        if method=='POST':
            p,_,_=gate._state_paths(port.directory,port.grant.plan_sha256)
            p.write_bytes(p.read_bytes()+b'\n')
        return result
    api.call=changed
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    assert len(api.mutations)==1


def test_branch_drift_stops_before_file_write(setup):
    store,pending,port,api,_=setup
    api.drift_after_create=True
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    assert len(api.mutations)==1
    assert api.mutations[0][1].endswith('git/refs')


def test_failed_preflight_cannot_adopt_later_legacy_publication(setup):
    store,pending,port,api,_=setup
    api.base_sha='b'*40
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    assert not api.mutations
    api.base_sha=BASE
    gate.publish(state_dir=port.directory,plan_sha256=port.grant.plan_sha256,
                 api=api,authorization='PUBLISH '+port.grant.plan_sha256[:12])
    count=len(api.calls)
    with pytest.raises(FileNotFoundError):
        port.recover(request_for(store,pending))
    assert len(api.calls)==count


def test_effect_fence_tamper_blocks_recovery(setup):
    store,pending,port,api,_=setup
    api.readback_failure=True
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    req=request_for(store,pending)
    port._effect_path(req).write_text('{}')
    count=len(api.calls)
    with pytest.raises(gate.GateStop,match='PUBLICATION_EFFECT_FENCE_CHANGED'):
        port.recover(req)
    assert len(api.calls)==count

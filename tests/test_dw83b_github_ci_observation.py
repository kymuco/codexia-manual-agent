"""Real Gen2 and existing gate, simulated read-only GitHub API."""
import json
from dataclasses import replace

import pytest

from codexia_manual_agent.capability_core import (
    CapabilityAdmission, CapabilityHostBridge, CapabilityHostPortError, CapabilityHostRequest,
    CapabilityNeed, CapabilityNeedState, project_capability_handoff,
)
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.workflow_core import WorkflowAdmission, WorkflowRun
from tools import dw6_github_pr_gate_v1 as gate
from tools.dw83b_github_ci_observation_v1 import BINDING, OPERATION, GitHubCIObservationPort, ObservationScope
from test_dw6_github_pr_gate_v1 import fixture_plan, REPO
from test_g2_5_capability_host_bridge import _work, _workflow_binding

HEAD = 'a'*40


class FakeApi:
    def __init__(self, plan):
        self.plan = plan
        self.calls = []
        self.status = 'completed'
        self.conclusion = 'success'
        self.head = HEAD
        self.total_count = 1
        self.links = [{'number':58}]
        self.fail = False
        self.drift = False
        self.pr_reads = 0

    def call(self, method, endpoint):
        assert method == 'GET'
        self.calls.append(endpoint)
        if self.fail:
            raise RuntimeError('network')
        if '/pulls/' in endpoint:
            self.pr_reads += 1
            return {'number':58,'state':'open','draft':True,'merged_at':None,
                    'head':{'sha':'b'*40 if self.drift and self.pr_reads > 1 else self.head,
                            'ref':self.plan['branch'],'repo':{'full_name':REPO}},
                    'base':{'ref':self.plan['base_branch'],'repo':{'full_name':REPO}}}
        if 'actions/runs?' in endpoint:
            return {'total_count':self.total_count,'workflow_runs':[{'id':123,'head_sha':HEAD,
                    'event':'pull_request','status':self.status,'conclusion':self.conclusion,'pull_requests':self.links}]}
        if 'actions/runs/123/jobs?' in endpoint:
            return {'total_count':1,'jobs':[{'name':'Python','steps':[{'name':'Ruff','conclusion':'failure'}]}]}
        pytest.fail(endpoint)


@pytest.fixture
def setup(tmp_path):
    plan = fixture_plan()
    digest = plan['plan_sha256']
    p,r,_ = gate._state_paths(tmp_path,digest)
    gate._write_new(p,plan)
    gate._write_new(r,{'plan_sha256':digest,'phase':'draft_pr_created','pr_number':58,
                      'url':f'https://github.com/{REPO}/pull/58'})
    store = SqliteWorkStore(tmp_path/'work.sqlite')
    snapshot = store.create(_work())
    workflow = WorkflowAdmission(store).admit_start(WorkflowRun.create(snapshot=snapshot,binding=_workflow_binding()))
    params = dict(repository=REPO,plan_sha256=digest,pr_number=58,head_sha=HEAD)
    need = CapabilityNeed.create(workflow=workflow,snapshot=store.snapshot(snapshot.work.work_id),
                                 binding=BINDING,operation=OPERATION,parameters=params)
    pending = CapabilityAdmission(store).admit_need(need)
    scope = ObservationScope(work_id=need.work_id,need_digest=need.need_digest,**params)
    api = FakeApi(plan)
    port = GitHubCIObservationPort(store=store,scope=scope,gate_directory=tmp_path,api=api)
    return store,pending,port,api,r


def request_for(store,pending):
    h = project_capability_handoff(store.events(pending.need.work_id),pending.need.need_id)
    return CapabilityHostRequest(handoff=h,need=pending)


@pytest.mark.parametrize('status,conclusion,expected', [('completed','success','CI_PASSED'),
    ('completed','failure','CI_FAILED'),('in_progress',None,'CI_PENDING'),('completed','neutral','CI_UNKNOWN')])
def test_observation_not_completion(setup,status,conclusion,expected):
    store,pending,port,api,_ = setup
    api.status,api.conclusion=status,conclusion
    resolved = CapabilityHostBridge(store).dispatch_once(pending,port)
    assert resolved.state is CapabilityNeedState.SUCCEEDED
    assert resolved.outcome.observation['ci']['status']==expected
    assert resolved.outcome.observation['required_checks_verified'] is False
    assert resolved.outcome.observation['completion_authorized'] is False
    count=len(api.calls)
    assert CapabilityHostBridge(store).dispatch_once(pending,port)==resolved
    assert port.recover(request_for(store,pending))==resolved
    assert len(api.calls)==count


@pytest.mark.parametrize('field,value', [('head','b'*40),('total_count',101),('links',[]),('drift',True),('fail',True)])
def test_invalid_observation_no_replay(setup,field,value):
    store,pending,port,api,_=setup
    setattr(api,field,value)
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    count=len(api.calls)
    assert CapabilityHostBridge(store).dispatch_once(pending,port).state is CapabilityNeedState.PENDING
    assert len(api.calls)==count


def test_wrong_scope_no_network(setup):
    store,pending,port,api,_=setup
    port.scope=replace(port.scope,pr_number=59)
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    assert not api.calls


def test_wrong_gate_receipt_no_network(setup):
    store,pending,port,api,r=setup
    record=json.loads(r.read_bytes()); record['pr_number']=59; r.write_text(json.dumps(record))
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    assert not api.calls


def test_recovery_after_receipt_before_outcome(setup):
    store,pending,port,api,_=setup
    class Interrupt:
        host_id=port.host_id
        def submit(self,request):
            port.submit(request)
            raise RuntimeError('interrupt before canonical outcome')
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,Interrupt())
    count=len(api.calls)
    reopened=SqliteWorkStore(store.path)
    recovered=GitHubCIObservationPort(store=reopened,scope=port.scope,gate_directory=port.directory,api=api)
    req=request_for(reopened,pending)
    result=recovered.recover(req)
    revision=reopened.snapshot(pending.need.work_id).revision
    assert result.state is CapabilityNeedState.SUCCEEDED
    assert recovered.recover(req)==result
    assert reopened.snapshot(pending.need.work_id).revision==revision
    assert len(api.calls)==count


def test_direct_repeat_denied(setup):
    store,pending,port,api,_=setup
    CapabilityHostBridge(store).dispatch_once(pending,port)
    count=len(api.calls)
    with pytest.raises(gate.GateStop):
        port.submit(request_for(store,pending))
    assert len(api.calls)==count


def test_no_runs_is_observed_absence(setup):
    store,pending,port,api,_=setup
    original=api.call
    def no_runs(method,endpoint):
        if 'actions/runs?' in endpoint:
            assert method=='GET'
            api.calls.append(endpoint)
            return {'total_count':0,'workflow_runs':[]}
        return original(method,endpoint)
    api.call=no_runs
    result=CapabilityHostBridge(store).dispatch_once(pending,port)
    assert result.outcome.observation['ci']['status']=='CI_NOT_OBSERVED'
    assert not result.outcome.observation['completion_authorized']


def test_gate_source_changes_during_observation(setup):
    store,pending,port,api,r=setup
    original=api.call
    def changed(method,endpoint):
        result=original(method,endpoint)
        r.write_bytes(r.read_bytes()+b'\n')
        return result
    api.call=changed
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    assert len(api.calls)==1


def test_missing_receipt_does_not_read_remote(setup):
    store,pending,port,api,_=setup
    api.fail=True
    with pytest.raises(CapabilityHostPortError):
        CapabilityHostBridge(store).dispatch_once(pending,port)
    req=request_for(store,pending)
    count=len(api.calls)
    with pytest.raises(FileNotFoundError):
        port.recover(req)
    with pytest.raises(gate.GateStop):
        port.submit(req)
    assert len(api.calls)==count

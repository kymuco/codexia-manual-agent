"""Canonical dispatch -> observation, with fake GitHub and real SQLite."""
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from codexia_manual_agent.capability_core import (
    CapabilityAdmission, CapabilityHostBridge, CapabilityHostPortError,
    CapabilityNeed, CapabilityNeedState,
)
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.workflow_core import project_workflow_run
from tools import dw83c_run_observation_v1 as m, dw6_github_pr_gate_v1 as gate
from test_dw83c_workflow_dispatch import setup, req, HEAD, REPO


class Api:
    def __init__(self, run):
        self.run={**run,'status':'completed','conclusion':'success'}
        self.jobs={'total_count':1,'jobs':[{'id':9,'run_id':456,'run_attempt':1,'head_sha':HEAD,'name':'probe','status':'completed','conclusion':'success'}]}
        self.calls=[]; self.change=False
    def call(self,method,endpoint,body=None):
        assert method=='GET' and body is None
        self.calls.append(endpoint)
        if endpoint.endswith('/attempts/1/jobs?per_page=100'):
            if self.change: self.run['run_attempt']=2
            return self.jobs
        assert endpoint==f'repos/{REPO}/actions/runs/456'
        return self.run


def new_observation(store, source, api, **overrides):
    n=source.need; o=source.outcome
    params=dict(dispatch_need_id=n.need_id,dispatch_outcome_id=o.outcome_id,dispatch_outcome_digest=o.outcome_digest,repository=REPO,run_id=456,run_attempt=1)
    params.update(overrides)
    workflow=project_workflow_run(store.events(n.work_id),n.workflow_run_id)
    need=CapabilityNeed.create(workflow=workflow,snapshot=store.snapshot(n.work_id),binding=m.BINDING,operation=m.OPERATION,parameters=params)
    pending=CapabilityAdmission(store).admit_need(need)
    scope=m.RunObservationScope(work_id=n.work_id,need_digest=need.need_digest,store_path=str(store.path.resolve()),**params)
    return pending,m.GitHubRunObservationPort(store=store,scope=scope,api=api)


@pytest.fixture
def ready(setup):
    store,pending,grant,port,api=setup
    source=CapabilityHostBridge(store).dispatch_once(pending,port)
    remote=Api(api.run)
    return store,source,remote,api


@pytest.mark.parametrize('status,conclusion',[('queued',None),('in_progress',None),('completed','success'),('completed','failure'),('completed','cancelled'),('completed','timed_out')])
def test_observe(ready,status,conclusion):
    store,source,api,dispatch_api=ready
    api.run.update(status=status,conclusion=conclusion)
    api.jobs['jobs'][0]['conclusion']=conclusion
    pending,port=new_observation(store,source,api)
    result=CapabilityHostBridge(store).dispatch_once(pending,port)
    assert result.state is CapabilityNeedState.SUCCEEDED
    obs=result.outcome.observation
    assert obs['run']['status']==status and obs['run']['conclusion']==conclusion
    assert obs['terminal']==(status=='completed') and obs['jobs_observed']==obs['terminal']
    assert obs['artifacts_verified'] is False and obs['completion_authorized'] is False
    assert len(api.calls)==(3 if status=='completed' else 1)
    count=len(api.calls); rev=store.snapshot(pending.need.work_id).revision
    assert port.recover(req(store,pending))==result
    assert CapabilityHostBridge(store).dispatch_once(pending,port)==result
    assert len(api.calls)==count and store.snapshot(pending.need.work_id).revision==rev and dispatch_api.posts==1


def test_new_need_observes_later_state(ready):
    store,source,api,_=ready
    api.run.update(status='queued',conclusion=None)
    p,port=new_observation(store,source,api); first=CapabilityHostBridge(store).dispatch_once(p,port)
    api.run.update(status='completed',conclusion='success')
    p2,port2=new_observation(store,source,api); second=CapabilityHostBridge(store).dispatch_once(p2,port2)
    assert first.outcome.observation['run']['status']=='queued' and second.outcome.observation['run']['conclusion']=='success'
    assert first.outcome.outcome_id!=second.outcome.outcome_id
    assert port.recover(req(store,p))==first


@pytest.mark.parametrize('field,value',[('run_attempt',2),('head_sha','b'*40),('workflow_id',999),('event','push'),('actor',{'login':'other'}),('status','unrecognized'),('conclusion',None),('head_branch','other')])
def test_remote_identity_or_state_blocks(ready,field,value):
    store,source,api,_=ready
    api.run[field]=value
    p,port=new_observation(store,source,api)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,port)
    count=len(api.calls)
    with pytest.raises(gate.GateStop,match='RECEIPT_MISSING'): port.recover(req(store,p))
    assert CapabilityHostBridge(store).dispatch_once(p,port).state is CapabilityNeedState.PENDING
    assert len(api.calls)==count


@pytest.mark.parametrize('overrides',[{'run_id':999},{'dispatch_outcome_digest':'b'*64},{'repository':'owner/other'}])
def test_source_scope_blocks(ready,overrides):
    store,source,api,_=ready
    p,port=new_observation(store,source,api,**overrides)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,port)
    assert not api.calls


@pytest.mark.parametrize('case',['incomplete','duplicate','wrong_attempt','wrong_head','wrong_run','empty_success','unfinished','changed_during_read'])
def test_jobs_fail_closed(ready,case):
    store,source,api,_=ready
    j=api.jobs['jobs'][0]
    if case=='incomplete': api.jobs['total_count']=2
    if case=='duplicate': api.jobs={'total_count':2,'jobs':[j,j]}
    if case=='wrong_attempt': j['run_attempt']=2
    if case=='wrong_head': j['head_sha']='b'*40
    if case=='wrong_run': j['run_id']=999
    if case=='empty_success': api.jobs={'total_count':0,'jobs':[]}
    if case=='unfinished': j['status']='in_progress'
    if case=='changed_during_read': api.change=True
    p,port=new_observation(store,source,api)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,port)
    assert not port._paths(req(store,p))[1].exists()


def test_recover_receipt_after_interruption(ready):
    store,source,api,_=ready
    p,port=new_observation(store,source,api)
    class Interrupt:
        host_id=m.HOST_ID
        def submit(self,request):
            port.submit(request)
            raise RuntimeError('controlled interruption')
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,Interrupt())
    rev=store.snapshot(p.need.work_id).revision; count=len(api.calls)
    reopened=SqliteWorkStore(store.path)
    recovered=m.GitHubRunObservationPort(store=reopened,scope=port.scope,api=api)
    result=recovered.recover(req(reopened,p))
    assert result.state is CapabilityNeedState.SUCCEEDED and reopened.snapshot(p.need.work_id).revision==rev+1
    assert recovered.recover(req(reopened,p))==result and len(api.calls)==count


def test_tampered_receipt(ready):
    store,source,api,_=ready
    p,port=new_observation(store,source,api); CapabilityHostBridge(store).dispatch_once(p,port)
    receipt=port._paths(req(store,p))[1]; raw=json.loads(receipt.read_bytes()); raw['identity']['scope']['run_id']=999; receipt.write_text(json.dumps(raw))
    count=len(api.calls)
    with pytest.raises(gate.GateStop,match='RECEIPT_CHANGED'): port.recover(req(store,p))
    assert len(api.calls)==count


def test_get_only_transport(ready,monkeypatch):
    store,source,api,_=ready
    p,port=new_observation(store,source,api)
    calls=[]
    def run(argv,**kwargs):
        calls.append((argv,kwargs)); return SimpleNamespace(returncode=0,stdout='{}')
    monkeypatch.setattr(m.subprocess,'run',run)
    transport=m.GitHubRunObservationApi(port.scope)
    assert transport.call('GET',port.scope.run_endpoint)=={}
    assert transport.call('GET',port.scope.jobs_endpoint)=={}
    for method,ep,body in [('POST',port.scope.run_endpoint,{}),('GET',port.scope.run_endpoint,{}),('GET',port.scope.run_endpoint+'/rerun',None),('GET',port.scope.run_endpoint.replace('456','999'),None)]:
        with pytest.raises(gate.GateStop): transport.call(method,ep,body)
    assert len(calls)==2 and all('2026-03-10' in ' '.join(x[0]) and x[1].get('shell',False) is False for x in calls)


def test_get_failure_does_not_invent_outcome(ready):
    store,source,api,_=ready
    p,port=new_observation(store,source,api)
    def failed(method,endpoint,body=None):
        api.calls.append(endpoint)
        raise OSError('network error')
    api.call=failed
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,port)
    with pytest.raises(gate.GateStop,match='RECEIPT_MISSING'): port.recover(req(store,p))
    assert CapabilityHostBridge(store).dispatch_once(p,port).state is CapabilityNeedState.PENDING
    assert len(api.calls)==1


def test_cancelled_without_jobs_is_observed(ready):
    store,source,api,_=ready
    api.run.update(status='completed',conclusion='cancelled')
    api.jobs={'total_count':0,'jobs':[]}
    p,port=new_observation(store,source,api)
    result=CapabilityHostBridge(store).dispatch_once(p,port)
    assert result.outcome.observation['run']['conclusion']=='cancelled'
    assert len(result.outcome.observation['jobs'])==0


def test_wrong_store(ready,tmp_path):
    store,source,api,_=ready
    p,port=new_observation(store,source,api)
    other=SqliteWorkStore(tmp_path/'other.sqlite')
    with pytest.raises(gate.GateStop,match='STORE_CHANGED'):
        m.GitHubRunObservationPort(store=other,scope=port.scope,api=api)
    assert not api.calls


def test_documented_job_shape_without_run_attempt(ready):
    store,source,api,_=ready
    # The attempt-specific endpoint establishes the attempt even when the
    # optional run_attempt field is absent in an individual job object.
    del api.jobs['jobs'][0]['run_attempt']
    p,port=new_observation(store,source,api)
    result=CapabilityHostBridge(store).dispatch_once(p,port)
    assert result.state is CapabilityNeedState.SUCCEEDED
    assert api.calls[1]==port.scope.jobs_endpoint

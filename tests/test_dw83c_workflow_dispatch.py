"""Real Gen2 SQLite handoff and fake GitHub workflow_dispatch."""
import base64
import hashlib
import json
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from codexia_manual_agent.capability_core import (
    CapabilityAdmission, CapabilityHostBridge, CapabilityHostPortError,
    CapabilityHostRequest, CapabilityNeed, CapabilityNeedState,
    project_capability_handoff,
)
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.workflow_core import WorkflowAdmission, WorkflowRun
from tools import dw6_github_pr_gate_v1 as gate
from tools import dw83c_workflow_dispatch_v1 as m
from test_g2_5_capability_host_bridge import _work, _workflow_binding

REPO='owner/test'
HEAD='a'*40
YAML=b'name: smoke\non: workflow_dispatch\n'
PARAMS=dict(repository=REPO,actor='owner',workflow_id=123,workflow_path='.github/workflows/smoke.yml',workflow_sha256=hashlib.sha256(YAML).hexdigest(),ref='smoke-base',head_sha=HEAD,inputs_json='{"mode":"probe"}')


class FakeApi:
    def __init__(self):
        self.calls=[]
        self.actor='owner'
        self.head=HEAD
        self.yaml=YAML
        self.active='active'
        self.repo=REPO
        self.archived=False
        self.response={'workflow_run_id':456}
        self.run={'id':456,'workflow_id':123,'head_sha':HEAD,'head_branch':'smoke-base','event':'workflow_dispatch','run_attempt':1,'actor':{'login':'owner'},'repository':{'full_name':REPO},'head_repository':{'full_name':REPO}}
        self.post_error=False
        self.read_error=False
        self.before_post=None

    def call(self,method,endpoint,body=None):
        self.calls.append((method,endpoint,body))
        if method=='POST':
            assert endpoint==f'repos/{REPO}/actions/workflows/123/dispatches'
            assert body=={'ref':'smoke-base','inputs':{'mode':'probe'}}
            if self.before_post: self.before_post()
            if self.post_error: raise OSError('response lost')
            return self.response
        assert method=='GET' and body is None
        if endpoint=='user': return {'login':self.actor}
        if endpoint==f'repos/{REPO}': return {'full_name':self.repo,'archived':self.archived}
        if endpoint.endswith('/actions/workflows/123'): return {'id':123,'state':self.active,'path':PARAMS['workflow_path']}
        if endpoint.endswith('/contents/.github/workflows/smoke.yml?ref='+HEAD): return {'path':PARAMS['workflow_path'],'encoding':'base64','content':base64.b64encode(self.yaml).decode()}
        if endpoint.endswith('/git/ref/heads/smoke-base'): return {'object':{'sha':self.head}}
        if endpoint.endswith('/actions/runs/456'):
            if self.read_error: raise OSError('GET failed')
            return self.run
        pytest.fail(endpoint)

    @property
    def posts(self): return sum(c[0]=='POST' for c in self.calls)


@pytest.fixture
def setup(tmp_path):
    store=SqliteWorkStore(tmp_path/'work.sqlite')
    snap=store.create(_work())
    workflow=WorkflowAdmission(store).admit_start(WorkflowRun.create(snapshot=snap,binding=_workflow_binding()))
    need=CapabilityNeed.create(workflow=workflow,snapshot=store.snapshot(snap.work.work_id),binding=m.BINDING,operation=m.OPERATION,parameters=PARAMS)
    pending=CapabilityAdmission(store).admit_need(need)
    grant=m.DispatchGrant(work_id=need.work_id,need_digest=need.need_digest,store_path=str(store.path.resolve()),expires_unix=int(time.time())+3600,**PARAMS)
    api=FakeApi()
    port=m.GitHubWorkflowDispatchPort(store=store,grant=grant,approved_digest=grant.digest,api=api)
    return store,pending,grant,port,api


def req(store,pending):
    return CapabilityHostRequest(need=pending,handoff=project_capability_handoff(store.events(pending.need.work_id),pending.need.need_id))


def test_exact_dispatch_and_no_replay(setup):
    store,pending,grant,port,api=setup
    def check():
        admitted,ack,out=port._paths(req(store,pending))
        assert json.loads(admitted.read_bytes())['grant_digest']==grant.digest
        assert not ack.exists() and not out.exists()
    api.before_post=check
    result=CapabilityHostBridge(store).dispatch_once(pending,port)
    assert result.state is CapabilityNeedState.SUCCEEDED
    assert result.outcome.observation['run_id']==456
    assert not result.outcome.observation['execution_verified']
    assert not result.outcome.observation['completion_authorized']
    count=len(api.calls)
    assert CapabilityHostBridge(store).dispatch_once(pending,port)==result
    assert port.recover(req(store,pending))==result
    assert len(api.calls)==count and api.posts==1


@pytest.mark.parametrize('field,value',[('actor','someone'),('head','b'*40),('yaml',b'changed'),('active','disabled_manually'),('repo','other/test'),('archived',True)])
def test_preflight_blocks(setup,field,value):
    store,pending,grant,port,api=setup
    setattr(api,field,value)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    assert api.posts==0
    count=len(api.calls)
    assert CapabilityHostBridge(store).dispatch_once(pending,port).state is CapabilityNeedState.PENDING
    assert len(api.calls)==count


def test_wrong_approval_and_store(setup,tmp_path):
    store,pending,grant,port,api=setup
    with pytest.raises(gate.GateStop): m.GitHubWorkflowDispatchPort(store=store,grant=grant,approved_digest='bad',api=api)
    other=SqliteWorkStore(tmp_path/'other.sqlite')
    with pytest.raises(gate.GateStop): m.GitHubWorkflowDispatchPort(store=other,grant=grant,approved_digest=grant.digest,api=api)
    assert not api.calls


def test_expired_grant(setup):
    store,pending,g,port,api=setup
    g=replace(g,expires_unix=1)
    port=m.GitHubWorkflowDispatchPort(store=store,grant=g,approved_digest=g.digest,api=api)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    assert not api.calls


@pytest.mark.parametrize('response',[{}, {'workflow_run_id':True}, {'workflow_run_id':0}])
def test_missing_ack_no_replay(setup,response):
    store,pending,grant,port,api=setup
    api.response=response
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    count=len(api.calls)
    with pytest.raises(gate.GateStop,match='UNACKNOWLEDGED'): port.recover(req(store,pending))
    assert CapabilityHostBridge(store).dispatch_once(pending,port).state is CapabilityNeedState.PENDING
    assert len(api.calls)==count and api.posts==1


def test_post_exception_no_replay(setup):
    store,pending,grant,port,api=setup
    api.post_error=True
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    count=len(api.calls)
    with pytest.raises(gate.GateStop,match='UNACKNOWLEDGED'): port.recover(req(store,pending))
    assert len(api.calls)==count and api.posts==1


@pytest.mark.parametrize('field,value',[('head_sha','b'*40),('workflow_id',321),('run_attempt',2),('event','push'),('actor',{'login':'other'}),('head_repository',{'full_name':'other/test'})])
def test_ack_wrong_run_blocks(setup,field,value):
    store,pending,grant,port,api=setup
    api.run[field]=value
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    with pytest.raises(gate.GateStop,match='RUN_IDENTITY_CHANGED'): port.recover(req(store,pending))
    assert api.posts==1


def test_ack_recovery_after_restart_and_expiry(setup,monkeypatch):
    store,pending,grant,port,api=setup
    api.read_error=True
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    assert port._paths(req(store,pending))[1].exists()
    api.read_error=False
    reopened=SqliteWorkStore(store.path)
    port=m.GitHubWorkflowDispatchPort(store=reopened,grant=grant,approved_digest=grant.digest,api=api)
    monkeypatch.setattr(m.time,'time',lambda:grant.expires_unix+10)
    count=len(api.calls)
    result=port.recover(req(reopened,pending))
    assert result.state is CapabilityNeedState.SUCCEEDED
    assert api.calls[count:]==[('GET',f'repos/{REPO}/actions/runs/456',None)]
    revision=reopened.snapshot(pending.need.work_id).revision
    count=len(api.calls)
    assert port.recover(req(reopened,pending))==result
    assert len(api.calls)==count and api.posts==1
    assert reopened.snapshot(pending.need.work_id).revision==revision


def test_receipt_before_outcome_recovery(setup):
    store,pending,grant,port,api=setup
    class Interrupted:
        host_id=m.HOST_ID
        def submit(self,request):
            port.submit(request)
            raise RuntimeError('controlled interruption')
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,Interrupted())
    count=len(api.calls)
    reopened=SqliteWorkStore(store.path)
    port=m.GitHubWorkflowDispatchPort(store=reopened,grant=grant,approved_digest=grant.digest,api=api)
    assert port.recover(req(reopened,pending)).state is CapabilityNeedState.SUCCEEDED
    assert len(api.calls)==count and api.posts==1


def test_ack_tamper_blocks(setup):
    store,pending,grant,port,api=setup
    api.read_error=True
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    path=port._paths(req(store,pending))[1]
    saved=json.loads(path.read_bytes()); saved['identity']['grant_digest']='b'*64; path.write_text(json.dumps(saved))
    count=len(api.calls)
    with pytest.raises(gate.GateStop,match='ACK_IDENTITY'): port.recover(req(store,pending))
    assert len(api.calls)==count


def test_api_uses_pinned_transport(monkeypatch,setup):
    calls=[]
    def run(argv,**kwargs):
        calls.append((argv,kwargs)); return SimpleNamespace(returncode=0,stdout='{"workflow_run_id":456}')
    monkeypatch.setattr(m.subprocess,'run',run)
    api=m.GitHubDispatchApi(setup[2])
    assert api.call('POST',f'repos/{REPO}/actions/workflows/123/dispatches',{'ref':'smoke-base','inputs':{'mode':'probe'}})=={'workflow_run_id':456}
    argv,kw=calls[0]
    assert '--hostname' in argv and 'github.com' in argv and 'X-GitHub-Api-Version: 2026-03-10' in argv
    assert kw['input']=='{"inputs":{"mode":"probe"},"ref":"smoke-base"}'
    assert kw.get('shell',False) is False
    with pytest.raises(gate.GateStop): api.call('PUT',f'repos/{REPO}/contents/test.py',{})
    with pytest.raises(gate.GateStop): api.call('POST',f'repos/{REPO}/actions/workflows/123/dispatches',{'ref':'smoke-base','inputs':{'mode':'probe'}})
    with pytest.raises(gate.GateStop): api.call('GET','repos/other/test/actions/runs/456')
    assert len(calls)==1


def test_expiry_during_preflight(setup,monkeypatch):
    store,pending,grant,port,api=setup
    old=api.call
    def call(method,endpoint,body=None):
        result=old(method,endpoint,body)
        if endpoint.endswith('/git/ref/heads/smoke-base'):
            monkeypatch.setattr(m.time,'time',lambda:grant.expires_unix+1)
        return result
    api.call=call
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    assert api.posts==0


@pytest.mark.parametrize('field,value',[('ref','main?x=1'),('workflow_path','../smoke.yml'),('inputs_json','{"mode":true}'),('inputs_json','{ "mode":"probe"}'),('workflow_id',True)])
def test_invalid_grant_fields(setup,field,value):
    with pytest.raises(gate.GateStop): replace(setup[2],**{field:value})


def test_transport_wrong_payload(setup,monkeypatch):
    def deny(*args,**kwargs): pytest.fail('unexpected subprocess')
    monkeypatch.setattr(m.subprocess,'run',deny)
    api=m.GitHubDispatchApi(setup[2])
    with pytest.raises(gate.GateStop): api.call('POST',f'repos/{REPO}/actions/workflows/123/dispatches',{'ref':'main','inputs':{'mode':'probe'}})
    with pytest.raises(gate.GateStop): api.call('POST',f'repos/{REPO}/actions/workflows/999/dispatches',setup[2].payload)

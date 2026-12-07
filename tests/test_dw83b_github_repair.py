"""Real WorkStore + CI observation + DW6 repair; simulated GitHub only."""
import base64
import json
import time
from dataclasses import replace
from urllib.parse import unquote

import pytest

from codexia_manual_agent.capability_core import (
    CapabilityAdmission, CapabilityHostBridge, CapabilityHostPortError, CapabilityHostRequest,
    CapabilityNeed, CapabilityNeedState, project_capability_handoff,
)
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.workflow_core import WorkflowAdmission, WorkflowRun
from tools import dw6_github_pr_gate_v1 as gate, dw6_ci_repair_v1 as legacy
from tools import dw83b_github_ci_observation_v1 as ci
from tools import dw83b_github_repair_v1 as r
from test_dw6_github_pr_gate_v1 import fixture_plan, REPO, BASE
from test_g2_5_capability_host_bridge import _work, _workflow_binding

HEAD='a'*40
NEW='b'*40
WORKER='e9b5d97f-ad3d-4877-90b2-7acc85db46eb'
CONTROLLER='dfb97ebc-b3bf-48ad-bf80-843a0322acee'


class Remote:
    def __init__(self, plan):
        self.plan=plan; self.head=HEAD; self.files={f['path']:f['content'] for f in plan['files']}
        self.calls=[]; self.writes=[]; self.parents={}; self.changed={}
        self.conclusion='failure'; self.fail_write=False; self.fail_compare=False; self.bad_compare=False
        self.base=BASE; self.draft=True; self.extra=False; self.bad_parent=False

    def call(self, method, endpoint, body=None, *, not_found=False):
        self.calls.append((method,endpoint,body,not_found))
        assert endpoint.startswith('repos/'+REPO+'/')
        suffix=endpoint[len('repos/'+REPO+'/'):]
        if method=='GET':
            if suffix=='pulls/58':
                return {'number':58,'state':'open','draft':self.draft,'merged_at':None,
                    'changed_files':len(self.files)+int(self.extra),
                    'head':{'sha':self.head,'ref':self.plan['branch'],'repo':{'full_name':REPO}},
                    'base':{'sha':self.base,'ref':self.plan['base_branch'],'repo':{'full_name':REPO}}}
            if suffix=='git/ref/heads/'+self.plan['branch']:
                return {'object':{'sha':self.head}}
            if suffix.startswith('actions/runs?'):
                return {'total_count':1,'workflow_runs':[{'id':123,'head_sha':HEAD,'event':'pull_request',
                   'status':'completed','conclusion':self.conclusion,'pull_requests':[{'number':58}]}]}
            if suffix=='actions/runs/123/jobs?per_page=100':
                return {'total_count':1,'jobs':[{'name':'Python','steps':[{'name':'Ruff','conclusion':'failure'}]}]}
            if suffix.startswith('contents/'):
                path,_,ref=suffix.removeprefix('contents/').partition('?ref=')
                if unquote(ref)==self.plan['base_branch']:
                    assert not_found; return None
                assert unquote(ref)==self.plan['branch']
                raw=self.files[unquote(path)].encode()
                return {'encoding':'base64','content':base64.b64encode(raw).decode(),'sha':legacy._sha_blob(raw)}
            if suffix.startswith('git/commits/'):
                return {'parents':[{'sha':'c'*40 if self.bad_parent else self.parents[suffix.split('/')[-1]], 'url':'example'}]}
            if suffix==f'compare/{HEAD}...{self.head}':
                if self.fail_compare: raise OSError('readback unavailable')
                files=[{'filename':p,'sha':b,'status':'modified'} for p,b in self.changed.items()]
                if self.bad_compare: files.append({'filename':'extra','sha':'0'*40,'status':'added'})
                return {'status':'ahead','base_commit':{'sha':HEAD},'merge_base_commit':{'sha':HEAD},'files':files}
        if method=='PUT' and suffix.startswith('contents/'):
            p=unquote(suffix.removeprefix('contents/'))
            assert body['branch']==self.plan['branch'] and body['sha']==legacy._sha_blob(self.files[p].encode())
            self.files[p]=base64.b64decode(body['content']).decode(); self.writes.append(p)
            next_head=NEW if len(self.writes)==1 else 'd'*40
            self.parents[next_head]=self.head; self.head=next_head
            self.changed[p]=legacy._sha_blob(self.files[p].encode())
            if self.fail_write: raise OSError('lost acknowledgement')
            return {'commit':{'sha':self.head},'content':{'sha':self.changed[p]}}
        pytest.fail((method,suffix))


@pytest.fixture
def setup(tmp_path, request):
    plan=fixture_plan(); digest=plan['plan_sha256']; p,receipt,_=gate._state_paths(tmp_path,digest)
    gate._write_new(p,plan); gate._write_new(receipt,{'plan_sha256':digest,'phase':'draft_pr_created',
        'pr_number':58,'url':f'https://github.com/{REPO}/pull/58'})
    store=SqliteWorkStore(tmp_path/'work.sqlite'); snap=store.create(_work()); wid=snap.work.work_id
    workflow=WorkflowAdmission(store).admit_start(WorkflowRun.create(snapshot=snap,binding=_workflow_binding()))
    api=Remote(plan); params=dict(repository=REPO,plan_sha256=digest,pr_number=58,head_sha=HEAD)
    cn=CapabilityNeed.create(workflow=workflow,snapshot=store.snapshot(wid),binding=ci.BINDING,operation=ci.OPERATION,parameters=params)
    cp=CapabilityAdmission(store).admit_need(cn)
    observed=CapabilityHostBridge(store).dispatch_once(cp,ci.GitHubCIObservationPort(store=store,
        scope=ci.ObservationScope(work_id=wid,need_digest=cn.need_digest,**params),gate_directory=tmp_path,api=api))
    assert observed.outcome.observation['ci']['status']=='CI_FAILED'
    path=next(iter(api.files)); old=api.files[path]
    edits=[{'path':path,'old':old,'new':old+'# fixed\n'}]
    if getattr(request,'param',False):
        path2=next(p for p in api.files if p!=path); old2=api.files[path2]
        edits.append({'path':path2,'old':old2,'new':old2+'# fixed too\n'})
    text=json.dumps({'base_sha':HEAD,'edits':edits,'summary':'repair'})
    args=dict(directory=tmp_path,repository=REPO,source_plan_sha256=digest,pr_number=58,head_sha=HEAD,
              ci_outcome_id=observed.outcome.outcome_id,worker_text=text,worker_id=WORKER,controller_id=CONTROLLER,api=api)
    repair_plan=r.prepare_repair_plan(**args)
    params=dict(repository=REPO,source_plan_sha256=digest,repair_plan_sha256=repair_plan['plan_sha256'],
                pr_number=58,head_sha=HEAD,ci_need_id=cn.need_id,ci_outcome_id=observed.outcome.outcome_id)
    # Workflow snapshot must reflect the latest chronology.
    from codexia_manual_agent.workflow_core import project_workflow_run
    workflow=project_workflow_run(store.events(wid),cn.workflow_run_id)
    n=CapabilityNeed.create(workflow=workflow,snapshot=store.snapshot(wid),binding=r.BINDING,operation=r.OPERATION,parameters=params)
    pending=CapabilityAdmission(store).admit_need(n)
    grant=r.RepairGrant(work_id=wid,need_digest=n.need_digest,store_path=str(store.path.resolve()),
        gate_directory=str(tmp_path.resolve()),expires_unix=int(time.time())+600,**params)
    port=r.GitHubCIRepairPort(store=store,grant=grant,approved_digest=grant.digest,worker_text=text,
        worker_id=WORKER,controller_id=CONTROLLER,api=api)
    api.calls.clear()
    return store,pending,port,api


def request_for(store,pending):
    return CapabilityHostRequest(handoff=project_capability_handoff(store.events(pending.need.work_id),pending.need.need_id),need=pending)


def test_success_and_idempotence(setup):
    store,pending,port,api=setup
    result=CapabilityHostBridge(store).dispatch_once(pending,port)
    assert result.state is CapabilityNeedState.SUCCEEDED
    assert result.outcome.observation['head_sha']==NEW
    assert result.outcome.observation['ci_verified'] is False
    assert result.outcome.observation['completion_authorized'] is False
    assert len(api.writes)==1
    count=len(api.calls); rev=store.snapshot(pending.need.work_id).revision
    assert port.recover(request_for(store,pending))==result
    assert CapabilityHostBridge(store).dispatch_once(pending,port)==result
    assert len(api.calls)==count and store.snapshot(pending.need.work_id).revision==rev


@pytest.mark.parametrize('field,value',[('conclusion','success'),('head','c'*40),('base','c'*40),('draft',False),('extra',True)])
def test_stale_or_wrong_remote_blocks(setup,field,value):
    store,pending,port,api=setup; setattr(api,field,value)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    assert not api.writes


@pytest.mark.parametrize('field,value',[('worker_text','{}'),('controller_id',WORKER),('worker_id',CONTROLLER)])
def test_wrong_proposal_blocks(setup,field,value):
    store,pending,port,api=setup; setattr(port,field,value)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    assert not api.writes


def test_wrong_grant(setup):
    store,pending,port,api=setup
    with pytest.raises(gate.GateStop,match='EXACT_HOST_APPROVAL'):
        r.GitHubCIRepairPort(store=store,grant=port.grant,approved_digest='0'*64,
            worker_text=port.worker_text,worker_id=WORKER,controller_id=CONTROLLER,api=api)
    assert not api.calls


def test_expired(setup,monkeypatch):
    store,pending,port,api=setup
    monkeypatch.setattr(r.time,'time',lambda:port.grant.expires_unix+1)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    assert not api.calls


@pytest.mark.parametrize('field',['fail_write','bad_parent'])
def test_uncertain_write_not_replayed(setup,field):
    store,pending,port,api=setup; setattr(api,field,True)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    count=len(api.calls); req=request_for(store,pending)
    with pytest.raises(gate.GateStop,match='REPAIR_RECEIPT_NOT_FINAL'): port.recover(req)
    with pytest.raises(gate.GateStop): port.submit(req)
    assert CapabilityHostBridge(store).dispatch_once(pending,port).state is CapabilityNeedState.PENDING
    assert len(api.calls)==count and len(api.writes)==1


def test_readback_recovery_after_expiry(setup,monkeypatch):
    store,pending,port,api=setup; api.fail_compare=True
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    api.fail_compare=False
    port.store=SqliteWorkStore(store.path)
    monkeypatch.setattr(r.time,'time',lambda:port.grant.expires_unix+1)
    req=request_for(port.store,pending); result=port.recover(req)
    assert result.state is CapabilityNeedState.SUCCEEDED and len(api.writes)==1
    count=len(api.calls); assert port.recover(req)==result and len(api.calls)==count


def test_bad_compare_blocks_outcome(setup):
    store,pending,port,api=setup; api.bad_compare=True
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    with pytest.raises(gate.GateStop,match='REPAIR_COMPARE_FILES_MISMATCH'): port.recover(request_for(store,pending))
    assert len(api.writes)==1


def test_receipt_recovery_without_remote(setup):
    store,pending,port,api=setup
    class Interrupt:
        host_id=port.host_id
        def submit(self,request):
            port.submit(request); raise RuntimeError('after receipt')
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,Interrupt())
    count=len(api.calls)
    assert port.recover(request_for(store,pending)).state is CapabilityNeedState.SUCCEEDED
    assert len(api.calls)==count


def test_source_receipt_digest_change_blocks(setup):
    store,pending,port,api=setup
    _,receipt,_=gate._state_paths(port.directory,port.grant.source_plan_sha256)
    data=json.loads(receipt.read_bytes()); data['untrusted']='changed'
    receipt.write_text(json.dumps(data),encoding='utf-8')
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    assert not api.calls


def test_exact_write_fence(setup):
    store,pending,port,api=setup
    plan=r.prepare_repair_plan(directory=port.directory,repository=REPO,
        source_plan_sha256=port.grant.source_plan_sha256,pr_number=58,head_sha=HEAD,
        ci_outcome_id=port.grant.ci_outcome_id,worker_text=port.worker_text,worker_id=WORKER,controller_id=CONTROLLER,api=api)
    guarded=r._RepairApi(api,plan,lambda: None,lambda: None,BASE)
    for method,endpoint,body in [('POST','repos/'+REPO+'/pulls',{}),
        ('PUT',guarded.expected[0][0],{**guarded.expected[0][1],'branch':'main'}),
        ('GET','repos/other/repo/pulls/1',None)]:
        with pytest.raises(gate.GateStop): guarded.call(method,endpoint,body)
    assert not api.writes


def test_noop_plan_rejected(setup):
    store,pending,port,api=setup
    path=next(iter(api.files)); old=api.files[path]
    text=json.dumps({'base_sha':HEAD,'edits':[{'path':path,'old':old,'new':old+'# temp\n'},
                   {'path':path,'old':old+'# temp\n','new':old}],'summary':'noop'})
    with pytest.raises(gate.GateStop,match='REPAIR_EMPTY_OR_NOOP'):
        r.prepare_repair_plan(directory=port.directory,repository=REPO,source_plan_sha256=port.grant.source_plan_sha256,
            pr_number=58,head_sha=HEAD,ci_outcome_id=port.grant.ci_outcome_id,worker_text=text,worker_id=WORKER,
            controller_id=CONTROLLER,api=api)
    assert not api.writes


def test_drift_at_first_write_fence(setup,monkeypatch):
    store,pending,port,api=setup
    original=r._RepairApi.call
    def drift(self,method,endpoint,body=None,**kwargs):
        if method=='PUT': api.base='c'*40
        return original(self,method,endpoint,body,**kwargs)
    monkeypatch.setattr(r._RepairApi,'call',drift)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    assert not api.writes
    with pytest.raises((OSError,gate.GateStop)): port.recover(request_for(store,pending))


def test_repair_effect_fence_required(setup):
    store,pending,port,api=setup; api.fail_compare=True
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    req=request_for(store,pending); port._paths(req)[1].unlink(); count=len(api.calls)
    with pytest.raises(OSError): port.recover(req)
    assert len(api.calls)==count and len(api.writes)==1


@pytest.mark.parametrize('setup',[True],indirect=True)
def test_two_file_repair_exact_chain(setup):
    store,pending,port,api=setup
    result=CapabilityHostBridge(store).dispatch_once(pending,port)
    assert result.state is CapabilityNeedState.SUCCEEDED
    assert result.outcome.observation['head_sha']=='d'*40
    assert len(api.writes)==2 and api.parents=={NEW:HEAD,'d'*40:NEW}
    assert len(result.outcome.observation['files'])==2


@pytest.mark.parametrize('setup',[True],indirect=True)
def test_second_write_expired_stops_without_replay(setup,monkeypatch):
    store,pending,port,api=setup
    monkeypatch.setattr(r.time,'time',lambda:port.grant.expires_unix+1 if api.writes else port.grant.expires_unix-1)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(pending,port)
    assert len(api.writes)==1
    count=len(api.calls)
    with pytest.raises(gate.GateStop,match='REPAIR_RECEIPT_NOT_FINAL'): port.recover(request_for(store,pending))
    assert len(api.calls)==count

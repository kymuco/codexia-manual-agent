import json,time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from dataclasses import replace
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.capability_core import project_capability_needs, CapabilityHostPortError
from codexia_manual_agent.artifact_core import project_artifact_refs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
from tools import dw84_unified_research_v1 as u, dw84_delegated_probe_pack_v1 as p, dw84_development_publication_v1 as dev, dw84_host_composition_v1 as h
from tools import dw83b_github_publication_v1 as pub, dw83b_github_ci_observation_v1 as ci, dw83b_github_repair_v1 as rep, dw6_github_pr_gate_v1 as gate
from tools import dw83c_workflow_dispatch_v1 as d, dw83c_run_observation_v1 as o, dw83c_artifact_evidence_v1 as a
from test_dw83b_github_publication import Remote as PublicationRemote, HEAD
import test_dw83b_github_repair as repair_fixture
from test_dw6_github_pr_gate_v1 import REPO, BASE, SRC_PATH, TEST_PATH
from test_dw83c_workflow_dispatch import FakeApi, PARAMS, REPO as PROBE_REPO, HEAD as PROBE_HEAD
from test_dw83c_run_observation import Api
from test_dw83c_artifact_evidence import ArtifactApi, make_zip

@pytest.fixture
def setup(tmp_path,monkeypatch,request):
    separate=getattr(request,'param',False)
    base_branch='codexia/research-base' if separate else 'main'
    workflow_head='9'*40 if separate else BASE
    monkeypatch.setattr(repair_fixture,'HEAD',HEAD)
    scope=dev.DevelopmentScope(REPO,base_branch,BASE,tuple(sorted((SRC_PATH,TEST_PATH))),max_observations=8)
    candidates=[dict(PARAMS,repository=REPO,ref='main',head_sha=workflow_head,inputs_json=p.canonical(dict(mode=mode,source_sha=u.SENTINEL))) for mode in ('probe','followup')]
    probe=p.ProbeScope(p.canonical(candidates),'result',max_observations=2)
    provider=u.UnifiedProvider(scope,probe,**(dict(role_format=u.decoder.ESCAPE,deployment_mode=u.SPLIT_MAIN) if separate else {})); store=SqliteWorkStore(tmp_path/'work.sqlite'); wid=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider).start(objective='Develop and evaluate bounded code.',source_id='unified')['work']['work_id']
    grant=u.UnifiedGrant.for_work(store,wid,provider,worker_conversation=str(uuid4()),worker_parent=str(uuid4()),controller_conversation=str(uuid4()),controller_parent=str(uuid4()),max_observations=8,expires_unix=int(time.time())+600)
    mode=SimpleNamespace(first='failure',second='success',lost=False,wrong_source=False,workflow_drift=False,stop=False,choices=[0,1])
    sends=[]; prompts=[]; remotes=[]; repairs=[]; dispatches=[]; observed=[]; artifacts=[]
    class Transport:
        def __init__(self,role): self.role=role; self.ids=[]
        def send_once(self,child,prompt):
            ctx=json.loads(json.loads(prompt)['context']); prompts.append(ctx); sends.append(child); self.ids.append(str(uuid4()))
            if self.role==p.CONTROLLER: out=p.canonical(dict(worker_sha256=ctx['worker_sha256'],decision='approve',rationale='reviewed'))
            elif ctx['schema']=='codexia.unified-research-context.v1': out=p.canonical(dict(choice=None if mode.stop else mode.choices[ctx['round']-1],rationale='compare exact source'))
            elif ctx.get('phase')=='repair': out=p.canonical(dict(base_sha=HEAD,edits=[dict(path=TEST_PATH,old='return 3',new='return 4')],summary='repair'))
            else: out=p.canonical(dict(base_sha=BASE,files=[dict(path=TEST_PATH,content='def result():\n    return 3\n')],rationale='bounded code'))
            return VerifiedTurn(child.conversation_id,child.parent_message_id,str(uuid4()),self.ids[-1],p.sha(prompt),p.sha(out),out,'stop')
    ts={k:Transport(k) for k in (p.WORKER,p.CONTROLLER)}
    class RepairRemote(repair_fixture.Remote):
        def call(self,method,endpoint,body=None,*,not_found=False):
            if 'actions/runs?' in endpoint:
                self.calls.append((method,endpoint,body,not_found)); return dict(total_count=1,workflow_runs=[dict(id=123 if self.head==HEAD else 124,head_sha=self.head,event='pull_request',status='completed',conclusion=mode.first if self.head==HEAD else mode.second,pull_requests=[dict(number=58)])])
            if 'actions/runs/124/jobs?' in endpoint:
                self.calls.append((method,endpoint,body,not_found)); return dict(total_count=1,jobs=[dict(name='Python',steps=[dict(name='pytest',conclusion='failure')])])
            return super().call(method,endpoint,body,not_found=not_found)
    class SplitPublication(PublicationRemote):
        def call(self,method,endpoint,body=None,*,not_found=False):
            if separate and method=='GET' and endpoint.endswith('/git/ref/heads/'+base_branch):
                self.calls.append((method,endpoint,body,not_found)); return dict(object=dict(sha=BASE))
            if separate and method=='POST' and endpoint.endswith('/pulls'):
                assert body['base']==base_branch
                result=super().call(method,endpoint,dict(body,base='main'),not_found=not_found)
                self.calls[-1]=(method,endpoint,body,not_found); return result
            result=super().call(method,endpoint,body,not_found=not_found)
            if separate and method=='GET' and '/pulls/58' in endpoint and self.pr_created: result['base']['ref']=base_branch
            return result
    def publish(child):
        remote=SplitPublication(gate._read_plan(Path(child.gate_directory),child.plan_sha256)); remotes.append(remote); return remote
    def repair_api(_):
        if not repairs: repairs.append(RepairRemote(remotes[0].plan))
        repairs[0].fail_write=mode.lost; return repairs[0]
    class Dispatch(FakeApi):
        def __init__(self,child,i):
            super().__init__(); self.child=child; self.rid=456+i; self.response={'workflow_run_id':self.rid}; self.run.update(id=self.rid,head_sha=workflow_head,head_branch='main',repository={'full_name':REPO},head_repository={'full_name':REPO})
        def call(self,method,endpoint,body=None):
            if method=='POST':
                assert body==dict(ref='main',inputs=json.loads(self.child.inputs_json)); assert body['inputs']['source_sha']==repairs[0].head
                return super().call(method,endpoint.replace(REPO,PROBE_REPO),{'ref':'smoke-base','inputs':{'mode':'probe'}})
            if endpoint==f'repos/{REPO}': return dict(full_name=REPO,archived=False)
            if endpoint.endswith('/git/ref/heads/main'): return dict(object={'sha':'0'*40 if mode.workflow_drift else workflow_head})
            return super().call(method,endpoint.replace(REPO,PROBE_REPO).replace(workflow_head,PROBE_HEAD).replace('/runs/'+str(self.rid),'/runs/456'),body)
    class Obs(Api):
        def __init__(self,run): super().__init__(run); self.jobs['jobs'][0].update(run_id=run['id'],head_sha=workflow_head)
        def call(self,method,endpoint,body=None): return super().call(method,endpoint.replace(REPO,PROBE_REPO).replace('/runs/'+str(self.run['id']),'/runs/456'))
    class Art(ArtifactApi):
        def __init__(self,run):
            super().__init__(run); self.run['repository']['full_name']=REPO; self.run['head_repository']['full_name']=REPO
        def call(self,method,endpoint,body=None): return super().call(method,endpoint.replace(REPO,PROBE_REPO).replace('/runs/'+str(self.run['id']),'/runs/456'))
    def dispatch(child):
        remote=Dispatch(child,len(dispatches)); dispatches.append(remote); obs=Obs(remote.run); observed.append(obs); art=Art(obs.run); art.item['workflow_run'].update(id=remote.rid,head_sha=workflow_head,head_branch='main'); art.update_zip(make_zip([('report.json',p.canonical(dict(source_sha='0'*40 if mode.wrong_source else repairs[0].head,run_id=remote.rid,run_attempt=1,measurement=17+len(dispatches))).encode())])); artifacts.append(art); return remote
    apis={pub.OPERATION:publish,ci.OPERATION:repair_api,u.r.preview.OPERATION:repair_api,rep.OPERATION:repair_api,d.OPERATION:dispatch,o.OPERATION:lambda child:observed[child.run_id-456],a.OPERATION:lambda child:artifacts[child.run_id-456]}
    def admit(gr=grant): return u.UnifiedAuthority.admit(store,provider,gr,approved_digest=gr.digest)
    def drive(auth): return u.UnifiedDriver(auth,transports=ts,apis=apis).drive(max_steps=64)
    return SimpleNamespace(scope=scope,probe=probe,provider=provider,store=store,wid=wid,grant=grant,mode=mode,sends=sends,prompts=prompts,ts=ts,remotes=remotes,repairs=repairs,dispatches=dispatches,artifacts=artifacts,admit=admit,drive=drive)

def test_repair_then_two_experiments(setup):
    s=setup; auth=s.admit(); out=s.drive(auth); assert out['reason']=='quiescent'; assert len(s.sends)==8 and len(s.repairs[0].writes)==1 and len(s.dispatches)==2
    assert [x.posts for x in s.dispatches]==[1,1]
    ev=s.store.events(s.wid); assert len(project_artifact_refs(ev))==2 and project_work_completion(ev) is None
    ctx=[x for x in s.prompts if x['schema']=='codexia.unified-research-context.v1']; assert ctx[0]['development']['source_sha']==repair_fixture.NEW and ctx[2]['observations'][-1]['data']['report_json_text']
    for t in s.ts.values(): assert len(t.ids)==4
    assert s.drive(u.UnifiedAuthority(SqliteWorkStore(s.store.path),s.provider,s.grant))['reason']=='quiescent'; assert s.store.events(s.wid)==ev

def test_no_repair_then_research_stop(setup):
    s=setup;s.mode.first='success';s.mode.stop=True; assert s.drive(s.admit())['reason']=='quiescent'; assert len(s.sends)==3 and not s.dispatches and not s.repairs[0].writes

def test_failed_repair_blocks_research(setup):
    s=setup;s.mode.second='failure'; assert s.drive(s.admit())['reason']=='quiescent'; assert len(s.sends)==4 and not s.dispatches

def test_wrong_source_report_blocks_continuation(setup):
    s=setup;s.mode.wrong_source=True; auth=s.admit()
    with pytest.raises(CapabilityHostPortError): s.drive(auth)
    assert len(s.dispatches)==1 and len(s.sends)==6 and s.drive(auth)['reason']=='recovery_required'

def test_shared_budget_blocks_dispatch(setup):
    s=setup; auth=s.admit(replace(s.grant,max_observations=2)); assert s.drive(auth)['reason']=='observation_budget_exhausted'; assert not s.dispatches

def test_template_outside_scope(setup):
    s=setup; c=s.probe.candidates;c[0]['inputs_json']=p.canonical(dict(mode='probe',source_sha='0'*40))
    with pytest.raises(p.PackStop,match='TEMPLATE'): u.UnifiedProvider(s.scope,replace(s.probe,candidates_json=p.canonical(c)))

def test_ci_receipt_missing_blocks_research(setup):
    s=setup; auth=s.admit(); s.mode.first='success'
    # Stop at canonical CI success, before first research role is requested.
    host=h.ComposedWorkHost(store=s.store,selector=s.provider.selector,plugin_service=s.provider,instructions=s.provider,context=u.UnifiedContext(s.store,s.wid,s.provider))
    # Drive exact short segments until CI success. No new authority on restart.
    driver=u.UnifiedDriver(auth,transports=s.ts,apis={})
    # Use the fixture's original driver with a temporary finite bound via the class method.
    original=u.UnifiedDriver.drive
    def short(self,*,max_steps): return original(self,max_steps=3)
    from unittest.mock import patch
    with patch.object(u.UnifiedDriver,'drive',short):
        for _ in range(20):
            s.drive(auth)
            caps=project_capability_needs(s.store.events(s.wid))
            if caps and u.passed(caps): break
    assert u.passed(caps) and len(s.sends)==2
    last=caps[-1]; scope=ci.ObservationScope(work_id=s.wid,need_digest=last.need.need_digest,**dict(last.need.parameters))
    ev=s.store.events(s.wid); old=u.CapabilityHostRequest(need=u.CapabilityNeedSnapshot(last.need,u.CapabilityNeedState.PENDING,None),handoff=u.project_capability_handoff(ev,last.need.need_id))
    port=ci.GitHubCIObservationPort(store=s.store,scope=scope,gate_directory=auth.directory,api=None); port._paths(old)[1].unlink()
    with pytest.raises(FileNotFoundError): s.drive(auth)
    assert len(s.sends)==2 and not s.dispatches

def test_no_repair_exact_head(setup):
    s=setup; s.mode.first='success'; s.mode.choices=[0,None]
    auth=s.admit(); assert s.drive(auth)['reason']=='quiescent'; assert len(s.dispatches)==1 and s.dispatches[0].posts==1 and not s.repairs[0].writes
    assert json.loads(s.dispatches[0].child.inputs_json)['source_sha']==HEAD

import json
import time
from dataclasses import replace
from types import SimpleNamespace
import pytest
from codexia_manual_agent.artifact_core import project_artifact_refs
from codexia_manual_agent.completion_core import project_work_completion, project_admitted_completion_claims
from codexia_manual_agent.evidence_core import project_evidence_refs
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
from tools import dw84_probe_completion_v1 as m, dw84_delegated_probe_pack_v1 as p, dw84_goal_authority_v1 as g, dw84_host_composition_v1 as h
from tools import dw83c_workflow_dispatch_v1 as d, dw83c_run_observation_v1 as o, dw83c_artifact_evidence_v1 as a
from test_dw83c_workflow_dispatch import FakeApi, PARAMS, HEAD
from test_dw83c_run_observation import Api
from test_dw83c_artifact_evidence import ArtifactApi, make_zip
from test_dw84_delegated_probe_pack import worker, controller

@pytest.fixture
def setup(tmp_path):
    store=SqliteWorkStore(tmp_path/'work.sqlite'); provider=m.VerifiedProbeProvider(p.ProbeScope(p.canonical([PARAMS]),'result'))
    wid=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider).start(objective=m.OBJECTIVE,source_id='verified')['work']['work_id']
    grant=g.GoalGrant.for_work(store,wid,provider,worker_conversation='worker-chat',worker_parent='worker-seed',controller_conversation='controller-chat',controller_parent='controller-seed',max_observations=2,expires_unix=int(time.time())+600)
    auth=g.GoalAuthority.admit(store,provider,grant,approved_digest=grant.digest)
    remote=FakeApi(); obs=Api(remote.run); obs.jobs['jobs'][0]['name']='compute'; art=ArtifactApi(obs.run); sends=[]
    report=dict(schema='codexia.dw83c4.remote-smoke.v1',values=list(range(1,11)),sum_of_squares=385,head_sha=HEAD,run_id=456,run_attempt=1)
    def update(**kw): art.update_zip(make_zip([('report.json',(json.dumps({**report,**kw},sort_keys=True)+'\n').encode())]))
    update()
    class Transport:
        def __init__(self,text): self.text=text
        def send_once(self,grant,prompt):
            sends.append(grant); return VerifiedTurn(grant.conversation_id,grant.parent_message_id,'user','assistant',p.sha(prompt),p.sha(self.text),self.text,'stop')
    transports={p.WORKER:Transport(worker()),p.CONTROLLER:Transport(controller(worker()))}
    apis={d.OPERATION:lambda _:remote,o.OPERATION:lambda _:obs,a.OPERATION:lambda _:art}
    def drive(authority=auth,**kw): return m.VerifiedProbe(authority,transports=transports,apis=apis).drive(**kw)
    return SimpleNamespace(store=store,provider=provider,wid=wid,auth=auth,grant=grant,remote=remote,obs=obs,art=art,sends=sends,transports=transports,apis=apis,drive=drive,update=update)

def test_native_completion_and_idempotence(setup):
    s=setup; result=s.drive(max_steps=64); ev=s.store.events(s.wid); assert s.store.snapshot(s.wid).state is WorkState.COMPLETED
    assert len(project_artifact_refs(ev))==len(project_evidence_refs(ev))==len(project_admitted_completion_claims(ev))==1
    assert project_work_completion(ev) is not None
    assert len(s.sends)==2 and s.remote.posts==1 and len(s.art.calls)==4
    assert s.drive(g.GoalAuthority(s.store,s.provider,s.grant),max_steps=64)['reason']=='terminal_non_yield'
    assert s.store.events(s.wid)==ev and s.remote.posts==1 and len(s.art.calls)==4

@pytest.mark.parametrize('bad',[{'sum_of_squares':384},{'run_id':457},{'run_attempt':2},{'head_sha':'b'*40},{'values':[1,2]}])
def test_wrong_report_not_completed(setup,bad):
    s=setup; s.update(**bad)
    with pytest.raises(p.PackStop,match='DOMAIN_REPORT_MISMATCH'): s.drive(max_steps=64)
    ev=s.store.events(s.wid); assert project_work_completion(ev) is None and not project_admitted_completion_claims(ev)
    assert s.remote.posts==1 and len(s.art.calls)==4
    with pytest.raises(p.PackStop,match='DOMAIN_REPORT_MISMATCH'): s.drive(max_steps=64)
    assert s.store.events(s.wid)==ev and len(s.art.calls)==4

def test_failure_no_completion(setup):
    s=setup; s.obs.run['conclusion']='failure'; s.obs.jobs['jobs'][0]['conclusion']='failure'
    assert s.drive(max_steps=64)['reason']=='quiescent'
    assert not s.art.calls and project_work_completion(s.store.events(s.wid)) is None

def test_reject_no_completion(setup):
    s=setup; s.transports[p.CONTROLLER].text=controller(worker(),'reject')
    assert s.drive(max_steps=64)['reason']=='quiescent'
    assert not s.remote.calls and project_work_completion(s.store.events(s.wid)) is None

def test_local_bytes_changed_blocks_completion(setup):
    s=setup; assert g.AuthorizedProbe(s.auth,transports=s.transports,apis=s.apis).drive(max_steps=64)['reason']=='quiescent'
    archive=next(s.store.path.parent.glob('*.github-artifact-evidence-v1/*.zip'))
    archive.write_bytes(b'bad')
    with pytest.raises(a.gate.GateStop,match='ARTIFACT_BYTES_MISMATCH'): s.drive(max_steps=64)
    assert project_work_completion(s.store.events(s.wid)) is None and len(s.art.calls)==4

def test_local_registration_bounded_resume(setup):
    s=setup; g.AuthorizedProbe(s.auth,transports=s.transports,apis=s.apis).drive(max_steps=64)
    assert s.drive(max_steps=1)['reason']=='bound_exhausted'; ev=s.store.events(s.wid)
    assert len(project_artifact_refs(ev))==1 and not project_evidence_refs(ev)
    assert s.drive(max_steps=1)['reason']=='bound_exhausted'; ev=s.store.events(s.wid)
    assert len(project_evidence_refs(ev))==1 and project_work_completion(ev) is None
    s.drive(max_steps=64); assert project_work_completion(s.store.events(s.wid)) is not None and len(s.art.calls)==4 and s.remote.posts==1

def test_old_pack_grant_not_reusable(setup):
    s=setup
    with pytest.raises(g.AuthorityStop,match='PACK_CHANGED'): g.GoalAuthority(s.store,p.ProbeProvider(s.provider.scope),s.grant)

def test_resume_after_admitted_claim(setup):
    s=setup; g.AuthorizedProbe(s.auth,transports=s.transports,apis=s.apis).drive(max_steps=64)
    s.drive(max_steps=2)
    s.drive(max_steps=1)
    ev=s.store.events(s.wid); assert len(project_admitted_completion_claims(ev))==1 and project_work_completion(ev) is None
    reopened=g.GoalAuthority(SqliteWorkStore(s.store.path),s.provider,s.grant)
    s.drive(reopened,max_steps=1)
    assert project_work_completion(s.store.events(s.wid)) is not None and s.remote.posts==1 and len(s.art.calls)==4

def test_criterion_rejects_inexact_claim(setup):
    from codexia_manual_agent.completion_core import CompletionClaim, CompletionCriterionContext
    from codexia_manual_agent.workflow_core import project_workflow_runs
    from codexia_manual_agent.pack_core import project_workflow_pack_binding
    s=setup; g.AuthorizedProbe(s.auth,transports=s.transports,apis=s.apis).drive(max_steps=64)
    s.drive(max_steps=2)
    ev=s.store.events(s.wid); wf=project_workflow_runs(ev)[0]; pin=project_workflow_pack_binding(ev,wf.run.workflow_run_id); snap=s.store.snapshot(s.wid)
    claim=CompletionClaim.create(snapshot=snap,workflow=wf,pack_binding=pin,summary=m.SUMMARY,artifact_refs=project_artifact_refs(ev),evidence_refs=())
    c=CompletionCriterionContext(claim=claim,work=snap,workflow=wf,pack_binding=pin,capabilities=project_capability_needs(ev))
    assert not s.provider.codexia_completion_criterion(wf.run.binding.to_dict()).evaluate(c).accepted
    assert project_work_completion(ev) is None

def test_extra_file_rejected(setup):
    s=setup; import io,zipfile
    with zipfile.ZipFile(io.BytesIO(s.art.raw)) as z: raw=z.read('report.json')
    s.art.update_zip(make_zip([('report.json',raw),('extra.txt',b'unexpected')]))
    with pytest.raises(p.PackStop,match='DOMAIN_REPORT_MISMATCH'): s.drive(max_steps=64)
    assert project_work_completion(s.store.events(s.wid)) is None

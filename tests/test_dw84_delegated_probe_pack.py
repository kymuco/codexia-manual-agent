"""Native Pack, exact requests, real persistent cognition and remote ports; fake transports."""
import json
import time
from dataclasses import replace
from types import SimpleNamespace
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.role_core import project_role_runs,project_cognition_handoffs
from codexia_manual_agent.capability_core import project_capability_needs,project_capability_handoffs
from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnGrant,SingleTurnCognitionAuthority,PersistentCognitionPort,VerifiedTurn,PORT_ID
from tools import dw84_delegated_probe_pack_v1 as p, dw84_host_composition_v1 as h
from tools import dw83c_workflow_dispatch_v1 as d,dw83c_run_observation_v1 as o,dw83c_artifact_evidence_v1 as a
from test_dw83c_workflow_dispatch import FakeApi,PARAMS
from test_dw83c_run_observation import Api
from test_dw83c_artifact_evidence import ArtifactApi

@pytest.fixture
def setup(tmp_path):
    store=SqliteWorkStore(tmp_path/'work.sqlite'); scope=p.ProbeScope(p.canonical([PARAMS]),'result',max_observations=2)
    provider=p.ProbeProvider(scope); remote=FakeApi(); obs=Api(remote.run); artifact=ArtifactApi(obs.run)
    approvals={}; ports={}; sends=[]
    def df(n):
        g=approvals.get(n.need.need_digest)
        return None if g is None else d.GitHubWorkflowDispatchPort(store=store,grant=g,approved_digest=g.digest,api=remote)
    def of(n): return o.GitHubRunObservationPort(store=store,scope=o.RunObservationScope(work_id=n.need.work_id,need_digest=n.need.need_digest,store_path=str(store.path.resolve()),**dict(n.need.parameters)),api=obs)
    def af(n): return a.GitHubArtifactEvidencePort(store=store,scope=a.ArtifactEvidenceScope(work_id=n.need.work_id,need_digest=n.need.need_digest,store_path=str(store.path.resolve()),**dict(n.need.parameters)),api=artifact)
    routes=tuple(h.CapabilityRoute(m.BINDING,m.OPERATION,m.HOST_ID,f) for m,f in ((d,df),(o,of),(a,af)))
    start=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider)
    wid=start.start(objective='Evaluate a bounded remote probe',source_id='probe')['work']['work_id']
    def host(prov=provider):
        return h.ComposedWorkHost(store=store,selector=prov.selector,plugin_service=prov,capability_routes=routes,cognition_routes=tuple(h.CognitionRoute(r,PORT_ID,lambda role:ports.get(role.request_id)) for r in prov.roles),instructions=prov,context=p.ProbeContext(store,wid,prov))
    def send(text):
        req=p.prepare_role_request(store,wid,provider)
        role=project_role_runs(store.events(wid))[-1]
        assert p.prepare_role_request(store,wid,provider)==req
        g=SingleTurnGrant.for_request(req,role_id=role.run.binding.role_id,conversation_id=role.run.binding.role_id,parent_message_id='prior',expires_unix=int(time.time())+600)
        path=SingleTurnCognitionAuthority.ledger_path(store,req.request_id)
        authority=SingleTurnCognitionAuthority.admit(path,store,g,approved_digest=g.digest)
        class Transport:
            def send_once(self,grant,prompt):
                sends.append((grant,prompt)); return VerifiedTurn(grant.conversation_id,grant.parent_message_id,'user','assistant',p.sha(prompt),p.sha(text),text,'stop')
        ports[req.request_id]=PersistentCognitionPort(authority,Transport())
        return host().drive(wid,max_steps=64)
    def approve_dispatch():
        n=project_capability_needs(store.events(wid))[0].need
        approvals[n.need_digest]=d.DispatchGrant(work_id=wid,need_digest=n.need_digest,store_path=str(store.path.resolve()),expires_unix=int(time.time())+600,**dict(n.parameters))
    return SimpleNamespace(store=store,scope=scope,provider=provider,remote=remote,obs=obs,artifact=artifact,host=host,wid=wid,send=send,sends=sends,approve=approve_dispatch)

def worker(choice=0): return p.canonical({'choice':choice,'rationale':'bounded test'})
def controller(text,verdict='approve'): return p.canonical({'worker_sha256':p.sha(text),'decision':verdict,'rationale':'reviewed'})
def begin(s):
    assert s.host().drive(s.wid,max_steps=64)['reason']=='authority_required'
    assert not project_cognition_handoffs(s.store.events(s.wid))
    assert not s.sends and not s.remote.calls

def review(s):
    begin(s); w=worker(); assert s.send(w)['reason']=='authority_required'; assert s.send(controller(w))['reason']=='authority_required'
    assert not s.remote.calls and not project_capability_handoffs(s.store.events(s.wid))

def test_native_pack_two_roles_and_three_real_ports(setup):
    s=setup; review(s)
    assert len(s.sends)==2 and len(project_role_runs(s.store.events(s.wid)))==2
    assert json.loads(json.loads(s.sends[1][1])['context'])['worker_sha256']==p.sha(worker())
    s.approve(); result=s.host().drive(s.wid,max_steps=64)
    assert result['reason']=='quiescent'
    assert [n.outcome.observation['kind'] for n in project_capability_needs(s.store.events(s.wid))]==['workflow-dispatch','workflow-run-observation','workflow-artifact-evidence']
    assert s.remote.posts==1 and len(s.artifact.calls)==4 and result['status']['work']['state']=='active'
    rev=s.store.snapshot(s.wid).revision
    assert s.host().drive(s.wid,max_steps=64)['reason']=='quiescent' and s.store.snapshot(s.wid).revision==rev

def test_worker_stop(setup):
    s=setup; begin(s); assert s.send(worker(None))['reason']=='quiescent'; assert len(s.sends)==1 and not project_capability_needs(s.store.events(s.wid))

def test_controller_rejection(setup):
    s=setup; begin(s); w=worker(); s.send(w); assert s.send(controller(w,'reject'))['reason']=='quiescent'; assert not project_capability_needs(s.store.events(s.wid))

@pytest.mark.parametrize('bad',[worker(1),worker(True),'```json\n{}\n```','{"choice":0,"choice":1,"rationale":"x"}','{"choice":0,"rationale":"x","commands":[]}'])
def test_invalid_worker_fails_closed(setup,bad):
    s=setup; begin(s)
    with pytest.raises(p.PackStop): s.send(bad)
    assert not project_capability_needs(s.store.events(s.wid)) and not s.remote.calls

def test_wrong_controller_digest(setup):
    s=setup; begin(s); s.send(worker())
    with pytest.raises(p.PackStop,match='CONTROLLER_DECISION'): s.send(controller('different'))
    assert not project_capability_needs(s.store.events(s.wid))

def test_scope_pin_and_request_idempotency(setup):
    s=setup; begin(s); req=p.prepare_role_request(s.store,s.wid,s.provider); rev=s.store.snapshot(s.wid).revision
    assert p.prepare_role_request(SqliteWorkStore(s.store.path),s.wid,s.provider)==req
    assert s.store.snapshot(s.wid).revision==rev and not project_cognition_handoffs(s.store.events(s.wid))
    with pytest.raises(p.PackStop,match='PACK_CHANGED'): p.prepare_role_request(s.store,s.wid,p.ProbeProvider(replace(s.scope,max_observations=3)))

def test_observation_budget(setup):
    s=setup; review(s); s.approve(); s.obs.run['status']='queued'; s.obs.run['conclusion']=None
    assert s.host().drive(s.wid,max_steps=64)['reason']=='quiescent'
    assert len(project_capability_needs(s.store.events(s.wid)))==3 and len(s.obs.calls)==2 and not s.artifact.calls and s.remote.posts==1

def test_failed_run_no_artifact(setup):
    s=setup; review(s); s.approve(); s.obs.run['conclusion']='failure'; s.obs.jobs['jobs'][0]['conclusion']='failure'
    assert s.host().drive(s.wid,max_steps=64)['reason']=='quiescent'; assert not s.artifact.calls and s.remote.posts==1

@pytest.mark.parametrize('kw',[{'max_observations':0},{'max_observations':True},{'artifact_name':'../bad'},{'max_archive_bytes':0}])
def test_bad_scope(setup,kw):
    with pytest.raises(RuntimeError): replace(setup.scope,**kw)

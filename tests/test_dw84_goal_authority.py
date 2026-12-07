import time
from dataclasses import replace
from types import SimpleNamespace
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.role_core import project_role_runs
from codexia_manual_agent.capability_core import project_capability_needs, project_capability_handoffs, CapabilityHostPortError
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
from tools import dw84_goal_authority_v1 as g, dw84_delegated_probe_pack_v1 as p, dw84_host_composition_v1 as h
from tools import dw83c_workflow_dispatch_v1 as d, dw83c_run_observation_v1 as o, dw83c_artifact_evidence_v1 as a
from test_dw83c_workflow_dispatch import FakeApi, PARAMS
from test_dw83c_run_observation import Api
from test_dw83c_artifact_evidence import ArtifactApi
from test_dw84_delegated_probe_pack import worker, controller

@pytest.fixture
def setup(tmp_path):
    store=SqliteWorkStore(tmp_path/'work.sqlite'); provider=p.ProbeProvider(p.ProbeScope(p.canonical([PARAMS]),'result',max_observations=3))
    wid=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider).start(objective='bounded objective',source_id='goal')['work']['work_id']
    grant=g.GoalGrant.for_work(store,wid,provider,worker_conversation='worker-chat',worker_parent='worker-seed',controller_conversation='controller-chat',controller_parent='controller-seed',max_observations=2,expires_unix=int(time.time())+600)
    remote=FakeApi(); obs=Api(remote.run); artifact=ArtifactApi(obs.run); sends=[]
    class Transport:
        def __init__(self,text): self.text=text
        def send_once(self,grant,prompt):
            sends.append(grant); return VerifiedTurn(grant.conversation_id,grant.parent_message_id,'user','assistant',p.sha(prompt),p.sha(self.text),self.text,'stop')
    transports={p.WORKER:Transport(worker()),p.CONTROLLER:Transport(controller(worker()))}
    apis={d.OPERATION:lambda _:remote,o.OPERATION:lambda _:obs,a.OPERATION:lambda _:artifact}
    def admit(gr=grant): return g.GoalAuthority.admit(store,provider,gr,approved_digest=gr.digest)
    def driver(auth): return g.AuthorizedProbe(auth,transports=transports,apis=apis)
    return SimpleNamespace(store=store,provider=provider,wid=wid,grant=grant,remote=remote,obs=obs,artifact=artifact,sends=sends,transports=transports,apis=apis,admit=admit,driver=driver)

def test_one_approval_native_loop(setup):
    s=setup; auth=s.admit(); result=s.driver(auth).drive(max_steps=64)
    assert result['reason']=='quiescent'; assert [x['kind'] for x in auth.status()['reservations']]==['worker','controller','dispatch','observe','artifact']
    assert len(s.sends)==2 and s.remote.posts==1 and len(s.artifact.calls)==4
    assert [(x.conversation_id,x.parent_message_id) for x in s.sends]==[('worker-chat','worker-seed'),('controller-chat','controller-seed')]
    assert all(x.expires_unix==s.grant.expires_unix for x in s.sends)
    assert len(project_capability_needs(s.store.events(s.wid)))==3
    rev=s.store.snapshot(s.wid).revision
    reopened=g.GoalAuthority(SqliteWorkStore(s.store.path),s.provider,s.grant)
    assert s.driver(reopened).drive(max_steps=64)['reason']=='quiescent' and s.store.snapshot(s.wid).revision==rev and s.remote.posts==1

def test_digest_denied(setup):
    s=setup
    with pytest.raises(g.AuthorityStop,match='APPROVAL'): g.GoalAuthority.admit(s.store,s.provider,s.grant,approved_digest='0'*64)
    assert not g.GoalAuthority.ledger_path(s.store,s.wid).exists()

def test_regrant_denied(setup):
    s=setup; s.admit()
    with pytest.raises(FileExistsError): s.admit(replace(s.grant,expires_unix=s.grant.expires_unix+100))

def test_wrong_work_digest(setup):
    s=setup
    with pytest.raises(g.AuthorityStop,match='SCOPE_CHANGED'): s.admit(replace(s.grant,work_digest='0'*64))

def test_wrong_pack(setup):
    s=setup; s.admit()
    with pytest.raises(g.AuthorityStop,match='PACK_CHANGED'): g.GoalAuthority(s.store,p.ProbeProvider(replace(s.provider.scope,max_observations=4)),s.grant)

def test_expired(setup):
    s=setup
    with pytest.raises(g.AuthorityStop,match='EXPIRED'): s.admit(replace(s.grant,expires_unix=1))

def test_revoked(setup):
    s=setup; auth=s.admit(); auth.revoke()
    with pytest.raises(g.AuthorityStop,match='REVOKED'): s.driver(auth).drive(max_steps=64)
    assert not s.sends and not s.remote.calls and auth.status()['revoked']

def test_lower_observation_budget(setup):
    s=setup; auth=s.admit(replace(s.grant,max_observations=1)); s.obs.run.update(status='queued',conclusion=None)
    with pytest.raises(g.AuthorityStop,match='BUDGET_EXHAUSTED:observe'): s.driver(auth).drive(max_steps=64)
    assert len(s.obs.calls)==1 and s.remote.posts==1 and not s.artifact.calls

def test_ambiguous_dispatch_no_replay(setup):
    s=setup; auth=s.admit(); s.remote.post_error=True
    with pytest.raises(CapabilityHostPortError): s.driver(auth).drive(max_steps=64)
    assert s.remote.posts==1 and s.driver(g.GoalAuthority(s.store,s.provider,s.grant)).drive(max_steps=64)['reason']=='recovery_required'
    assert s.remote.posts==1 and [x['kind'] for x in auth.status()['reservations']]==['worker','controller','dispatch']

def test_revoked_during_dispatch_preflight(setup):
    s=setup; auth=s.admit(); original=s.remote.call
    def call(method,endpoint,body=None):
        result=original(method,endpoint,body)
        if method=='GET': auth.revoke()
        return result
    s.remote.call=call
    with pytest.raises(CapabilityHostPortError): s.driver(auth).drive(max_steps=64)
    assert s.remote.posts==0 and len(s.remote.calls)==1 and auth.status()['reservations'][-1]['kind']=='dispatch'

def test_finite_bound_resume(setup):
    s=setup; auth=s.admit(); assert s.driver(auth).drive(max_steps=1)['reason']=='bound_exhausted'; assert not s.sends and not auth.status()['reservations']
    assert s.driver(auth).drive(max_steps=64)['reason']=='quiescent'

def test_no_grant_expansion(setup):
    s=setup
    with pytest.raises(g.AuthorityStop,match='SCOPE_CHANGED'): s.admit(replace(s.grant,max_observations=4))

def test_duplicate_child_derivation_no_replay(setup):
    s=setup; auth=s.admit(); host=h.ComposedWorkHost(store=s.store,selector=s.provider.selector,plugin_service=s.provider)
    assert host.drive(s.wid,max_steps=64)['reason']=='route_missing'
    request=p.prepare_role_request(s.store,s.wid,s.provider)
    auth.cognition(request,s.transports[p.WORKER])
    with pytest.raises(g.AuthorityStop,match='SLOT_ALREADY_RESERVED'): g.GoalAuthority(s.store,s.provider,s.grant).cognition(request,s.transports[p.WORKER])
    assert len(auth.status()['reservations'])==1 and not s.sends

def test_controller_reject_under_goal(setup):
    s=setup; auth=s.admit(); s.transports[p.CONTROLLER].text=controller(worker(),'reject')
    assert s.driver(auth).drive(max_steps=64)['reason']=='quiescent'
    assert len(s.sends)==2 and not s.remote.calls and [x['kind'] for x in auth.status()['reservations']]==['worker','controller']

def test_expiry_before_external_send(setup,monkeypatch):
    s=setup; auth=s.admit(); host=h.ComposedWorkHost(store=s.store,selector=s.provider.selector,plugin_service=s.provider)
    host.drive(s.wid,max_steps=64); request=p.prepare_role_request(s.store,s.wid,s.provider)
    port=auth.cognition(request,s.transports[p.WORKER]); monkeypatch.setattr(g.time,'time',lambda:s.grant.expires_unix+1)
    route=h.CognitionRoute(s.provider.roles[0],g.PORT_ID,lambda _:port)
    host=h.ComposedWorkHost(store=s.store,selector=s.provider.selector,plugin_service=s.provider,cognition_routes=(route,),instructions=s.provider,context=p.ProbeContext(s.store,s.wid,s.provider))
    with pytest.raises(RuntimeError): host.drive(s.wid,max_steps=64)
    assert not s.sends and len(auth.status()['reservations'])==1

def test_no_regrant_after_progress(setup):
    s=setup; auth=s.admit(); s.driver(auth).drive(max_steps=64)
    with pytest.raises(g.AuthorityStop,match='NOT_FRESH'): s.admit()

def test_revocation_persists_across_reopen(setup):
    s=setup; auth=s.admit(); auth.revoke(); reopened=g.GoalAuthority(SqliteWorkStore(s.store.path),s.provider,s.grant)
    assert reopened.status()['revoked']
    with pytest.raises(g.AuthorityStop,match='REVOKED'): s.driver(reopened).drive(max_steps=64)
    assert not s.sends and not s.remote.calls

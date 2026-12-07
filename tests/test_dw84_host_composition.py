"""Exercise the actual native surface and three remote ports through one Work."""
import hashlib
import time
from types import SimpleNamespace

import pytest

from codexia_manual_agent.capability_core import CapabilityNeed, CapabilityHostPortError, project_capability_needs, project_capability_handoffs
from codexia_manual_agent.pack_core import PackBinding, PackMemberBinding, PackMemberKind
from codexia_manual_agent.work_core import SqliteWorkStore
from tools import dw84_host_composition_v1 as m
from tools import dw83c_workflow_dispatch_v1 as d, dw83c_run_observation_v1 as o, dw83c_artifact_evidence_v1 as a
from test_dw1_standalone_work_surface import _Provider, _PluginService, _selector
from test_dw83c_workflow_dispatch import FakeApi, PARAMS, REPO
from test_dw83c_run_observation import Api
from test_dw83c_artifact_evidence import ArtifactApi


class RemoteFixture:
    """Synthetic policy only. No production completion or grant issuance."""
    def __init__(self,binding): self.binding=binding
    def propose(self,c):
        caps=c.capabilities
        def need(mod,params):
            return CapabilityNeed.create(workflow=c.workflow,snapshot=c.work,binding=mod.BINDING,operation=mod.OPERATION,parameters=params)
        if not caps: return need(d,PARAMS)
        if len(caps)==1:
            n=caps[0]; obs=n.outcome.observation
            return need(o,dict(dispatch_need_id=n.need.need_id,dispatch_outcome_id=n.outcome.outcome_id,dispatch_outcome_digest=n.outcome.outcome_digest,repository=REPO,run_id=obs['run_id'],run_attempt=obs['run_attempt']))
        if len(caps)==2:
            n=caps[1]; obs=n.outcome.observation
            if obs['run']['conclusion']!='success': return None
            return need(a,dict(observation_need_id=n.need.need_id,observation_outcome_id=n.outcome.outcome_id,observation_outcome_digest=n.outcome.outcome_digest,repository=REPO,run_id=obs['scope']['run_id'],run_attempt=obs['scope']['run_attempt'],artifact_name='result',max_archive_bytes=4096,max_uncompressed_bytes=8192,max_members=20))
        return None

class Provider(_Provider):
    def __init__(self):
        super().__init__()
        self.implementation=RemoteFixture(self.workflow)
        members=self.pack.members+tuple(PackMemberBinding.create(kind=PackMemberKind.CAPABILITY,semantic_id=x.BINDING.capability_id,version=x.BINDING.version,binding_digest=x.BINDING.binding_digest) for x in (d,o,a))
        self.pack=PackBinding.create(pack_id=self.pack.pack_id,version=self.pack.version,definition_digest=hashlib.sha256(b'fixture remote composition').hexdigest(),members=members)
    def codexia_pack_distribution(self):
        result=super().codexia_pack_distribution(); result['capabilities']=[x.BINDING.to_dict() for x in (d,o,a)]; return result

@pytest.fixture
def setup(tmp_path):
    store=SqliteWorkStore(tmp_path/'work.sqlite'); provider=Provider(); service=_PluginService(provider)
    dispatch=FakeApi(); observe=Api(dispatch.run); artifact=ArtifactApi(observe.run)
    approved={}; calls=[]
    def df(n):
        calls.append('dispatch')
        g=approved.get(n.need.need_digest)
        if g is None: return None
        return d.GitHubWorkflowDispatchPort(store=store,grant=g,approved_digest=g.digest,api=dispatch)
    def of(n):
        calls.append('observe')
        return o.GitHubRunObservationPort(store=store,scope=o.RunObservationScope(work_id=n.need.work_id,need_digest=n.need.need_digest,store_path=str(store.path.resolve()),**dict(n.need.parameters)),api=observe)
    def af(n):
        calls.append('artifact')
        return a.GitHubArtifactEvidencePort(store=store,scope=a.ArtifactEvidenceScope(work_id=n.need.work_id,need_digest=n.need.need_digest,store_path=str(store.path.resolve()),**dict(n.need.parameters)),api=artifact)
    routes=tuple(m.CapabilityRoute(mod.BINDING,mod.OPERATION,mod.HOST_ID,f) for mod,f in ((d,df),(o,of),(a,af)))
    def host(**kw):
        return m.ComposedWorkHost(store=kw.pop('store',store),selector=_selector(),plugin_service=service,capability_routes=kw.pop('capability_routes',routes),**kw)
    h=host(); wid=h.start(objective='Synthetic remote fixture',source_id='remote')['work']['work_id']
    def approve():
        n=project_capability_needs(store.events(wid))[0].need
        approved[n.need_digest]=d.DispatchGrant(work_id=wid,need_digest=n.need_digest,store_path=str(store.path.resolve()),expires_unix=int(time.time())+1000,**PARAMS)
    return SimpleNamespace(store=store,host=host,wid=wid,h=h,approve=approve,dispatch=dispatch,observe=observe,artifact=artifact,calls=calls,routes=routes)


def test_one_work_three_real_ports(setup):
    s=setup
    first=s.h.drive(s.wid,max_steps=64)
    assert first['reason']=='authority_required' and first['steps_used']==1 and not s.dispatch.calls
    assert not project_capability_handoffs(s.store.events(s.wid))
    s.approve()
    second=s.host(store=SqliteWorkStore(s.store.path)).drive(s.wid,max_steps=64)
    assert second['reason']=='quiescent'
    caps=project_capability_needs(s.store.events(s.wid))
    assert [n.outcome.observation['kind'] for n in caps]==['workflow-dispatch','workflow-run-observation','workflow-artifact-evidence']
    assert s.dispatch.posts==1 and len(s.observe.calls)==3 and len(s.artifact.calls)==4
    assert second['status']['work']['state']=='active'
    rev=s.store.snapshot(s.wid).revision
    assert s.h.drive(s.wid,max_steps=64)['reason']=='quiescent'
    assert s.store.snapshot(s.wid).revision==rev and s.dispatch.posts==1


def test_failed_run_stops_without_acquisition(setup):
    s=setup; s.h.drive(s.wid,max_steps=1); s.approve()
    s.observe.run['conclusion']='failure'; s.observe.jobs['jobs'][0]['conclusion']='failure'
    assert s.h.drive(s.wid,max_steps=64)['reason']=='quiescent'
    assert len(project_capability_needs(s.store.events(s.wid)))==2 and not s.artifact.calls


def test_ambiguous_effect_not_dispatched_again(setup):
    s=setup; s.h.drive(s.wid,max_steps=1); s.approve(); s.dispatch.post_error=True
    with pytest.raises(CapabilityHostPortError): s.h.drive(s.wid,max_steps=64)
    counts=(len(s.calls),len(s.dispatch.calls),s.store.snapshot(s.wid).revision)
    result=s.host(store=SqliteWorkStore(s.store.path)).drive(s.wid,max_steps=64)
    assert result['reason']=='recovery_required' and result['host_id']==d.HOST_ID
    assert counts==(len(s.calls),len(s.dispatch.calls),s.store.snapshot(s.wid).revision)


def test_missing_route_and_wrong_host_before_handoff(setup):
    s=setup; s.h.drive(s.wid,max_steps=1)
    assert s.host(capability_routes=()).drive(s.wid,max_steps=1)['reason']=='route_missing'
    route=m.CapabilityRoute(d.BINDING,d.OPERATION,d.HOST_ID,lambda _:SimpleNamespace(host_id='wrong',submit=lambda _:None))
    with pytest.raises(m.CompositionError,match='IDENTITY'): s.host(capability_routes=(route,)).drive(s.wid,max_steps=1)
    assert not project_capability_handoffs(s.store.events(s.wid)) and not s.dispatch.calls


def test_bound_and_no_duplicate_route(setup):
    s=setup
    assert s.h.drive(s.wid,max_steps=1)['reason']=='bound_exhausted'
    with pytest.raises(m.CompositionError,match='DUPLICATE'): s.host(capability_routes=(s.routes[0],s.routes[0]))
    for n in (0,65,True):
        with pytest.raises(ValueError): s.h.drive(s.wid,max_steps=n)


def test_existing_completion_not_reopened(tmp_path):
    store=SqliteWorkStore(tmp_path/'complete.sqlite'); p=_Provider(mode='complete')
    h=m.ComposedWorkHost(store=store,selector=_selector(),plugin_service=_PluginService(p))
    wid=h.start(objective='Core completion fixture',source_id='done')['work']['work_id']
    done=h.drive(wid,max_steps=64)
    assert done['reason']=='yielded' and done['status']['yield']['kind']=='completion'
    assert h.drive(wid,max_steps=64)['steps_used']==0


def test_pack_changed_before_port_factory(setup):
    s=setup; s.h.drive(s.wid,max_steps=1)
    p=s.h.base_host.plugin_service.provider
    p.pack=PackBinding.create(pack_id=p.pack.pack_id,version=p.pack.version,definition_digest='b'*64,members=p.pack.members)
    with pytest.raises(m.CompositionError,match='PACK_MISMATCH'): s.h.drive(s.wid,max_steps=1)
    assert not s.calls and not s.dispatch.calls


def test_cognition_routes_and_recovery_boundary(tmp_path):
    from test_g2_15_role_cognition_progression import _active_role, _Instructions, _Context, AsyncPort, _workflow_binding, _pack, _role_binding
    from codexia_manual_agent.role_core import project_cognition_handoffs
    store=SqliteWorkStore(tmp_path/'role.sqlite')
    work,workflow,role=_active_role(store)
    wid=work.work_id
    class RP:
        def codexia_pack_distribution(self):
            return dict(schema_version=1,pack=_pack(_workflow_binding(),_role_binding()).to_dict(),workflows=[_workflow_binding().to_dict()],roles=[_role_binding().to_dict()],capabilities=[])
    selector=m.StandaloneWorkSelector('codexia:role-fixture@1.0.0',workflow.run.binding.workflow_id,workflow.run.binding.version)
    service=SimpleNamespace(get=lambda _: RP())
    port=AsyncPort(); calls=[]
    def factory(r):
        calls.append(r.run.role_run_id); return port
    route=m.CognitionRoute(role.run.binding,port.port_id,factory)
    def h(routes): return m.ComposedWorkHost(store=store,selector=selector,plugin_service=service,cognition_routes=routes,instructions=_Instructions(),context=_Context())
    assert h(()).drive(wid,max_steps=1)['reason']=='route_missing'
    assert h((m.CognitionRoute(role.run.binding,port.port_id,lambda _:None),)).drive(wid,max_steps=1)['reason']=='authority_required'
    with pytest.raises(m.CompositionError,match='IDENTITY'): h((m.CognitionRoute(role.run.binding,'wrong',factory),)).drive(wid,max_steps=1)
    assert not project_cognition_handoffs(store.events(wid)) and port.calls==0
    calls.clear()
    out=h((route,)).drive(wid,max_steps=64)
    assert out['reason']=='recovery_required' and out['port_id']==port.port_id and port.calls==1
    rev=store.snapshot(wid).revision
    assert h((route,)).drive(wid,max_steps=64)['reason']=='recovery_required'
    assert store.snapshot(wid).revision==rev and len(calls)==1 and port.calls==1


def test_attention_yields_without_loading_provider(tmp_path):
    from codexia_manual_agent.attention_core import AttentionNeed, AttentionAdmission
    from codexia_manual_agent.workflow_core import project_workflow_runs
    store=SqliteWorkStore(tmp_path/'attention.sqlite'); p=_Provider()
    h=m.ComposedWorkHost(store=store,selector=_selector(),plugin_service=_PluginService(p))
    wid=h.start(objective='Attention fixture',source_id='attention')['work']['work_id']
    workflow=project_workflow_runs(store.events(wid))[0]
    AttentionAdmission(store).admit_need(AttentionNeed.create(workflow=workflow,snapshot=store.snapshot(wid),question='Which branch?',reason='Human choice required'))
    class Forbidden:
        def get(self, _): raise AssertionError('must not load provider')
    blocked=m.ComposedWorkHost(store=store,selector=_selector(),plugin_service=Forbidden())
    assert blocked.drive(wid,max_steps=64)['status']['yield']['kind']=='attention'
    assert blocked.drive(wid,max_steps=64)['steps_used']==0

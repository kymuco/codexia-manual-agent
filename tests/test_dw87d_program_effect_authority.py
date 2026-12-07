"""Native Gen2/UnifiedDriver against existing simulated GitHub and model fixtures."""
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
import time
import pytest
from codexia_manual_agent.work_core import Work, WorkIngressBinding, SqliteWorkStore
from codexia_manual_agent.delegation_core import Delegation, DelegationAdmission
from codexia_manual_agent.workflow_core import WorkflowRun, WorkflowAdmission
from codexia_manual_agent.pack_core import PackWorkflowBinding, PackAdmission
from codexia_manual_agent.artifact_core import project_artifact_refs
from codexia_manual_agent.completion_core import project_work_completion
from tools import dw87d_program_effect_authority_v1 as d
from tools import dw84_unified_research_v1 as u
import test_dw84_unified_research as fixture
import test_dw83b_github_publication as publication
import test_dw83b_github_repair as repair

@pytest.fixture
def env(tmp_path,monkeypatch):
    for mod in (fixture,publication,repair): monkeypatch.setattr(mod,'REPO','owner/test')
    mocks=[]
    for i in range(2):
        path=tmp_path/('fake'+str(i)); path.mkdir()
        mocks.append(fixture.setup.__wrapped__(path,monkeypatch,SimpleNamespace(param=True)))
    store=SqliteWorkStore(tmp_path/'program.sqlite3')
    parent=Work.create(objective='Offline unified effects',ingress=WorkIngressBinding.create(source_namespace='standalone.api',source_id='dw87d-test',payload_digest=u.p.sha('test')))
    store.create(parent); grants=[]
    for i,s in enumerate(mocks):
        link=Delegation.create(parent=store.snapshot(parent.work_id),child_objective='Effect child '+str(i)); DelegationAdmission(store).admit(link)
        w=link.child_work.work_id
        run=WorkflowAdmission(store).admit_start(WorkflowRun.create(snapshot=store.snapshot(w),binding=s.provider.binding))
        PackAdmission(store).admit_workflow_binding(PackWorkflowBinding.create(workflow=run,snapshot=store.snapshot(w),pack=s.provider.pack))
        grants.append(u.UnifiedGrant.for_work(store,w,s.provider,worker_conversation=str(uuid4()),worker_parent=str(uuid4()),controller_conversation=str(uuid4()),controller_parent=str(uuid4()),max_observations=8,expires_unix=int(time.time())+600))
    e=d.EffectEnvelope(parent.work_id,parent.work_digest,str(store.path.resolve()),mocks[0].provider.pack.binding_digest,int(time.time())+700,2,4,16,16,4,2,2,tuple(grants),u.p.sha('fixture only'))
    def admit(sc=e): return d.EffectAuthority.admit(store,sc,approved_digest=sc.digest)
    def child(a,i): return a.admit_child(mocks[i].provider,grants[i])
    return SimpleNamespace(store=store,parent=parent,mocks=mocks,e=e,grants=grants,admit=admit,child=child)


def test_native_repair_dispatch_and_artifact(env):
    a=env.admit(); b=env.child(a,0); s=env.mocks[0]
    out=s.drive(b); assert out['reason']=='quiescent'
    assert len(s.sends)==8 and len(s.dispatches)==2 and len(s.repairs[0].writes)==1
    assert [x.posts for x in s.dispatches]==[1,1]
    ev=env.store.events(b.grant.work_id); assert len(project_artifact_refs(ev))==2 and project_work_completion(ev) is None
    assert a.status()['reserved_dispatches']==2
    r=d.EffectAuthority(SqliteWorkStore(env.store.path),env.e).reopen_child(s.provider,b.grant)
    assert s.drive(r)['reason']=='quiescent' and env.store.events(b.grant.work_id)==ev and len(s.sends)==8


def test_two_children_share_budget(env):
    a=env.admit(); env.child(a,0); env.child(a,1)
    s=a.status(); assert s['reserved_dispatches']==4 and s['reserved_model_sends']==16 and s['reserved_draft_prs']==2 and s['reserved_repairs']==2 and s['reserved_observations']==16 and s['reserved_artifacts']==4


@pytest.mark.parametrize('field',['max_children','max_model_sends','max_draft_prs','max_repairs','max_dispatches','max_artifacts','max_observations'])
def test_each_limit_denies_second(env,field):
    a=env.admit(replace(env.e,**{field:getattr(env.e,field)//2})); env.child(a,0)
    with pytest.raises(d.ProgramStop,match='BUDGET_EXHAUSTED'): env.child(a,1)
    assert not env.mocks[1].sends and len(a.status()['allocations'])==1


def test_concurrent_last_allocation(env):
    a=env.admit(replace(env.e,max_dispatches=2))
    def attempt(i):
        try: env.child(a,i); return 'admitted'
        except d.ProgramStop as e: return str(e)
    with ThreadPoolExecutor(max_workers=2) as pool: out=list(pool.map(attempt,(0,1)))
    assert sorted(out)==['PROGRAM_BUDGET_EXHAUSTED','admitted']


def test_approval_and_regrant(env):
    with pytest.raises(d.ProgramStop,match='APPROVAL'): d.EffectAuthority.admit(env.store,env.e,approved_digest='0'*64)
    env.admit()
    with pytest.raises(FileExistsError): env.admit(replace(env.e,max_model_sends=24))


def test_unallocated_no_native_open(env):
    a=env.admit()
    with pytest.raises(d.ProgramStop,match='ALLOCATION_CHANGED'): a.reopen_child(env.mocks[0].provider,env.grants[0])


def test_changed_native_grant(env):
    a=env.admit(); g=replace(env.grants[0],max_observations=7)
    with pytest.raises(d.ProgramStop,match='SCOPE_CHANGED'): a.admit_child(env.mocks[0].provider,g)


def test_fixture_only(env):
    a=env.admit(); s=env.mocks[0]; p=u.UnifiedProvider(replace(s.provider.scope,repository='other/repo'),replace(s.provider.probe,candidates_json=u.p.canonical([dict(x,repository='other/repo') for x in s.provider.probe.candidates])),role_format=s.provider.role_format,deployment_mode=s.provider.deployment_mode)
    with pytest.raises(d.ProgramStop,match='SYNTHETIC_REPOSITORY_ONLY'): a.admit_child(p,env.grants[0])


def test_native_admission_crash_burns_quota(env,monkeypatch):
    a=env.admit(replace(env.e,max_dispatches=2))
    def crash(*args,**kwargs): raise OSError('before native admission')
    monkeypatch.setattr(u.UnifiedAuthority,'admit',crash)
    with pytest.raises(OSError): env.child(a,0)
    assert a.status()['reserved_dispatches']==2
    with pytest.raises(d.ProgramStop,match='ALREADY_RESERVED'): env.child(a,0)
    with pytest.raises(d.ProgramStop,match='BUDGET_EXHAUSTED'): env.child(a,1)


def test_revoke_between_native_fence_and_send(env,monkeypatch):
    a=env.admit(); b=env.child(a,0); s=env.mocks[0]
    original=u.UnifiedAuthority._check
    def check(self,*args): original(self,*args); a.revoke()
    monkeypatch.setattr(u.UnifiedAuthority,'_check',check)
    with pytest.raises(RuntimeError): s.drive(b)
    assert not s.sends and a.status()['revoked']


def test_revoke_before_dispatch(env,monkeypatch):
    a=env.admit(); b=env.child(a,0); s=env.mocks[0]
    original=u.UnifiedAuthority._check
    def check(self,rid,kind,binding,child):
        original(self,rid,kind,binding,child)
        if kind=='dispatch': a.revoke()
    monkeypatch.setattr(u.UnifiedAuthority,'_check',check)
    with pytest.raises(RuntimeError): s.drive(b)
    assert len(s.dispatches)==1 and s.dispatches[0].posts==0 and a.status()['revoked']


def test_tampered_observation_allocation(env):
    a=env.admit(); b=env.child(a,0)
    with a._tx() as db: db.execute('UPDATE allocation SET observations=1')
    with pytest.raises(d.ProgramStop,match='ALLOCATION_CHANGED'): b._gate()


def test_expiry(env,monkeypatch):
    a=env.admit(); b=env.child(a,0)
    monkeypatch.setattr(time,'time',lambda:env.e.expires_unix+1)
    with pytest.raises(d.ProgramStop,match='EXPIRED'): b._gate()

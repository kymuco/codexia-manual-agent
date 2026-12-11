"""Exercise the installed admission orchestration, not a second implementation."""
import pytest

from codexia_manual_agent.standalone_host.admission import Admission, PLAN, TTL
from codexia_manual_agent.standalone_host import program_authority as j
from tools import dw92c_admission_v1 as legacy, dw92c_registry_v1 as registry
from test_dw92c_admission import env


def test_installed_admission_creates_only_ungranted_work(env,monkeypatch):
    reg,pilots,request,api,responses=env
    monkeypatch.setattr(registry.time,"time",lambda:101)
    calls=[]
    def create(*args,**kwargs):
        calls.append(kwargs["now"])
        return legacy.create_session(*args,**kwargs)
    admission=Admission(registry,normalize=legacy.normalize,pin=legacy.pin,
                        scope_for=legacy.scope_for,create_session=create)
    plan=admission.make_plan(reg,request,api=api,latest=responses.__getitem__,now=100)
    assert plan["schema"]==legacy.PLAN==PLAN and plan["expires"]==100+TTL
    assert not calls and not list(pilots.iterdir()) and not api.writes
    with pytest.raises(j.Blocked,match="ADMISSION_EXACT_PLAN_REQUIRED"):
        admission.submit(reg,plan,"0"*64,api=api,latest=responses.__getitem__,now=101)
    assert not calls and not list(pilots.iterdir())
    out=admission.submit(reg,plan,plan["plan_sha256"],api=api,
                         latest=responses.__getitem__,now=101)
    assert calls==[101]
    assert out["execution_authorized"] is False
    assert out["model_sends"]==out["github_writes"]==0
    assert registry.status(reg,out["work_id"])["grant_admitted"] is False
    assert not api.writes


def test_installed_admission_rejects_changed_basis_before_creation(env):
    reg,pilots,request,api,responses=env
    def forbidden(*args,**kwargs):
        pytest.fail("changed basis reached Work creation")
    admission=Admission(registry,normalize=legacy.normalize,pin=legacy.pin,
                        scope_for=legacy.scope_for,create_session=forbidden)
    plan=admission.make_plan(reg,request,api=api,latest=responses.__getitem__,now=100)
    # Model a valid new commit with unchanged tree and workflow bytes.
    # Keep the fixture's commit lookup, ref and read profile consistent.
    new_head="9"*40
    assert new_head!=api.git.commit
    api.git=legacy.prep.GitProfile.restore(dict(api.git.manifest,commit=new_head))
    api.read.profile=api.git
    api.refs["main"]=new_head
    refreshed,workflow=legacy.pin(legacy.normalize(request),api)
    assert refreshed.manifest["basis"]["profile"]["commit"]==new_head
    assert refreshed.manifest!=plan["profile"] and workflow==plan["workflow"]
    with pytest.raises(j.Blocked,match="ADMISSION_BASIS_CHANGED"):
        admission.submit(reg,plan,plan["plan_sha256"],api=api,
                         latest=responses.__getitem__,now=101)
    assert not list(pilots.iterdir()) and not registry.ids(reg) and not api.writes

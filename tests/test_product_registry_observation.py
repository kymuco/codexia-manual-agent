"""Registry observation remains read-only and independent of effect routing."""
import pytest

from codexia_manual_agent.standalone_host import registry_observation as observation
from codexia_manual_agent.standalone_host import program_authority as j
from codexia_manual_agent.standalone_host.local_storage import write_new
from tools import dw92c_registry_v1 as registry
from test_dw92c_registry import create, bytes_of


def test_installed_loader_and_observer_preserve_legacy_view(tmp_path):
    root,session,transport,api=create(tmp_path)
    before=bytes_of(root)
    loaded=observation.load_session(root,validate_session=registry.validate_session)
    assert loaded[0]==session
    assert loaded[3]=="reviewed-draft"
    calls=[]
    def project(out,s,kind,caps):
        calls.append((s["work_id"],kind,len(caps)))
        registry.project_results(out,s,kind,caps)
    view=observation.inspect(root,load_session=registry.load_session,
                             project_results=project,timeline=True)
    assert view==registry.inspect(root,timeline=True)
    assert view["observed_phase"]=="approval_required"
    assert calls==[(session["work_id"],"reviewed-draft",0)]
    assert bytes_of(root)==before
    assert not transport.calls and not api.writes


def test_session_digest_checked_before_adapter(tmp_path):
    from uuid import uuid4
    write_new(tmp_path/"session.json",{"work_id":str(uuid4()),"session_sha256":"0"*64})
    def denied(*args):
        pytest.fail("unverified session reached adapter")
    with pytest.raises(j.Blocked,match="REGISTRY_SESSION_CHANGED"):
        observation.load_session(tmp_path,validate_session=denied)


def test_scope_checked_before_session_return(tmp_path):
    root,session,_,_=create(tmp_path)
    def mismatched(s,store,kw):
        expected,path,kind,module=registry.validate_session(s,store,kw)
        return dict(expected,expires=expected["expires"]+1),path,kind,module
    with pytest.raises(j.Blocked,match="REGISTRY_SCOPE_CHANGED"):
        observation.load_session(root,validate_session=mismatched)

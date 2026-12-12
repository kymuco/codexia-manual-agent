"""Candidate workspace operations are reversible and never execute supplied code."""
import json
from pathlib import Path

import pytest

from codexia_manual_agent.standalone_host import (
    program_authority as j, git_preparation as p, product_registry as r,
    cwa_transport as u,
)
from test_autonomous_cognition import AutonomousChat
from test_project_discovery import DiscoveryRead
from test_dw92c_admission import env
from test_semantic_discovery import add_dependency


def workspace(env):
    from codexia_manual_agent.standalone_host import autonomous_workspace as w
    from codexia_manual_agent.standalone_host import project_discovery as d
    api=env[3]
    read=DiscoveryRead(api)
    repo,head,rows=d.repository_basis("example/project",read)
    return w.Workspace(rows,lambda suffix:read("repos/example/project"+suffix)),api


def test_edit_new_test_and_revise_without_preselected_scope(env):
    view,api=workspace(env)
    before=view.observe(dict(decision="read",path="src/math.py",offset=0,count=4000))
    edit=dict(decision="replace",path="src/math.py",expected_sha256=before["sha256"],
              before="return x",after="return x*x")
    assert view.observe(edit)["status"]=="ok"
    assert view.observe(edit)["status"]=="error"  # stale base
    created=view.observe(dict(decision="create",path="tests/test_regression.py",
                             text="def test_square():\n    assert 3*3 == 9\n"))
    assert created["status"]=="ok"
    read=view.observe(dict(decision="read",path="src/math.py",offset=0,count=4000))
    assert "return x*x" in read["text"]
    assert view.observe(dict(decision="replace",path="src/math.py",expected_sha256=read["sha256"],
                             before="return x*x",after="return x ** 2"))["status"]=="ok"
    out=view.observe(dict(decision="changes",cursor=0))
    assert [x["path"] for x in out["files"]]==["src/math.py","tests/test_regression.py"]
    assert view.observe(dict(decision="check"))["syntax_ok"] is True
    candidate=view.candidate()
    assert candidate["files"][0]["text"].endswith("return x ** 2\n")
    assert candidate["files"][1]["before_blob"] is None
    assert api.read.raw["src/math.py"].endswith(b"return x\n") and not api.writes
    assert view.observe(dict(decision="restore",path="src/math.py",expected_sha256=candidate["files"][0]["after_sha256"]))["status"]=="ok"
    assert [x["path"] for x in view.candidate()["files"]]==["tests/test_regression.py"]


@pytest.mark.parametrize("path",["../escape.py",".github/workflows/ci.yml","src/MATH.py",
                                  "src/math.py/child.py","src/auth.json","src.py/../x.py"])
def test_workspace_rejects_unsafe_creation(env,path):
    view,api=workspace(env)
    assert view.observe(dict(decision="create",path=path,text="pass\n"))["status"]=="error"
    assert not view.candidate()["files"] and not api.writes


def test_syntax_check_does_not_execute_candidate(env,tmp_path):
    view,api=workspace(env)
    target=tmp_path/"must-not-exist"
    text="from pathlib import Path\nPath("+repr(str(target))+").touch()\n"
    assert view.observe(dict(decision="create",path="src/side_effect.py",text=text))["status"]=="ok"
    check=view.observe(dict(decision="check"))
    assert check["syntax_ok"] and check["tests_executed"] is False
    assert not target.exists()
    assert view.observe(dict(decision="create",path="src/broken.py",text="def bad(\n"))["status"]=="ok"
    check=view.observe(dict(decision="check"))
    assert not check["syntax_ok"] and check["errors"][0]["path"]=="src/broken.py"


def prepare(env,monkeypatch,chat):
    from codexia_manual_agent.standalone_host import semantic_discovery as sd
    registry,_,req,api,_=env
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    reader=DiscoveryRead(api)
    def run():
        return sd.discover(registry,req["repository"],"Fix reliability.",
                           req["transport"]["auth_file"],attempt="workspace",
                           read=reader,launch=chat.launch,workspace=True)
    return run


def actions(env):
    raw=env[3].read.raw["src/math.py"]
    return [
        dict(decision="read",path="src/math.py",offset=0,count=4000),
        dict(decision="replace",path="src/math.py",expected_sha256=p.sha(raw),before="return x",after="return x*x"),
        dict(decision="create",path="tests/test_regression.py",text="def test_behavior():\n    assert 3*3 == 9\n"),
        dict(decision="check"),
        dict(decision="finish",summary="Candidate square fix and regression test.",
             remaining="Run behavioral tests and independent review."),
    ]


def test_workspace_durable_dialogue_exports_exact_candidate(env,monkeypatch):
    chat=AutonomousChat(actions(env))
    run=prepare(env,monkeypatch,chat)
    result=run()
    assert result["state"]=="candidate_prepared" and result["tests_executed"] is False
    assert result["publication_authorized"] is False and result["github_writes"]==0
    assert len(chat.sends)==5 and len(chat.payloads)==1
    assert [x["path"] for x in result["candidate"]["files"]]==["src/math.py","tests/test_regression.py"]
    assert "return x*x" in result["candidate"]["files"][0]["text"]
    assert result["candidate"]["candidate_sha256"]==j.digest({k:v for k,v in result["candidate"].items() if k!="candidate_sha256"})
    assert run()==result and len(chat.sends)==5
    assert not env[3].writes and not r.ids(env[0])


def test_workspace_yield_replays_local_edits_not_model_sends(env,monkeypatch):
    from codexia_manual_agent.standalone_host import autonomous_cognition as ac
    monkeypatch.setattr(ac,"SLICE_SENDS",3)
    chat=AutonomousChat(actions(env))
    run=prepare(env,monkeypatch,chat)
    with pytest.raises(j.Blocked,match="AUTONOMOUS_RESEARCH_YIELDED"):run()
    assert len(chat.sends)==3
    result=run()
    assert len(chat.sends)==5 and len(chat.payloads)==1
    assert result["candidate"]["files"][1]["path"]=="tests/test_regression.py"
    assert not env[3].writes

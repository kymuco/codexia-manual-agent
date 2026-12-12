"""Exact workspace candidate publication; external GitHub and CWA doubles."""
import base64
import json
from pathlib import Path

import pytest

from codexia_manual_agent.standalone_host import (
    program_authority as j, git_preparation as p, cwa_transport as u,
)
from test_autonomous_execution import IMAGE, complete_repository_fixture
from test_autonomous_cognition import AutonomousChat
from test_project_discovery import DiscoveryRead
from test_dw92c_admission import env
from test_independent_verification import prepare


def setup(env,monkeypatch):
    from codexia_manual_agent.standalone_host import autonomous_publication as pub
    registry,_,req,api,_=env
    _,raw,_,witness=prepare(env)
    chat=AutonomousChat([
        dict(decision="read",path="src/codexia_square.py",offset=0,count=4000),
        dict(decision="replace",path="src/codexia_square.py",expected_sha256=p.sha(raw),before="return x",after="return x*x"),
        dict(decision="create",path="tests/test_witness_new.py",text=witness.decode()),
        dict(decision="finish",summary="Square fix and regression test.",remaining="Independent review."),
    ])
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    monkeypatch.setattr(pub,"GhApi",lambda *a,**k:api)
    from codexia_manual_agent.standalone_host import project_discovery as d
    monkeypatch.setattr(d,"GhDiscovery",lambda repo:DiscoveryRead(api))
    api.allow_effects=True
    approvals=[]
    def invoke(approve=None):
        return pub.delegate(registry,req["repository"],"Fix square.",
                            req["transport"]["auth_file"],attempt="exact",runner_image=IMAGE,
                            launch=chat.launch,approve=approve or (lambda:approvals.append(True)),
                            progress=lambda _:None,sleep=lambda _:None)
    return invoke,chat,api,approvals


def test_exact_candidate_published_without_second_developer(env,monkeypatch):
    invoke,chat,api,approvals=setup(env,monkeypatch)
    result=invoke()
    assert result["state"]=="draft_ci_passed"
    assert result["goal_completed"] is False and result["independent_review"] is False
    assert len(chat.sends)==4 and len(approvals)==1 and len(api.writes)==6
    assert result["publication"]["draft"] and not result["publication"]["merged"]
    assert result["publication"]["candidate_sha256"]==result["candidate_sha256"]
    blobs={p.oid(raw):raw for _,body in api.writes[:2]
           for raw in [base64.b64decode(body["content"])]}
    entries=api.writes[2][1]["tree"]
    actual={x["path"]:blobs[x["sha"]] for x in entries}
    saved=u.read_sealed(Path(result["candidate_file"]))["result"]["candidate"]
    assert actual=={x["path"]:x["text"].encode() for x in saved["files"]}
    assert api.next_tree["tests/test_regression_original.py"]==api.base["tests/test_regression_original.py"]
    assert api.next_tree[api.git.workflow_path]==api.base[api.git.workflow_path]
    assert api.refs["main"]==api.git.commit
    assert invoke()==result and len(chat.sends)==4 and len(api.writes)==6 and len(approvals)==1


def test_declined_approval_has_no_github_writes(env,monkeypatch):
    invoke,chat,api,approvals=setup(env,monkeypatch)
    def decline():
        raise j.Blocked("START_DECLINED")
    with pytest.raises(j.Blocked,match="START_DECLINED"):invoke(decline)
    assert not api.writes and len(chat.sends)==4
    assert invoke()["state"]=="draft_ci_passed"
    assert len(chat.sends)==4 and len(approvals)==1


def test_unknown_blob_write_never_replayed(env,monkeypatch):
    invoke,chat,api,approvals=setup(env,monkeypatch)
    api.mode="unknown"
    with pytest.raises(TimeoutError):invoke()
    assert len(api.writes)==1
    api.mode="normal"
    with pytest.raises(j.Blocked,match="WORKSPACE_PUBLICATION_INTERRUPTED"):invoke()
    assert len(api.writes)==1 and len(approvals)==1 and len(chat.sends)==4


def test_unexpected_tree_prevents_branch_and_pr(env,monkeypatch):
    invoke,chat,api,approvals=setup(env,monkeypatch)
    api.mode="tree-changed"
    with pytest.raises(j.Blocked,match="COMMIT_READBACK"):invoke()
    assert len(api.writes)==4 and not api.pr and len(api.refs)==1


def test_ci_failure_is_not_goal_completion(env,monkeypatch):
    invoke,chat,api,approvals=setup(env,monkeypatch)
    api.mode="step-failed"
    result=invoke()
    assert result["state"]=="draft_ci_failed"
    assert not result["goal_completed"] and not result["independent_review"]
    assert len(api.writes)==6 and result["ci"]["conclusion"]=="success"


def test_public_delegate_routes_runner_to_exact_publication(env,monkeypatch,capsys):
    from codexia_manual_agent import cli
    from codexia_manual_agent.standalone_host import product_cli as c, autonomous_publication as pub
    registry,_,req,api,_=env
    invoke,chat,api,approvals=setup(env,monkeypatch)
    monkeypatch.setattr(c,"launch",chat.launch)
    monkeypatch.setattr("builtins.input",lambda:"START")
    argv=["runtime","delegate","--registry",str(registry),"--repository",req["repository"],
          "--auth-file",req["transport"]["auth_file"],"--runner-image",IMAGE,
          "--attempt","exact","Fix square."]
    assert cli.main(argv)==0
    result=json.loads(capsys.readouterr().out)
    assert result["state"]=="draft_ci_passed" and len(chat.sends)==4 and len(api.writes)==6


def test_pending_ci_resumes_without_approval_or_publication(env,monkeypatch):
    invoke,chat,api,approvals=setup(env,monkeypatch)
    api.mode="pending"
    first=invoke()
    assert first["state"]=="draft_ci_pending" and first["ci"]["run_id"]==33
    api.mode="normal"
    result=invoke()
    assert result["state"]=="draft_ci_passed"
    assert result["publication"]==first["publication"]
    assert len(api.writes)==6 and len(chat.sends)==4 and len(approvals)==1


def test_base_change_at_approval_prevents_publication(env,monkeypatch):
    invoke,chat,api,approvals=setup(env,monkeypatch)
    def approve():
        approvals.append(True)
        api.refs["main"]="1"*40
    with pytest.raises(j.Blocked,match="BASE_MOVED"):
        invoke(approve)
    assert not api.writes and len(chat.sends)==4


def test_real_delegate_preserves_differential_observation(env,monkeypatch):
    from codexia_manual_agent.standalone_host import autonomous_execution as e
    invoke,chat,api,approvals=setup(env,monkeypatch)
    chat.actions.insert(-1,dict(decision="verify",runner="unittest",target="tests"))
    calls=[]
    def run(image,name,runner,target,snapshot):
        calls.append(snapshot["variant"])
        return dict(status="completed",returncode=1 if snapshot["variant"]=="witness_baseline" else 0,
                    output="fixture test process",truncated=False)
    monkeypatch.setattr(e,"run_container",run)
    result=invoke()
    report=result["verification"]["differential"]
    assert report["candidate_sha256"]==result["publication"]["candidate_sha256"]
    assert report["regression"]["transition"]=="exit_0_to_0"
    assert report["witness"]["transition"]=="exit_1_to_0"
    assert not report["behavior_verified"] and not result["goal_completed"]
    assert len(api.writes)==6 and len(chat.sends)==5 and len(approvals)==1
    assert calls==["baseline","regression","witness_baseline","candidate"]
    assert invoke()==result and len(calls)==4

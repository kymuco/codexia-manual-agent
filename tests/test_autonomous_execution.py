"""Execution adapter: exact candidate, bounded container, durable outcome."""
import json
import subprocess
from pathlib import Path

import pytest

from codexia_manual_agent.standalone_host import (
    program_authority as j, git_preparation as p, cwa_transport as u,
)
from test_autonomous_workspace import workspace
from test_autonomous_cognition import AutonomousChat
from test_project_discovery import DiscoveryRead
from test_dw92c_admission import env

IMAGE="sha256:"+"a"*64


def test_container_arguments_no_host_mount_or_network():
    from codexia_manual_agent.standalone_host import autonomous_execution as e
    argv=e.command("docker",IMAGE,"codexia-test-"+"b"*24,"unittest","tests")
    assert argv[:2]==["docker","run"]
    for item in ("--pull=never","--network=none","--read-only","--cap-drop=ALL",
                 "--security-opt=no-new-privileges","--user=65534:65534","--memory=512m"):
        assert item in argv
    assert not any(v.startswith(("-v","--volume","--mount","--env")) for v in argv)
    assert IMAGE in argv
    with pytest.raises(j.Blocked):e.command("docker","python:latest","codexia-test-"+"b"*24,"unittest","tests")
    with pytest.raises(j.Blocked):e.command("docker",IMAGE,"codexia-test-"+"b"*24,"unittest","../tests")


def test_bundle_contains_candidate_and_baseline_differently(env):
    from codexia_manual_agent.standalone_host import autonomous_execution as e
    view,api=workspace(env)
    raw=api.read.raw["src/math.py"]
    view.observe(dict(decision="replace",path="src/math.py",expected_sha256=p.sha(raw),
                      before="return x",after="return x*x"))
    view.observe(dict(decision="create",path="tests/new_test.py",text="assert True\n"))
    baseline=e.bundle(view,"baseline")
    candidate=e.bundle(view,"candidate")
    import base64
    a={x["path"]:base64.b64decode(x["content"]) for x in baseline["files"]}
    b={x["path"]:base64.b64decode(x["content"]) for x in candidate["files"]}
    assert a["src/math.py"]==raw and b["src/math.py"]==raw.replace(b"return x",b"return x*x")
    assert "tests/new_test.py" not in a and b["tests/new_test.py"]==b"assert True\n"
    assert candidate["snapshot_sha256"]!=baseline["snapshot_sha256"]
    assert not api.writes


def test_execution_receipt_is_reused_and_unknown_is_not_replayed(env,tmp_path):
    from codexia_manual_agent.standalone_host import autonomous_execution as e
    view,_=workspace(env)
    action=dict(decision="test",runner="unittest",target="tests",variant="candidate")
    calls=[]
    def run(image,name,runner,target,bundle):
        calls.append(bundle["snapshot_sha256"])
        return dict(status="completed",returncode=1,output="failure",truncated=False)
    path=tmp_path/"one";path.mkdir()
    result=e.perform(path,IMAGE,action,view,run=run)
    assert result["returncode"]==1 and result["candidate_sha256"]==view.candidate()["candidate_sha256"]
    assert e.perform(path,IMAGE,action,view,run=run)==result and len(calls)==1
    path=tmp_path/"two";path.mkdir()
    def lost(*args):
        calls.append("lost")
        raise TimeoutError("unknown")
    with pytest.raises(TimeoutError):e.perform(path,IMAGE,action,view,run=lost)
    with pytest.raises(j.Blocked,match="WORKSPACE_EXECUTION_UNKNOWN"):
        e.perform(path,IMAGE,action,view,run=run)
    assert len(calls)==2


def test_test_result_reaches_model_and_revision_runs_again(env,monkeypatch):
    from codexia_manual_agent.standalone_host import autonomous_execution as e, semantic_discovery as sd
    registry,_,req,api,_=env
    raw=api.read.raw["src/math.py"]
    chat=AutonomousChat([
        dict(decision="read",path="src/math.py",offset=0,count=4000),
        dict(decision="test",runner="unittest",target="tests",variant="baseline"),
        dict(decision="replace",path="src/math.py",expected_sha256=p.sha(raw),before="return x",after="return x*x"),
        dict(decision="test",runner="unittest",target="tests",variant="candidate"),
        dict(decision="finish",summary="Correct square.",remaining="Independent review and publication."),
    ])
    calls=[]
    def run(image,name,runner,target,bundle):
        calls.append(bundle["snapshot_sha256"])
        return dict(status="completed",returncode=1 if len(calls)==1 else 0,
                    output="baseline failed" if len(calls)==1 else "candidate passed",truncated=False)
    monkeypatch.setattr(e,"run_container",run)
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    reader=DiscoveryRead(api)
    def invoke():
        return sd.discover(registry,req["repository"],"Fix square.",
                           req["transport"]["auth_file"],attempt="execution",read=reader,
                           launch=chat.launch,workspace=True,runner_image=IMAGE)
    result=invoke()
    assert result["state"]=="candidate_prepared" and not result["publication_authorized"]
    assert chat.materials[2]["observation"]["returncode"]==1
    assert chat.materials[4]["observation"]["returncode"]==0
    assert result["verification"]["latest_candidate_run"]["returncode"]==0
    assert result["verification"]["independent_review"] is False
    assert len(calls)==2 and len(chat.payloads)==1 and not api.writes
    assert invoke()==result and len(calls)==2 and len(chat.sends)==5

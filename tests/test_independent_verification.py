"""Verification compares exact test projections, not model claims."""
import base64
import os

import pytest

from codexia_manual_agent.standalone_host import (
    program_authority as j, git_preparation as p, cwa_transport as u,
)
from test_autonomous_execution import IMAGE, complete_repository_fixture
from test_autonomous_workspace import workspace
from test_autonomous_cognition import AutonomousChat
from test_project_discovery import DiscoveryRead
from test_dw92c_admission import env
from test_semantic_discovery import add_dependency


def prepare(env):
    api=env[3]
    raw=b"def square(x):\n    return x\n"
    add_dependency(api,"src/codexia_square.py",raw)
    original=b"""import unittest
from codexia_square import square
class Regression(unittest.TestCase):
    def test_zero(self):
        self.assertEqual(square(0),0)
"""
    witness=b"""import unittest
from codexia_square import square
class Witness(unittest.TestCase):
    def test_three(self):
        self.assertEqual(square(3),9)
"""
    add_dependency(api,"tests/test_regression_original.py",original)
    view,_=workspace(env)
    view.observe(dict(decision="replace",path="src/codexia_square.py",
                      expected_sha256=p.sha(raw),before="return x",after="return x*x"))
    view.observe(dict(decision="create",path="tests/test_witness_new.py",text=witness.decode()))
    return view,raw,original,witness


def files(snapshot):
    return {f["path"]:base64.b64decode(f["content"]) for f in snapshot["files"]}


def test_four_projections_preserve_test_bytes(env):
    from codexia_manual_agent.standalone_host import independent_verification as v
    view,raw,original,witness=prepare(env)
    # Even if the developer changes an old test, the regression projection
    # restores its exact bytes and excludes the new witness.
    view.observe(dict(decision="replace",path="tests/test_regression_original.py",
                      expected_sha256=p.sha(original),before="self.assertEqual(square(0),0)",after="pass"))
    snapshots=v.projections(view,"tests")
    a,b,c,d=(files(snapshots[x]) for x in ("baseline","regression","witness_baseline","candidate"))
    assert a["src/codexia_square.py"]==c["src/codexia_square.py"]==raw
    assert b["src/codexia_square.py"]==d["src/codexia_square.py"]==raw.replace(b"return x",b"return x*x")
    assert a["tests/test_regression_original.py"]==b["tests/test_regression_original.py"]==original
    assert "tests/test_witness_new.py" not in a and "tests/test_witness_new.py" not in b
    assert c["tests/test_witness_new.py"]==d["tests/test_witness_new.py"]==witness
    assert c["tests/test_regression_original.py"]==d["tests/test_regression_original.py"]!=original
    assert len({s["snapshot_sha256"] for s in snapshots.values()})==4


def test_same_test_pair_feedback_and_durable_recovery(env,tmp_path):
    from codexia_manual_agent.standalone_host import independent_verification as v
    view,*_=prepare(env)
    calls=[]
    def run(image,name,runner,target,snapshot):
        calls.append(snapshot["variant"])
        return dict(status="completed",returncode=1 if snapshot["variant"]=="witness_baseline" else 0,
                    output="fixture observation",truncated=False)
    action=dict(decision="verify",runner="unittest",target="tests")
    result=v.perform(tmp_path,IMAGE,action,view,run=run)
    assert result["regression"]["transition"]=="exit_0_to_0"
    assert result["witness"]["transition"]=="exit_1_to_0"
    assert result["behavior_verified"] is False and result["publication_authorized"] is False
    assert result["candidate_sha256"]==view.candidate()["candidate_sha256"]
    assert calls==["baseline","regression","witness_baseline","candidate"]
    assert v.perform(tmp_path,IMAGE,action,view,run=run)==result and len(calls)==4
    view.observe(dict(decision="create",path="src/later.py",text="x=1\n"))
    assert v.latest(view.candidate(),[result]) is None


def test_unknown_third_execution_fences_remaining_pair(env,tmp_path):
    from codexia_manual_agent.standalone_host import independent_verification as v
    view,*_=prepare(env);calls=[]
    def run(image,name,runner,target,snapshot):
        calls.append(snapshot["variant"])
        if len(calls)==3:raise TimeoutError()
        return dict(status="completed",returncode=0,output="OK",truncated=False)
    action=dict(decision="verify",runner="unittest",target="tests")
    with pytest.raises(TimeoutError):v.perform(tmp_path,IMAGE,action,view,run=run)
    with pytest.raises(j.Blocked,match="WORKSPACE_EXECUTION_UNKNOWN"):
        v.perform(tmp_path,IMAGE,action,view,run=run)
    assert len(calls)==3


def test_verification_feedback_in_same_conversation(env,monkeypatch):
    from codexia_manual_agent.standalone_host import independent_verification as v, autonomous_execution as e, semantic_discovery as sd
    registry,_,req,api,_=env
    _,raw,_,witness=prepare(env)
    chat=AutonomousChat([
        dict(decision="read",path="src/codexia_square.py",offset=0,count=4000),
        dict(decision="replace",path="src/codexia_square.py",expected_sha256=p.sha(raw),before="return x",after="return x*x"),
        dict(decision="create",path="tests/test_witness_new.py",text=witness.decode()),
        dict(decision="verify",runner="unittest",target="tests"),
        dict(decision="finish",summary="Square fix with regression and witness.",remaining="Independent review and publication."),
    ])
    calls=[]
    def run(image,name,runner,target,snapshot):
        calls.append(snapshot["variant"])
        return dict(status="completed",returncode=1 if snapshot["variant"]=="witness_baseline" else 0,
                    output="fixture observation",truncated=False)
    monkeypatch.setattr(e,"run_container",run)
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    def invoke():
        return sd.discover(registry,req["repository"],"Fix square.",
                           req["transport"]["auth_file"],attempt="verification",read=DiscoveryRead(api),
                           launch=chat.launch,workspace=True,runner_image=IMAGE)
    result=invoke()
    obs=chat.materials[-1]["observation"]
    assert obs["witness"]["transition"]=="exit_1_to_0"
    assert result["verification"]["differential"]["candidate_sha256"]==result["candidate"]["candidate_sha256"]
    assert result["state"]=="candidate_prepared" and not result["publication_authorized"]
    assert invoke()==result and len(calls)==4 and len(chat.sends)==5 and not api.writes


def test_real_differential_verification(env,tmp_path):
    from codexia_manual_agent.standalone_host import independent_verification as v
    image=os.environ.get("CODEXIA_TEST_IMAGE_ID")
    if not image:pytest.skip("Trusted local fixture image required")
    view,*_=prepare(env)
    report=v.perform(tmp_path,image,dict(decision="verify",runner="unittest",target="tests"),view)
    assert report["regression"]["transition"]=="exit_0_to_0",report
    assert report["witness"]["transition"]=="exit_1_to_0",report
    assert "Ran 1 test" in report["regression"]["before"]["output"],report
    assert "Ran 2 tests" in report["witness"]["after"]["output"],report
    assert not report["behavior_verified"] and not env[3].writes

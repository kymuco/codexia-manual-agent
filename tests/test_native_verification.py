"""Exact native draft verification using the existing isolated executor."""
import base64
import os
from pathlib import Path

import pytest
from codexia_manual_agent.standalone_host import (
    native_work as nw, native_review as nr, native_verification as nv,
    git_preparation as p, product_registry as r, program_authority as j,
)
from test_native_feedback import prepare
from test_dw92c_admission import env
from test_semantic_discovery import add_dependency
from test_native_work_link import _verification_fixture

IMAGE="sha256:"+"a"*64
WITNESS=b"""import unittest
from math import square
class Witness(unittest.TestCase):
    def test_three(self):
        self.assertEqual(square(3),9)
"""
# Use a unique import instead of the standard-library math module.
WITNESS=WITNESS.replace(b"from math import square",b"from src.math import square")


def setup(env,monkeypatch):
    api=env[3]
    add_dependency(api,"other.py",b"VALUE=1\n")
    original=api.read.raw["src/math.py"]
    candidate=b"def square(x):\n    return x*x\n"
    assert original!=candidate
    _,chat,api,approvals,feedback,_=prepare(env,monkeypatch,candidate_bytes=candidate)
    linked=nw.link_project(env[0],env[2]["repository"])
    return linked,chat,api,approvals,feedback,original,candidate


def invoke(env,linked,feedback,run,approve=lambda:None,image=IMAGE,witness=WITNESS):
    return nv.verify_native(env[0],linked["work_id"],image,witness,
                            approve=approve,read=feedback.transport["read"],run=run)


def test_native_verification_same_witness_exact_bytes_and_canonical_link(env,monkeypatch):
    linked,chat,api,approvals,feedback,original,candidate=setup(env,monkeypatch)
    calls=[];consents=[]
    def run(image,name,runner,target,snapshot):
        files={x["path"]:base64.b64decode(x["content"]) for x in snapshot["files"]}
        assert files[nv.WITNESS_PATH]==WITNESS
        assert files["src/math.py"]==(original if snapshot["variant"]=="baseline" else candidate)
        assert not any(k.startswith("tests/") for k in files)
        assert runner=="unittest" and target==nv.WITNESS_PATH.rsplit("/",1)[0]
        calls.append(snapshot["variant"])
        return dict(status="completed",returncode=1 if len(calls)==1 else 0,
                    output="fixture observation",truncated=False)
    out=invoke(env,linked,feedback,run,approve=lambda:consents.append(True))
    assert out["comparison"]["transition"]=="exit_1_to_0"
    assert out["publication"]==linked["publication"]
    assert out["evidence_count"]==3 and not out["goal_completed"]
    assert out["behavior_verified"] is False and out["outer_feedback_requests"]==0
    assert len(consents)==1 and calls==["baseline","candidate"]
    assert r.status(env[0],linked["work_id"])["evidence_count"]==3
    again=invoke(env,linked,feedback,run,approve=lambda:pytest.fail("duplicate approval"))
    assert again["comparison"]==out["comparison"] and calls==["baseline","candidate"]
    assert len(chat.sends)==len(approvals)==1 and not api.writes
    # A later owner review appends, rather than reordering existing evidence.
    spec,data=_verification_fixture(linked)
    review=nr.record_review(env[0],linked["work_id"],spec,read=feedback.transport["read"],
                            verifier_read=data.__getitem__,approve=lambda:None)
    assert review["evidence_count"]==4
    feedback()
    assert nw.link_project(env[0],env[2]["repository"])["evidence_count"]==6


def test_native_verification_unknown_execution_is_not_repeated(env,monkeypatch):
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    calls=[]
    def lost(*args):
        calls.append("lost")
        raise TimeoutError("unknown")
    with pytest.raises(TimeoutError):
        invoke(env,linked,feedback,lost)
    with pytest.raises(j.Blocked,match="WORKSPACE_EXECUTION_UNKNOWN"):
        invoke(env,linked,feedback,lost,approve=lambda:pytest.fail("duplicate approval"))
    assert calls==["lost"] and r.status(env[0],linked["work_id"])["evidence_count"]==2
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_native_verification_reviewed_frontier_cannot_insert_earlier_evidence(env,monkeypatch):
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    spec,data=_verification_fixture(linked)
    nr.record_review(env[0],linked["work_id"],spec,read=feedback.transport["read"],
                     verifier_read=data.__getitem__,approve=lambda:None)
    with pytest.raises(j.Blocked,match="NATIVE_VERIFY_REVIEWED"):
        invoke(env,linked,feedback,lambda *a:pytest.fail("execution"))
    assert r.status(env[0],linked["work_id"])["evidence_count"]==3
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_native_verification_decline_and_blob_mismatch_do_not_execute(env,monkeypatch):
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    def decline():raise j.Blocked("DECLINED")
    with pytest.raises(j.Blocked,match="DECLINED"):
        invoke(env,linked,feedback,lambda *a:pytest.fail("execution"),approve=decline)
    assert r.status(env[0],linked["work_id"])["evidence_count"]==2
    original=feedback.transport["read"]
    def tampered(endpoint):
        row=original(endpoint)
        if endpoint.endswith("/git/blobs/"+api.next_tree["src/math.py"]["sha"]):
            return dict(row,content=base64.b64encode(b"bad bytes").decode())
        return row
    feedback.transport["read"]=tampered
    with pytest.raises(j.Blocked,match="AUTONOMOUS_BLOB_CHANGED"):
        invoke(env,linked,feedback,lambda *a:pytest.fail("execution"),
               approve=lambda:pytest.fail("bad snapshot"))
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_real_native_verification(env,monkeypatch):
    image=os.environ.get("CODEXIA_TEST_IMAGE_ID")
    if not image:pytest.skip("Trusted local fixture image required")
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    out=invoke(env,linked,feedback,None,image=image)
    comparison=out["comparison"]
    assert comparison["transition"]=="exit_1_to_0",comparison
    assert "Ran 1 test" in comparison["before"]["output"]
    assert "FAILED (failures=1)" in comparison["before"]["output"]
    assert "Ran 1 test" in comparison["after"]["output"]
    assert "OK" in comparison["after"]["output"]
    assert out["evidence_count"]==3 and not api.writes and len(chat.sends)==1


def test_native_verification_supplies_next_feedback_without_manual_copy(env,monkeypatch):
    from codexia_manual_agent.standalone_host import native_feedback as nf
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    calls=[]
    def run(image,name,runner,target,snapshot):
        calls.append(snapshot["variant"])
        return dict(status="completed",returncode=1 if len(calls)==1 else 0,
                    output="distinct witness outcome",truncated=False)
    result=invoke(env,linked,feedback,run)
    observed=nw.observe_registered(env[0],linked["work_id"],read=feedback.transport["read"])
    assert observed["state"]=="feedback_approval_required"
    assert observed["independent_witness"]["transition"]=="exit_1_to_0"
    assert observed["outer_feedback_requests"]==0 and len(chat.sends)==1
    out=nf.advance_project(env[0],env[2]["repository"],**feedback.transport)
    assert out["state"]=="feedback_observed"
    assert "distinct witness outcome" in chat.sends[1][1]
    assert result["comparison"]["selected_test_bytes_sha256"] in chat.sends[1][1]
    assert "Host-observed differential witness" in chat.sends[1][1]
    assert len(chat.sends)==len(approvals)==2 and not api.writes
    assert nw.link_project(env[0],env[2]["repository"])["evidence_count"]==5
    idle=nf.advance_project(env[0],env[2]["repository"],**feedback.transport)
    assert idle["state"]=="awaiting_new_evidence" and len(chat.sends)==2
    assert calls==["baseline","candidate"]

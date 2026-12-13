"""Portable execution: client has no runner; one trusted worker holds the state."""
import os
from pathlib import Path
import pytest
from codexia_manual_agent.standalone_host import (
    native_verification as nv, native_work as nw, native_feedback as nf,
    program_authority as j, product_registry as r, cwa_transport as u,
    autonomous_execution as ae,
)
from test_native_verification import setup, WITNESS, IMAGE
from test_native_research import Reviewer, research
from test_dw92c_admission import env


def prepare_remote(env,linked,feedback,*,image=IMAGE,witness=WITNESS,approve=lambda:None):
    return nv.verify_native(env[0],linked["work_id"],image,witness,
                            approve=approve,read=feedback.transport["read"],remote=True)


def import_remote(env,linked,feedback,receipt,*,image=IMAGE,witness=WITNESS,
                  approve=lambda:None,import_approve=lambda:None):
    return nv.verify_native(env[0],linked["work_id"],image,witness,
                            approve=approve,read=feedback.transport["read"],
                            remote=True,remote_receipt=receipt,import_approve=import_approve)


def test_remote_round_trip_no_local_execution_and_feedback(env,monkeypatch,tmp_path):
    from codexia_manual_agent.standalone_host import native_remote_witness as rw
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    research(env,linked,feedback,Reviewer())
    monkeypatch.setattr(ae,"run_container",lambda *a:pytest.fail("local execution"))
    consents=[]
    out=prepare_remote(env,linked,feedback,witness=None,approve=lambda:consents.append("export"))
    assert out["state"]=="remote_witness_pending" and out["outer_feedback_requests"]==0
    assert out["execution_observed"] is False and out["goal_completed"] is False
    request=rw.read_request(Path(out["request_path"]))
    assert request["witness_sha256"]==nv.p.sha(WITNESS)
    assert "DO_NOT_EXPORT_AUTH_BYTES" not in j.canonical(request)
    assert r.status(env[0],linked["work_id"])["evidence_count"]==3
    observed=nw.observe_registered(env[0],linked["work_id"],read=feedback.transport["read"])
    assert observed["state"]=="remote_witness_pending" and observed["outer_feedback_requests"]==0
    calls=[]
    def worker(image,name,runner,target,snapshot):
        calls.append(snapshot["variant"])
        return dict(status="completed",returncode=int(snapshot["variant"]=="baseline"),
                    output="remote fixture",truncated=False)
    state=tmp_path/"remote-worker";state.mkdir()
    receipt=rw.execute(request,state,run=worker)
    assert rw.execute(request,state,run=lambda *a:pytest.fail("duplicate"))==receipt
    result=import_remote(env,linked,feedback,receipt,witness=None,
                         approve=lambda:pytest.fail("duplicate export"),
                         import_approve=lambda:consents.append("import"))
    assert result["comparison"]["transition"]=="exit_1_to_0"
    origin=result["comparison"]["execution_origin"]
    assert origin["kind"]=="owner_transferred_remote"
    assert origin["provider_provenance_verified"] is False
    assert result["evidence_count"]==4 and not result["behavior_verified"]
    assert consents==["export","import"] and calls==["baseline","candidate"]
    again=import_remote(env,linked,feedback,receipt,witness=None,
                         approve=lambda:pytest.fail("duplicate export"),
                         import_approve=lambda:pytest.fail("duplicate import"))
    assert again["comparison"]==result["comparison"]
    nf.advance_project(env[0],env[2]["repository"],**feedback.transport)
    assert "owner_transferred_remote" in chat.sends[1][1]
    assert "Does square(3) return nine?" in chat.sends[1][1]
    assert len(chat.sends)==len(approvals)==2 and not api.writes


def test_remote_rejects_wrong_receipt_and_unknown_remote_run(env,monkeypatch,tmp_path):
    from codexia_manual_agent.standalone_host import native_remote_witness as rw
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    out=prepare_remote(env,linked,feedback)
    request=rw.read_request(Path(out["request_path"]))
    state=tmp_path/"worker";state.mkdir()
    calls=[]
    def lost(*a):
        calls.append(1)
        raise TimeoutError("lost")
    with pytest.raises(TimeoutError):rw.execute(request,state,run=lost)
    with pytest.raises(j.Blocked,match="WORKSPACE_EXECUTION_UNKNOWN"):
        rw.execute(request,state,run=lambda *a:pytest.fail("replay"))
    assert len(calls)==1
    state2=tmp_path/"worker2";state2.mkdir()
    receipt=rw.execute(request,state2,run=lambda *a:dict(status="completed",returncode=0,
                                                         output="observed",truncated=False))
    wrong=u.seal(dict({k:v for k,v in receipt.items() if k!="sha256"},request_sha256="0"*64))
    with pytest.raises(j.Blocked,match="REMOTE_WITNESS_RECEIPT"):
        import_remote(env,linked,feedback,wrong,import_approve=lambda:pytest.fail("wrong receipt"))
    assert r.status(env[0],linked["work_id"])["evidence_count"]==2
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_remote_rejects_path_escape_even_with_resealed_digest(env,monkeypatch,tmp_path):
    from codexia_manual_agent.standalone_host import native_remote_witness as rw
    import copy
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    request=rw.read_request(Path(prepare_remote(env,linked,feedback)["request_path"]))
    changed=copy.deepcopy(request)
    snapshot=changed["snapshots"]["baseline"]
    snapshot["files"][0]["path"]="../outside.py"
    snapshot["snapshot_sha256"]=j.digest({k:v for k,v in snapshot.items() if k!="snapshot_sha256"})
    changed=u.seal({k:v for k,v in changed.items() if k!="sha256"})
    state=tmp_path/"worker";state.mkdir()
    with pytest.raises(j.Blocked):
        rw.execute(changed,state,run=lambda *a:pytest.fail("unsafe path"))


def test_real_remote_witness_handoff(env,monkeypatch,tmp_path):
    from codexia_manual_agent.standalone_host import native_remote_witness as rw
    image=os.environ.get("CODEXIA_TEST_IMAGE_ID")
    if not image:pytest.skip("Trusted local fixture image required")
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    out=prepare_remote(env,linked,feedback,image=image)
    request=rw.read_request(Path(out["request_path"]))
    state=tmp_path/"remote-state";state.mkdir()
    receipt=rw.execute(request,state)
    monkeypatch.setattr(ae,"run_container",lambda *a:pytest.fail("local execution"))
    result=import_remote(env,linked,feedback,receipt,image=image)
    assert result["comparison"]["transition"]=="exit_1_to_0",result
    assert "FAILED (failures=1)" in result["comparison"]["before"]["output"]
    assert "OK" in result["comparison"]["after"]["output"]
    assert result["evidence_count"]==3 and not api.writes


def test_remote_import_requires_prior_export_before_approval(env,monkeypatch):
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    with pytest.raises(j.Blocked,match="REMOTE_WITNESS_EXPORT_REQUIRED"):
        import_remote(env,linked,feedback,{},approve=lambda:pytest.fail("approval before export"),
                      import_approve=lambda:pytest.fail("import"))
    root=Path(linked["activity"])
    assert not (root/"verification-v1").exists()
    assert r.status(env[0],linked["work_id"])["evidence_count"]==2
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_remote_resealed_changed_witness_is_not_original_experiment(env,monkeypatch,tmp_path):
    from codexia_manual_agent.standalone_host import native_remote_witness as rw
    import base64,copy
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    request=rw.read_request(Path(prepare_remote(env,linked,feedback)["request_path"]))
    changed=copy.deepcopy(request)
    snapshot=changed["snapshots"]["candidate"]
    row=next(x for x in snapshot["files"] if x["path"]==nv.WITNESS_PATH)
    raw=WITNESS+b"\n# replacement\n"
    row.update(content=base64.b64encode(raw).decode("ascii"),blob=nv.p.oid(raw),sha256=nv.p.sha(raw))
    snapshot["snapshot_sha256"]=j.digest({k:v for k,v in snapshot.items() if k!="snapshot_sha256"})
    changed=u.seal({k:v for k,v in changed.items() if k!="sha256"})
    state=tmp_path/"worker";state.mkdir()
    with pytest.raises(j.Blocked,match="REMOTE_WITNESS_TEST"):
        rw.execute(changed,state,run=lambda *a:pytest.fail("changed witness"))
    assert not list(state.iterdir())

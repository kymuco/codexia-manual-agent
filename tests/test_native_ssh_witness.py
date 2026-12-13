"""Trusted transport contracts: exact request, explicit host, no ambiguous replay."""
import io
import os
from pathlib import Path
import pytest
from codexia_manual_agent.standalone_host import (
    native_verification as nv, native_remote_witness as rw, native_work as nw,
    native_feedback as nf, product_registry as r, program_authority as j,
    autonomous_execution as ae,
)
from test_native_verification import setup, WITNESS, IMAGE
from test_native_research import Reviewer, research
from test_dw92c_admission import env


def profile(tmp_path):
    from codexia_manual_agent.standalone_host import native_ssh_witness as sw
    hosts=tmp_path/"known hosts"
    hosts.write_text("worker.example ssh-ed25519 fixture\n",encoding="utf-8")
    key=tmp_path/"key"
    key.write_text("fixture; never read or export private key bytes",encoding="utf-8")
    return sw.Profile(dict(schema=sw.PROFILE,host="worker.example",port=22,user="witness",
                           known_hosts=str(hosts),identity_file=str(key)))


def transport(env,linked,feedback,ssh,*,approve=lambda:None,image=IMAGE,witness=WITNESS):
    return nv.verify_native(env[0],linked["work_id"],image,witness,approve=approve,
                            read=feedback.transport["read"],remote=True,ssh=ssh)


def test_ssh_one_approval_exact_request_and_automatic_import(env,monkeypatch,tmp_path):
    from codexia_manual_agent.standalone_host import native_ssh_witness as sw
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    research(env,linked,feedback,Reviewer())
    state=tmp_path/"worker";state.mkdir()
    calls=[];consents=[];operations=[]
    def worker(image,name,runner,target,snapshot):
        calls.append(snapshot["variant"])
        return dict(status="completed",returncode=int(snapshot["variant"]=="baseline"),
                    output="trusted fixture",truncated=False)
    # The repository ID is from the actual linked native plan, not a guessed ID.
    rid=nv.nd._read(Path(linked["activity"])/"plan.json")["repository_id"]
    def exchange(argv,payload):
        operations.append(j.strict(payload.decode(),limit=sw.MAX_MESSAGE)["operation"])
        assert argv[-1]==sw.COMMAND and b"fixture; never read" not in payload
        return sw.serve(io.BytesIO(payload),state,env[2]["repository"],rid,IMAGE,run=worker)
    ssh=sw.Transport(profile(tmp_path),exchange=exchange)
    monkeypatch.setattr(ae,"run_container",lambda *a:pytest.fail("controller Docker"))
    out=transport(env,linked,feedback,ssh,witness=None,approve=lambda:consents.append("remote"))
    assert out["comparison"]["transition"]=="exit_1_to_0"
    origin=out["comparison"]["execution_origin"]
    assert origin["kind"]=="ssh_bound_remote" and origin["provider_provenance_verified"] is False
    assert out["evidence_count"]==4 and out["goal_completed"] is False
    assert operations==["execute"] and calls==["baseline","candidate"] and consents==["remote"]
    assert transport(env,linked,feedback,ssh,witness=None,
                     approve=lambda:pytest.fail("duplicate"))["comparison"]==out["comparison"]
    assert operations==["execute"]
    nf.advance_project(env[0],env[2]["repository"],**feedback.transport)
    assert "ssh_bound_remote" in chat.sends[1][1] and "Does square(3) return nine?" in chat.sends[1][1]
    assert len(chat.sends)==len(approvals)==2 and not api.writes


def test_ssh_lost_response_recovers_by_observation_only(env,monkeypatch,tmp_path):
    from codexia_manual_agent.standalone_host import native_ssh_witness as sw
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    state=tmp_path/"worker";state.mkdir()
    rid=nv.nd._read(Path(linked["activity"])/"plan.json")["repository_id"]
    operations=[];runs=[]
    def worker(image,name,runner,target,snapshot):
        runs.append(snapshot["variant"])
        return dict(status="completed",returncode=0,output="done",truncated=False)
    def exchange(argv,payload):
        op=j.strict(payload.decode(),limit=sw.MAX_MESSAGE)["operation"]
        operations.append(op)
        reply=sw.serve(io.BytesIO(payload),state,env[2]["repository"],rid,IMAGE,run=worker)
        if op=="execute":raise TimeoutError("response lost")
        return reply
    ssh=sw.Transport(profile(tmp_path),exchange=exchange)
    with pytest.raises(TimeoutError):transport(env,linked,feedback,ssh)
    assert r.status(env[0],linked["work_id"])["evidence_count"]==2
    assert nw.observe_registered(env[0],linked["work_id"],read=feedback.transport["read"])["state"]=="remote_witness_pending"
    result=transport(env,linked,feedback,ssh,approve=lambda:pytest.fail("duplicate"))
    assert result["comparison"]["transition"]=="exit_0_to_0"
    assert operations==["execute","observe"] and runs==["baseline","candidate"]
    assert result["evidence_count"]==3 and not api.writes


def test_ssh_no_dispatch_on_decline_and_host_key_change(env,monkeypatch,tmp_path):
    from codexia_manual_agent.standalone_host import native_ssh_witness as sw
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    config=profile(tmp_path)
    ssh=sw.Transport(config,exchange=lambda *a:pytest.fail("unexpected transfer"))
    def decline():raise j.Blocked("DECLINED")
    with pytest.raises(j.Blocked,match="DECLINED"):
        transport(env,linked,feedback,ssh,approve=decline)
    assert not (Path(linked["activity"])/"verification-v1").exists()
    def changed():
        Path(config.known_hosts).write_text("changed",encoding="utf-8")
    with pytest.raises(j.Blocked,match="SSH_HOST_KEY_CHANGED"):
        transport(env,linked,feedback,ssh,approve=changed)
    assert len(chat.sends)==len(approvals)==1 and not api.writes


def test_worker_rejects_scope_and_observe_never_starts(env,monkeypatch,tmp_path):
    from codexia_manual_agent.standalone_host import native_ssh_witness as sw
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    out=nv.verify_native(env[0],linked["work_id"],IMAGE,WITNESS,approve=lambda:None,
                         read=feedback.transport["read"],remote=True)
    request=rw.read_request(Path(out["request_path"]))
    rid=request["snapshots"]["baseline"]["repository_id"]
    state=tmp_path/"worker";state.mkdir()
    def call(op,repo=env[2]["repository"],image=IMAGE):
        return sw.serve(io.BytesIO(sw.message(op,request)),state,repo,rid,image,
                        run=lambda *a:pytest.fail("unexpected execution"))
    result=sw.parse_reply(call("observe"),request)
    assert result is None and not list(state.iterdir())
    with pytest.raises(j.Blocked,match="SSH_WORKER_SCOPE"):call("execute",repo="other/repo")
    with pytest.raises(j.Blocked,match="SSH_WORKER_SCOPE"):call("execute",image="sha256:"+"b"*64)
    assert not list(state.iterdir())


def test_profile_disallows_destination_and_command_injection(tmp_path):
    from codexia_manual_agent.standalone_host import native_ssh_witness as sw
    config=profile(tmp_path)
    argv=config.argv("ssh")
    assert argv[-1]==sw.COMMAND and "StrictHostKeyChecking=yes" in argv
    assert "BatchMode=yes" in argv and "ClearAllForwardings=yes" in argv
    for changes in (dict(host="-oProxyCommand=bad"),dict(user="a@b"),
                    dict(port=True),dict(command="sh"),dict(host="host;bad")):
        with pytest.raises(j.Blocked):sw.Profile(dict(config.input,**changes))


def test_real_ssh_protocol_worker_container(env,monkeypatch,tmp_path):
    from codexia_manual_agent.standalone_host import native_ssh_witness as sw
    image=os.environ.get("CODEXIA_TEST_IMAGE_ID")
    if not image:pytest.skip("Trusted local fixture image required")
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    rid=nv.nd._read(Path(linked["activity"])/"plan.json")["repository_id"]
    state=tmp_path/"worker";state.mkdir()
    runner=ae.run_container
    def exchange(argv,payload):
        return sw.serve(io.BytesIO(payload),state,env[2]["repository"],rid,image,run=runner)
    ssh=sw.Transport(profile(tmp_path),exchange=exchange)
    monkeypatch.setattr(ae,"run_container",lambda *a:pytest.fail("controller Docker"))
    out=transport(env,linked,feedback,ssh,image=image)
    assert out["comparison"]["transition"]=="exit_1_to_0",out
    assert "FAILED (failures=1)" in out["comparison"]["before"]["output"]
    assert "OK" in out["comparison"]["after"]["output"]
    assert out["evidence_count"]==3 and not api.writes

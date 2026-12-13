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


def test_real_ssh_loopback_worker(env,monkeypatch,tmp_path):
    """Opt-in disposable loopback sshd; no machine-wide SSH configuration."""
    import getpass
    import shlex
    import shutil
    import socket
    import subprocess
    import sys
    import time
    from codexia_manual_agent.standalone_host import native_ssh_witness as sw

    if os.environ.get("CODEXIA_TEST_SSH_LOOPBACK")!="1":
        pytest.skip("Opt-in loopback SSH fixture required")
    image=os.environ["CODEXIA_TEST_IMAGE_ID"]
    sshd=shutil.which("sshd") or "/usr/sbin/sshd"
    assert Path(sshd).is_file() and shutil.which("ssh") and shutil.which("ssh-keygen")
    assert os.name=="posix" and os.getuid()!=0
    user=getpass.getuser()
    linked,chat,api,approvals,feedback,*_=setup(env,monkeypatch)
    rid=nv.nd._read(Path(linked["activity"])/"plan.json")["repository_id"]
    state=tmp_path/"loopback-state";state.mkdir()
    fixture=tmp_path/"ssh";fixture.mkdir(mode=0o700)
    host=fixture/"host";identity=fixture/"identity";wrong=fixture/"wrong"
    for key in (host,identity,wrong):
        subprocess.run(["ssh-keygen","-q","-t","ed25519","-N","","-f",str(key)],check=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    known=fixture/"known hosts"
    known.write_text(f"[127.0.0.1]:{port} "+host.with_suffix(".pub").read_text(),
                     encoding="utf-8")
    bad=fixture/"wrong hosts"
    bad.write_text(f"[127.0.0.1]:{port} "+wrong.with_suffix(".pub").read_text(),
                   encoding="utf-8")
    fixed=shlex.join([sys.executable,"-I","-m",
        "codexia_manual_agent.standalone_host.native_ssh_witness",
        "--state",str(state),"--repository",env[2]["repository"],
        "--repository-id",str(rid),"--image",image])
    assert '"' not in fixed and "\n" not in fixed
    authorized=fixture/"authorized_keys"
    authorized.write_text('restrict,command="'+fixed+'" '+identity.with_suffix(".pub").read_text(),
                          encoding="utf-8")
    authorized.chmod(0o600)
    config=fixture/"sshd_config"
    config.write_text("\n".join([
        "ListenAddress 127.0.0.1",f"Port {port}",f"HostKey {host}",
        f"PidFile {fixture/'pid'}",f"AuthorizedKeysFile {authorized}",
        f"AllowUsers {user}","PermitRootLogin no","PasswordAuthentication no",
        "KbdInteractiveAuthentication no","PubkeyAuthentication yes",
        "AuthenticationMethods publickey","PermitEmptyPasswords no",
        "DisableForwarding yes","PermitTTY no","StrictModes no","UsePAM yes",
        "LogLevel ERROR",""
    ]),encoding="utf-8")
    # StrictModes=no applies only to this disposable /tmp fixture. The server
    # is loopback-only, time-bounded, and uses only ephemeral test keys.
    subprocess.run(["sudo","-n",sshd,"-t","-f",str(config)],check=True)
    with (fixture/"sshd.log").open("wb") as log:
        server=subprocess.Popen(["sudo","-n","timeout","300s",sshd,"-D","-e","-f",str(config)],
                                stdout=log,stderr=log)
        try:
            for _ in range(100):
                assert server.poll() is None,"loopback sshd exited"
                try:
                    with socket.create_connection(("127.0.0.1",port),timeout=.1):break
                except OSError:time.sleep(.05)
            else:pytest.fail("loopback sshd did not listen")
            values=dict(schema=sw.PROFILE,host="127.0.0.1",user=user,port=port,
                        known_hosts=str(known),identity_file=str(identity))
            ssh=sw.Transport(sw.Profile(values))
            # Inspect real OpenSSH configuration without connecting.
            effective=subprocess.run([*ssh.profile.argv("ssh")[:1],"-G",
                                       *ssh.profile.argv("ssh")[1:]],
                                      check=True,capture_output=True,text=True).stdout
            assert "stricthostkeychecking true" in effective or "stricthostkeychecking yes" in effective
            assert str(known) in effective
            monkeypatch.setattr(ae,"run_container",lambda *a:pytest.fail("controller Docker"))
            result=transport(env,linked,feedback,ssh,image=image)
            assert result["comparison"]["transition"]=="exit_1_to_0",result
            assert "FAILED (failures=1)" in result["comparison"]["before"]["output"]
            assert "OK" in result["comparison"]["after"]["output"]
            root=Path(linked["activity"])/"verification-v1"/"0000"
            request=rw.read_request(root/"remote-request.json")
            receipt=ssh.transfer("observe",request)
            assert receipt==rw.read_receipt(root/"remote-receipt.json")
            assert len(list(state.iterdir()))==1
            with pytest.raises(j.Blocked,match="SSH_OUTCOME_UNKNOWN"):
                sw.Transport(sw.Profile(dict(values,known_hosts=str(bad)))).transfer("observe",request)
            assert result["evidence_count"]==3 and not api.writes and len(chat.sends)==1
        finally:
            server.terminate()
            try:server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill();server.wait(timeout=5)

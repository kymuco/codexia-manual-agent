"""Opt-in SSH adapter for the existing portable witness executor.

The owner configures a dedicated, forced-command SSH account and pinned host
keys. The protocol admits only one exact capsule or observation of its receipt.
Host authentication is not independent attestation of worker code or tests.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading

from codexia_manual_agent.standalone_host import (
    native_remote_witness as rw, program_authority as j, product_registry as r,
    local_storage as rt, cwa_transport as u, chat_provisioning as cp,
    git_preparation as p, project_discovery as d, autonomous_execution as ae,
)

PROFILE="codexia.ssh-witness-profile.v1"
TRANSPORT="ssh-remote-v1"
COMMAND="codexia-witness-v1"
MESSAGE="codexia.ssh-witness-message.v1"
REPLY="codexia.ssh-witness-reply.v1"
MAX_MESSAGE=rw.MAX_REQUEST+2048
MAX_REPLY=rw.MAX_RECEIPT+2048
TIMEOUT=360


def _host(value):
    return (type(value) is str and len(value)<=253 and
            all(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?",x)
                for x in value.split(".")))


def _user(value):
    return type(value) is str and re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}",value)


def endpoint(value):
    j.require(type(value) is dict and set(value)=={
        "host","user","port","known_hosts_sha256","identity_path_sha256"}
        and _host(value["host"]) and _user(value["user"])
        and type(value["port"]) is int and 1<=value["port"]<=65535
        and j.hex64(value["known_hosts_sha256"])
        and j.hex64(value["identity_path_sha256"]),"SSH_PROFILE")
    return value


def _path(value):
    j.require(type(value) is str and Path(value).is_absolute(),"SSH_PROFILE_PATH")
    path=r.safe_path(Path(value))
    s=path.as_posix()
    j.require(path.is_file() and not any(c in s for c in ('"',"'","%","$","\\","\n","\r","\x00")),
              "SSH_PROFILE_PATH")
    return s


def _key_hash(path):
    with Path(path).open("rb") as f:raw=f.read(65537)
    j.require(0<len(raw)<=65536,"SSH_HOST_KEYS")
    return p.sha(raw)


class Profile:
    def __init__(self,value):
        j.require(type(value) is dict and set(value)=={
            "schema","host","port","user","known_hosts","identity_file"}
            and value["schema"]==PROFILE,"SSH_PROFILE")
        self.input=dict(value)
        self.known_hosts=_path(value["known_hosts"])
        self.identity_file=_path(value["identity_file"])
        self._endpoint=endpoint(dict(host=value["host"],port=value["port"],user=value["user"],
            known_hosts_sha256=_key_hash(self.known_hosts),
            identity_path_sha256=j.sha(self.identity_file)))

    @property
    def binding(self):
        return dict(self._endpoint)

    def check(self):
        j.require(_path(self.known_hosts)==self.known_hosts
                  and _path(self.identity_file)==self.identity_file
                  and _key_hash(self.known_hosts)==self._endpoint["known_hosts_sha256"],
                  "SSH_HOST_KEY_CHANGED")

    def argv(self,ssh):
        self.check()
        x=self._endpoint
        # Do not inherit user/system SSH configuration, proxies, agent
        # forwarding or remote command configuration. Use a fixed command.
        options=["BatchMode=yes","StrictHostKeyChecking=yes","UpdateHostKeys=no",
                 "GlobalKnownHostsFile=none",
                 'UserKnownHostsFile="'+self.known_hosts+'"',
                 "IdentitiesOnly=yes","IdentityAgent=none","PasswordAuthentication=no",
                 "KbdInteractiveAuthentication=no","PreferredAuthentications=publickey",
                 "ClearAllForwardings=yes","ForwardAgent=no","ForwardX11=no",
                 "PermitLocalCommand=no","ProxyCommand=none","ProxyJump=none",
                 "ControlMaster=no","ControlPath=none","ConnectTimeout=10",
                 "ServerAliveInterval=15","ServerAliveCountMax=2"]
        return [ssh,"-F","none","-T",*[part for opt in options for part in ("-o",opt)],
                "-i",self.identity_file,"-p",str(x["port"]),"-l",x["user"],x["host"],COMMAND]


def message(operation,request):
    j.require(operation in ("execute","observe"),"SSH_OPERATION")
    rw.validate_request(request)
    return (j.canonical(dict(schema=MESSAGE,operation=operation,request=request))+"\n").encode()


def parse_reply(raw,request):
    j.require(type(raw) is bytes and 0<len(raw)<=MAX_REPLY,"SSH_REPLY_SIZE")
    row=j.strict(raw.decode("utf-8"),limit=MAX_REPLY)
    j.require(set(row)=={"schema","request_sha256","state","receipt"}
              and row["schema"]==REPLY and row["request_sha256"]==request["sha256"],
              "SSH_REPLY_BINDING")
    if row["state"]=="pending":
        j.require(row["receipt"] is None,"SSH_REPLY_PENDING")
        return None
    j.require(row["state"]=="observed","SSH_REPLY_STATE")
    return rw.validate_receipt(row["receipt"],request)


def serve(stream,state,repository,repository_id,image,*,run=None):
    """Trusted forced-command worker; no shell, model or GitHub client.

    Server-owned configuration scopes both execution and observation.
    Observation does not create the worker request directory or launch work.
    """
    raw=stream.read(MAX_MESSAGE+1)
    j.require(type(raw) is bytes and 0<len(raw)<=MAX_MESSAGE,"SSH_MESSAGE_SIZE")
    row=j.strict(raw.decode("utf-8"),limit=MAX_MESSAGE)
    j.require(set(row)=={"schema","operation","request"} and row["schema"]==MESSAGE
              and row["operation"] in ("execute","observe"),"SSH_MESSAGE")
    request=rw.validate_request(row["request"])
    d._repo(repository);ae.image_id(image)
    j.require(type(repository_id) is int and repository_id>0
              and request["image"]==image
              and all(x["repository"]==repository and x["repository_id"]==repository_id
                      for x in request["snapshots"].values()),"SSH_WORKER_SCOPE")
    state=r.safe_path(state)
    j.require(state.is_dir(),"SSH_WORKER_STATE")
    if row["operation"]=="execute":
        receipt=rw.execute(request,state,run=run)
    else:
        path=state/request["sha256"]/"receipt.json"
        receipt=rw.validate_receipt(rw.read_receipt(path),request) if cp._exists(path) else None
    reply=dict(schema=REPLY,request_sha256=request["sha256"],
               state="observed" if receipt is not None else "pending",receipt=receipt)
    raw=(j.canonical(reply)+"\n").encode()
    j.require(len(raw)<=MAX_REPLY,"SSH_REPLY_SIZE")
    return raw


def exchange_process(argv,payload):
    """Bounded binary stdin/stdout; death of SSH is NOT proof of worker death."""
    binary=shutil.which(argv[0])
    j.require(binary is not None,"SSH_CLIENT_UNAVAILABLE")
    proc=subprocess.Popen([binary,*argv[1:]],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,shell=False)
    output=bytearray();errors=[];overflow=[]
    def feed():
        try:
            proc.stdin.write(payload);proc.stdin.close()
        except (OSError,ValueError):errors.append("write")
    def drain():
        try:
            while True:
                block=proc.stdout.read(4096)
                if not block:break
                room=max(0,MAX_REPLY-len(output))
                output.extend(block[:room])
                if len(block)>room:
                    overflow.append(True)
                    proc.kill()
                    break
        except (OSError,ValueError):errors.append("read")
    writer=threading.Thread(target=feed,daemon=True)
    reader=threading.Thread(target=drain,daemon=True)
    writer.start();reader.start()
    try:
        rc=proc.wait(timeout=TIMEOUT)
        writer.join(5);reader.join(5)
        j.require(rc==0 and not errors and not overflow
                  and not writer.is_alive() and not reader.is_alive(),"SSH_OUTCOME_UNKNOWN")
    except BaseException:
        if proc.poll() is None:proc.kill()
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:pass
        raise
    finally:
        if not writer.is_alive():proc.stdin.close()
        if not reader.is_alive():proc.stdout.close()
    return bytes(output)


class Transport:
    def __init__(self,profile,*,exchange=None):
        j.require(type(profile) is Profile,"SSH_PROFILE")
        self.profile=profile
        self.exchange=exchange_process if exchange is None else exchange

    @property
    def binding(self):return self.profile.binding

    def check(self):self.profile.check()

    def transfer(self,operation,request):
        return parse_reply(self.exchange(self.profile.argv("ssh"),message(operation,request)),request)


def _claim(intent,request):
    return dict(intent_sha256=intent["sha256"],request_sha256=request["sha256"],
                endpoint_sha256=j.digest(intent["endpoint"]),operation="execute")


def read_observation(path,intent,request):
    from codexia_manual_agent.standalone_host import native_delegation as nd
    claim=nd._read(path/"ssh-claim.json")
    j.require(claim==u.seal(_claim(intent,request)),"SSH_CLAIM_CHANGED")
    observed=nd._read(path/"ssh-observed.json")
    j.require(set(observed)=={"claim_sha256","receipt","sha256"}
              and observed["claim_sha256"]==claim["sha256"],"SSH_OBSERVATION_CHANGED")
    return rw.validate_receipt(observed["receipt"],request)


def dispatch(path,intent,request,transport):
    """One execute attempt. Every later network exchange is read-only."""
    from codexia_manual_agent.standalone_host import native_delegation as nd
    j.require(type(transport) is Transport and transport.binding==intent["endpoint"],
              "SSH_ENDPOINT_CHANGED")
    transport.check()
    claim_path=path/"ssh-claim.json"
    observation=path/"ssh-observed.json"
    if cp._exists(observation):
        return read_observation(path,intent,request)
    claim=u.seal(_claim(intent,request))
    if cp._exists(claim_path):
        j.require(nd._read(claim_path)==claim,"SSH_CLAIM_CHANGED")
        operation="observe"
    else:
        nd._save(claim_path,_claim(intent,request))
        operation="execute"
    receipt=transport.transfer(operation,request)
    if receipt is None:return None
    nd._save(observation,dict(claim_sha256=claim["sha256"],receipt=receipt))
    return read_observation(path,intent,request)


def main(argv=None):
    parser=argparse.ArgumentParser(description="Dedicated SSH witness forced command.")
    parser.add_argument("--state",type=Path,required=True)
    parser.add_argument("--repository",required=True)
    parser.add_argument("--repository-id",type=int,required=True)
    parser.add_argument("--image",required=True)
    args=parser.parse_args(argv)
    j.require(os.environ.get("SSH_ORIGINAL_COMMAND")==COMMAND,"SSH_FORCED_COMMAND")
    raw=serve(sys.stdin.buffer,args.state,args.repository,args.repository_id,args.image)
    sys.stdout.buffer.write(raw);sys.stdout.buffer.flush()


if __name__=="__main__":
    main()

"""Wheel-only acceptance; copy outside checkout, run clean venv python -I -B.

No genuine credentials, model sends, GitHub writes or remote experiment.
Synthetic sessions remain ungranted. This is an operator proof, not a pilot.
"""
import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import site
import subprocess
import sys
import sysconfig
from uuid import uuid4
import zipfile


def require(ok,code):
    if not ok:
        raise RuntimeError(code)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def verify_install(wheel):
    require(sys.flags.isolated and not sys.flags.optimize and
            sys.prefix!=sys.base_prefix and site.ENABLE_USER_SITE is False,
            "ISOLATED_VENV_REQUIRED")
    require(not os.environ.get("PYTHONPATH") and not os.environ.get("PYTHONHOME"),
            "SOURCE_ENV_PRESENT")
    require(importlib.util.find_spec("tools") is None,"HISTORICAL_TOOLS_VISIBLE")
    dist=importlib.metadata.distribution("codexia-manual-agent")
    purelib=Path(sysconfig.get_path("purelib")).resolve()
    require(Path(dist.locate_file("")).resolve()==purelib,"NOT_INSTALLED_DISTRIBUTION")
    with zipfile.ZipFile(wheel) as z:
        names=[n for n in z.namelist() if not n.endswith("/")]
        require(len(names)==len(set(names)),"DUPLICATE_WHEEL_MEMBER")
        require(not any(n.startswith(("tools/","tests/")) for n in names),
                "HISTORICAL_FILES_IN_WHEEL")
        files=[n for n in names if n.startswith("codexia_manual_agent/")]
        require(bool(files) and any(n.startswith("codexia_manual_agent/prompt_assets/") for n in files),
                "PACKAGE_OR_PROMPT_ASSETS_MISSING")
        for n in files:
            p=Path(dist.locate_file(n)).resolve()
            require(p.is_relative_to(purelib) and p.read_bytes()==z.read(n),
                    "INSTALLED_WHEEL_BYTES_CHANGED:"+n)
        installed={str(p).replace("\\","/") for p in dist.files or ()
                   if str(p).replace("\\","/").startswith("codexia_manual_agent/")
                   and not str(p).endswith(".pyc")}
        require(installed==set(files),"PACKAGE_RECORD_MISMATCH")
    import codexia_manual_agent as package
    require(Path(package.__file__).resolve()==
            purelib/"codexia_manual_agent"/"__init__.py","SOURCE_IMPORT")
    return dict(version=dist.version,wheel_sha256=sha(wheel.read_bytes()),
                verified_package_files=len(files),package_origin=str(package.__file__))


def forbid_network(event,args):
    # Parent-process defense in depth, not an OS sandbox.
    if event in ("socket.connect","socket.getaddrinfo","socket.sendto"):
        raise RuntimeError("VERIFIER_NETWORK_DENIED")


def run():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel",type=Path,required=True)
    parser.add_argument("--mode",choices=("base","web"),required=True)
    parser.add_argument("--evidence",type=Path,required=True)
    args=parser.parse_args()
    wheel=args.wheel.resolve(strict=True)
    evidence=args.evidence.absolute()
    require(not evidence.exists() and not evidence.is_symlink(),"EVIDENCE_EXISTS")
    report=verify_install(wheel)
    sys.addaudithook(forbid_network)

    from codexia_manual_agent.standalone_host import (
        product_admission as a, product_registry as r, product_service as service,
        cwa_transport as u, cwa_preflight, program_authority as j,
        development_session as dev, adaptive_development_session as adaptive,
        research_session as research, local_storage as rt,
        git_preparation as prep, development_ports as ex,
    )
    if args.mode=="web":
        report["cwa"]=cwa_preflight.inspect_distribution()
    else:
        require(importlib.util.find_spec("chatgpt_web_adapter") is None,"BASE_HAS_CWA")
        report["cwa"]=None

    sandbox=Path.cwd()/("install-proof-"+args.mode+"-"+str(uuid4()))
    sandbox.mkdir()
    pilots=sandbox/"pilots";pilots.mkdir()
    registry=sandbox/"registry"
    auth=sandbox/"fixture.json";auth.write_text("NOT_A_REAL_CREDENTIAL",encoding="utf-8")
    exe=Path(sysconfig.get_path("scripts"))/("codexia.exe" if os.name=="nt" else "codexia")
    require(exe.is_file(),"CONSOLE_ENTRYPOINT_MISSING")
    env=dict(os.environ,PYTHONNOUSERSITE="1",PYTHONIOENCODING="utf-8",PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONPATH",None);env.pop("PYTHONHOME",None)

    def process(argv,*,stdin=None):
        return subprocess.run(argv,cwd=sandbox,env=env,input=stdin,
                              capture_output=True,encoding="utf-8",timeout=90,check=False)

    def cli(action,*options,expected=0,stdin=None):
        result=process([str(exe),"runtime",action,*map(str,options)],stdin=stdin)
        require(result.returncode==expected,"CLI_EXIT:"+action+":"+result.stderr[:300])
        return json.loads(result.stdout) if expected==0 else result.stderr

    catalog=cli("catalog")
    require(catalog==a.catalog() and len(catalog["admission"])==3,"CATALOG_CHANGED")
    require(cli("init","--registry",registry,"--pilots",pilots)==
            {"registry":str(registry)},"REGISTRY_INIT")
    require(cli("list","--registry",registry)==[],"REGISTRY_NOT_EMPTY")

    # Synthetic snapshot, not evidence of any real repository.
    raw={"src/math.py":b"def square(x):\n    return x\n",
         "tests/test_math.py":b"from src.math import square\nassert square(2)==4\n"}
    git=prep.GitProfile("example/project",123,"a"*40,"b"*40,
                        tuple((k,prep.oid(v)) for k,v in raw.items()),
                        ("src/math.py",),".github/workflows/ci.yml","c"*40)
    body=dict(schema="codexia.dw92b.git-snapshot.v1",profile=git.manifest,
              profile_sha256=git.identity,files=[prep.file_record(k,v,prep.oid(v)) for k,v in raw.items()],
              workflow_verified_in_tree=True)
    basis=prep.verify_snapshot(git,dict(body,snapshot_sha256=j.digest(body)))
    xp=ex.Profile(17,"owner",(("test",("Tests",)),),("square returns x*x",),polls=2)
    d=research.pinned
    pub=d.publication();pins=d.pins_for(pub);wf=d.workflow(pins)
    full=d.validate(dict(head=d.MERGE,workflow_id=d.AUDIT_ID,workflow_sha256=d.sha(wf),
                         tree=pub["plan"]["tree"],pins=pins,pr=76,audit_run=d.AUDIT_RUN,
                         ci_run=d.CI_RUN,audit_archive=dict(d.AUDIT_META),audit_sha256="d"*64))
    profiles=[
        (dev,"reviewed-draft",dev.p.Profile.create("Installation fixture.",basis,xp),{}),
        (adaptive,"adaptive-development",adaptive.p.Profile.create(
            "Installation fixture.",basis,xp,repair_steps=(("test","Tests"),)),{}),
        (research,"reviewed-research",research.p.Profile.create(
            "Installation fixture.","e"*64,research.ports.deployment_identity(full)),dict(deployment=full)),
    ]
    rows=[]
    roots=[]
    for module,kind,profile,kwargs in profiles:
        root=pilots/kind
        markers=research.MARKERS if module is research else dev.MARKERS
        scope=dict(mode=u.MODE,anchors={
            lane:dict(conversation_id=str(uuid4()),parent_message_id=str(uuid4()),
                      response_sha256=j.sha(markers[lane]))
            for lane in ("worker","controller")},transport=u.settings(auth),reasoning_effort="high")
        s=module.create(root,profile,scope,**kwargs)
        wid=s["work_id"];digest=s["session_sha256"]
        roots.append(root)
        before={p.name:sha(p.read_bytes()) for p in root.iterdir() if p.is_file()}
        record=cli("register","--registry",registry,"--root",root,"--session-sha256",digest)
        require(record==r.entry(registry,wid) and record["kind"]==kind,"REGISTRATION_CHANGED")
        view=cli("status","--registry",registry,"--work",wid)
        require(view==r.status(registry,wid) and view["observed_phase"]=="approval_required"
                and not view["grant_admitted"],"UNEXPECTED_AUTHORITY")
        timeline=cli("timeline","--registry",registry,"--work",wid)
        require(timeline["timeline"][-1]["event_digest"]==view["head_digest"],"TIMELINE_CHANGED")
        bad=cli("arm","--registry",registry,"--work",wid,"--session-sha256","0"*64,expected=1)
        require("HOST_EXACT_FRESH_APPROVAL" in bad,"BAD_APPROVAL_NOT_REJECTED")
        declined=cli("arm","--registry",registry,"--work",wid,"--session-sha256",digest,
                     expected=1,stdin="NO\n")
        require("START_DECLINED" in declined,"DECLINED_START_NOT_REJECTED")
        _,_,ledger,_,_=r.load_session(root)
        require(not ledger.exists() and not list(root.glob("cwa-unified-*")) and
                not (registry/"host-v1").exists(),"UNEXPECTED_EXECUTION_RECORD")
        require(before=={p.name:sha(p.read_bytes()) for p in root.iterdir() if p.is_file()},
                "OBSERVATION_MUTATED_SESSION")
        rows.append(dict(kind=kind,work_id=wid,grant_admitted=False,
                         revision=view["revision"],observation_unchanged=True))

    require(len(cli("list","--registry",registry))==3,"REGISTRY_COUNT")
    status=cli("host-status","--registry",registry)
    require(len(status)==3 and all(not x["armed"] for x in status),"HOST_NOT_IDLE")
    require(cli("sweep","--registry",registry)==[],"UNGRANTED_WORK_ADVANCED")
    # Actual subprocess, not a mock. Ungranted session must stop specifically
    # at the authority boundary, rather than merely fail its imports.
    help_text=service.launch(["--help"],30,capture=True)
    require(b"usage:" in help_text.lower() and b"_observe" in help_text,"CHILD_NOT_INSTALLED")
    child_args=["send","--root",str(roots[0]),"--request",str(uuid4())]
    denied=process([sys.executable,"-I","-B","-m",service.CHILD_MODULE,*child_args])
    require(denied.returncode!=0 and "HOST_EXISTING_GRANT_REQUIRED" in denied.stderr,
            "CHILD_NOT_REJECTED_AT_AUTHORITY_BOUNDARY")
    try:
        service.launch(child_args,30)
    except j.Blocked as exc:
        require(str(exc)=="UNIFIED_CHILD_STOPPED_NO_REPLAY","CHILD_FAILURE_CHANGED")
    else:
        raise RuntimeError("UNGRANTED_CHILD_NOT_BLOCKED")
    require(all(not list(root.glob("cwa-unified-*")) for root in roots),"CHILD_CREATED_EFFECT_RECORD")
    require(not any(n=="tools" or n.startswith("tools.") for n in sys.modules),"HISTORICAL_IMPORT")
    report.update(mode=args.mode,checks=rows,console_entrypoint=True,
                  actual_child_help=True,ungranted_child_blocked=True,
                  historical_tools_imported=False,fixture_only=True,
                  model_sends=0,github_writes=0,live_completion_verified=False,
                  status="INSTALLATION_CHECK_PASS")
    rt.write_new(evidence,report)
    print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)


if __name__=="__main__":
    run()

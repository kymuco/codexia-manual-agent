"""P1a: one command on the existing preparation/admission/host route."""
from pathlib import Path
import re
import time

from codexia_manual_agent.standalone_host import (
    chat_provisioning as cp, product_admission as a, product_registry as r,
    program_authority as j, local_storage as rt, cwa_transport as u,
)
from codexia_manual_agent.standalone_host.persistent_host import MAX_SLICES, binding, history


def _request(profile, goal):
    j.require(type(profile) is dict and "purpose" not in profile and "chats" not in profile,
              "DELEGATE_PROFILE_FIELDS")
    j.require(profile.get("pack") in ("reviewed-draft","adaptive-development"),
              "DELEGATE_DEVELOPMENT_ONLY")
    req=cp.request_for_admission(dict(profile,purpose=goal))
    return {k:v for k,v in req.items() if k!="chats"}


def _saved_plan(registry,pilots,path,request):
    plan=rt.read_json(r.safe_path(path))
    j.require(type(plan) is dict and set(plan)=={"schema","plan_id","registry","pilots",
              "created","expires","request","profile","workflow","scope","authority","plan_sha256"}
              and plan["schema"]==a.PLAN
              and plan["authority"]=="none; local admission only; separate START required"
              and plan["plan_sha256"]==j.digest({k:v for k,v in plan.items() if k!="plan_sha256"})
              and plan["registry"]==str(registry) and plan["pilots"]==str(pilots),
              "DELEGATE_PLAN_CHANGED")
    r.identity(plan["plan_id"])
    j.require(type(plan["created"]) is int and type(plan["expires"]) is int
              and plan["expires"]==plan["created"]+a.TTL, "DELEGATE_PLAN_CHANGED")
    normalized=a.normalize(plan["request"])
    j.require(normalized==plan["request"] and {k:v for k,v in normalized.items() if k!="chats"}==request,
              "DELEGATE_PLAN_CHANGED")
    prep=cp._root(registry,path)
    job=cp._load_job(prep)
    j.require(job["request"]==request and job["basis_sha256"]==j.digest(
        dict(profile=plan["profile"],workflow=plan["workflow"])), "DELEGATE_PLAN_CHANGED")
    anchors={}
    for lane in cp.LANES:
        receipt=cp._read_receipt(r.safe_path(prep/lane),cp._intent(job,lane),job,lane)
        anchors[lane]=receipt["anchor"]
    j.require(plan["scope"]==dict(mode=u.MODE,anchors=anchors,transport=job["settings"],
                                reasoning_effort="high")
              and normalized["chats"]=={k:v["conversation_id"] for k,v in anchors.items()},
              "DELEGATE_PLAN_CHANGED")
    return plan


def _session(registry,root,plan):
    s,_,_,kind,_=r.load_session(root)
    j.require(s["profile"]==plan["profile"] and s["scope"]==plan["scope"]
              and s["effect_mode"]=="github-live" and kind==plan["request"]["pack"],
              "DELEGATE_SESSION_CHANGED")
    # Do not infer a successful registration from a session directory alone.
    j.require(s["work_id"] in r.ids(registry),"DELEGATE_REGISTRATION_INTERRUPTED")
    rec=r.entry(registry,s["work_id"])
    j.require(rec["root"]==str(root) and rec["session_sha256"]==s["session_sha256"],
              "DELEGATE_SESSION_CHANGED")
    return s


def _preview(plan,progress):
    req=plan["request"];ex=req["execution"]
    # JSON escapes control characters in untrusted goal/path strings. No auth
    # path, chat UUID, full source file or raw provider data in the preview.
    progress("Review the delegated work:")
    for label,value in (
        ("Project",req["repository"]),("Goal",req["purpose"]),
        ("Pinned base",plan["profile"]["basis"]["profile"]["commit"]),
        ("Context files",req["paths"]),("Editable files",req["edit_paths"]),
        ("Success criteria",ex["criteria"]),("GitHub actor",ex["actor"]),
        ("Independent CI",dict(workflow_id=ex["workflow_id"],jobs=ex["jobs"])),
        ("Maximum rounds",req["max_rounds"]),
        ("Quality revision",req.get("quality_revision",False)),
        ("Publication","Public isolated draft PR only; no merge. Candidate code may execute in CI."),
        ("Model context","Pinned source files and goal will be sent to the configured ChatGPT account."),
    ):
        progress(label+": "+j.canonical(value))


def _result(view,reason=None):
    fields=("work_id","repository","state","observed_phase","completion_id","publication","ci","revoked")
    result={k:view[k] for k in fields}
    if reason is not None:result["stop_reason"]=reason
    return result


def _report(registry,root,wid,service,progress,reason=None):
    # Canonical completion and operational closure are distinct. Observe both
    # under the same locks used by the host; no recovery write is performed.
    with rt.owner(registry):
        with rt.owner(root):
            view=r.status(registry,wid)
            path=registry/"host-v1"/wid
            if cp._exists(path) or view["grant_admitted"]:
                j.require(cp._exists(path/"arm.json"),"DELEGATE_ARM_INTERRUPTED")
                _,host_path,arm=service.host.load_arm(registry,wid)
                _,_,after,_,pending=history(host_path,arm)
                if pending:
                    reason="slice_recovery_required"
                elif binding(view)!=after:
                    reason="frontier_changed_outside_host"
            if reason=="slice_recovery_required":
                progress("Execution history needs reconciliation. No effects will be replayed.")
            else:
                progress("Work status: "+view["observed_phase"])
            return _result(view,reason)


def delegate(registry,profile,goal,*,service,approve,progress=lambda _:None,attempt="default",expected_basis=None,discovery_identity=None):
    """One explicitly delegated Work, with stable identity across restarts."""
    request=_request(profile,goal)
    j.require(type(attempt) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,64}",attempt),
              "DELEGATE_ATTEMPT")
    registry,pilots=r.base(registry)
    folder=registry.parent/("delegations-"+j.sha(str(registry)))
    job_identity=dict(request=request,attempt=attempt)
    if discovery_identity is not None:
        j.require(j.hex64(discovery_identity),"DELEGATE_DISCOVERY_IDENTITY")
        job_identity["discovery_identity"]=discovery_identity
    job=folder/j.digest(job_identity)
    j.require(not folder.is_relative_to(pilots),"DELEGATE_STORAGE_SCOPE")
    cp._folder(folder);cp._folder(job)
    path=job/"plan.json"
    with rt.owner(job):
        if not cp._exists(path):
            cp.prepare(registry,request,path,**a.adapters(cp.request_for_admission(request),
                       launch=service.launch),launch=service.launch,progress=progress,expected_basis=expected_basis)
        plan=_saved_plan(registry,pilots,path,request)
        j.require(expected_basis is None or expected_basis==j.digest(dict(profile=plan['profile'],workflow=plan['workflow'])),'DISCOVERY_BASIS_CHANGED')
        root=pilots/("dw92c-admission-"+plan["plan_id"])
        s=_session(registry,root,plan) if cp._exists(root) else None
        if s is None:
            j.require(plan["created"]<=int(time.time())<plan["expires"],"ADMISSION_PLAN_EXPIRED")
            _preview(plan,progress)
            approve()
            out=a.submit(registry,plan,plan["plan_sha256"],
                         **a.adapters(plan["request"],launch=service.launch))
            s=_session(registry,root,plan)
            j.require(out["work_id"]==s["work_id"] and out["execution_authorized"] is False,
                      "DELEGATE_SUBMISSION_CHANGED")
            approved=True
        else:
            approved=False
        wid=s["work_id"]
        view=r.status(registry,wid)
        host_path=registry/"host-v1"/wid
        if view["observed_phase"]=="approval_required":
            j.require(not cp._exists(host_path),"DELEGATE_ARM_INTERRUPTED")
            if not approved:
                _preview(plan,progress)
                approve()
            service.arm(registry,wid,s["session_sha256"])
            progress("Work started. Codexia will handle routine decisions.")
        elif view["observed_phase"]=="active_observed":
            # A grant without a final durable arm record is not resumable.
            j.require(cp._exists(host_path/"arm.json"),"DELEGATE_ARM_INTERRUPTED")
            progress("Continuing the existing Work.")
        else:
            return _report(registry,root,wid,service,progress)
        for _ in range(MAX_SLICES):
            tick=service.host.tick(registry,wid)
            view=r.status(registry,wid)
            if view["observed_phase"]!="active_observed":
                return _report(registry,root,wid,service,progress)
            if tick["reason"]!="bound_exhausted":
                return _report(registry,root,wid,service,progress,tick["reason"])
            progress("Work progressed; continuing automatically.")
        return _report(registry,root,wid,service,progress,"slice_limit")

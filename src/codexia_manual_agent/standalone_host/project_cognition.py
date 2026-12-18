"""Project-scoped ownership of a research conversation, not Work authority.

Append-only claim/settlement pairs. A pending claim cannot be reassigned just
because a process lock was released. A sealed local receipt is evidence of a
settled research turn, never evidence that proposed code was implemented.
"""
from pathlib import Path
import re

from codexia_manual_agent.standalone_host import (
    chat_provisioning as cp, cwa_transport as u, local_storage as rt,
    product_registry as r, program_authority as j, repository_intelligence as ri, generalized_development as gd, autonomous_cognition as ac, autonomous_workspace as aw, autonomous_execution as ae, independent_verification as iv,
)

SCHEMA="codexia.project-cognition.v1"
JOB_SCHEMA="codexia.semantic-discovery.v4"
NATIVE_SCHEMA="codexia.native-delegation.v1"


def location(job):
    ident=job["identity"]
    registry,_=r.base(ident["registry"])
    return registry.parent/("project-cognition-"+j.sha(str(registry)))/j.sha(ident["repository"].casefold())


def folder(job):
    path=location(job)
    _,pilots=r.base(job["identity"]["registry"])
    j.require(not path.is_relative_to(pilots),"PROJECT_RESEARCH_STORAGE_SCOPE")
    cp._folder(path.parent)
    return cp._folder(path)


def _job_root(ident):
    registry=Path(ident["registry"])
    return registry.parent/("semantic-discoveries-"+j.sha(str(registry)))/j.digest(ident)


def _read(path):
    return u.read_sealed(r.safe_path(path))


def _project(path,job):
    row=_read(path/"project.json")
    ident=job["identity"]
    j.require(set(row)=={"schema","registry","repository","repository_id","settings","sha256"}
              and row["schema"]==SCHEMA and row["registry"]==ident["registry"]
              and row["repository"]==ident["repository"] and row["settings"]==job["settings"]
              and type(row["repository_id"]) is int and row["repository_id"]>0,
              "PROJECT_RESEARCH_SCOPE_CHANGED")
    return row


def _receipt(root,stage,*,limit=8192):
    path=r.safe_path(root/stage)
    intent=_read(path/"intent.json")
    return cp._read_turn_receipt(path,intent,lambda text: bool(text.strip()) and len(text.encode("utf-8"))<=limit)


def _outcome(claim,kind):
    ident=claim["identity"]
    root=r.safe_path(_job_root(ident))
    job=_read(root/"job.json")
    j.require(job["schema"] in (JOB_SCHEMA,ri.SCHEMA,gd.SCHEMA,ac.SCHEMA,aw.SCHEMA,ae.SCHEMA,iv.SCHEMA,NATIVE_SCHEMA) and job["identity"]==ident
              and job["sha256"]==claim["job_sha256"],"PROJECT_RESEARCH_JOB_CHANGED")
    row=_read(root/("result.json" if kind=="result" else "stop.json"))
    j.require(row["job"]==job["sha256"],"PROJECT_RESEARCH_OUTCOME_CHANGED")
    if job["schema"]==NATIVE_SCHEMA:
        j.require(kind=="result" and set(row)=={"job","result","sha256"}
                  and row["result"]["goal"]==ident["goal"]
                  and row["result"]["state"] in ("draft_ci_passed","draft_ci_failed")
                  and row["result"]["goal_completed"] is False,"NATIVE_OUTCOME_CHANGED")
        receipt=_receipt(root,"native-turn",limit=64000)
        from . import native_watch
        receipt=native_watch.replay(root,row["result"].get("outer_chat_requests",1),receipt)
        j.require(receipt["sha256"]==row["result"]["chat_receipt_sha256"],"NATIVE_RECEIPT_CHANGED")
        return row,receipt
    if kind=="result":
        j.require(set(row)=={"job","result","sha256"} and row["result"]["goal"]==ident["goal"],
                  "PROJECT_RESEARCH_OUTCOME_CHANGED")
        evidence=row["result"]["evidence"]["semantic"]
        stage=evidence["final_stage"] if job["schema"] in (ri.SCHEMA,gd.SCHEMA,ac.SCHEMA,aw.SCHEMA,ae.SCHEMA,iv.SCHEMA) else "assess"
        j.require(ac.is_stage(stage) if job["schema"] in (ac.SCHEMA,aw.SCHEMA,ae.SCHEMA,iv.SCHEMA) else stage in ri.STAGES[1:],"PROJECT_RESEARCH_OUTCOME_CHANGED")
        expected=evidence["assessment_receipt"]
    else:
        fields={"job","stage","receipt_sha256","reason","sha256"}
        if job["schema"] in (ri.SCHEMA,gd.SCHEMA,ac.SCHEMA,aw.SCHEMA,ae.SCHEMA,iv.SCHEMA):
            fields.add("code")
            j.require(row.get("code") in ri.STOP_CODES,"PROJECT_RESEARCH_OUTCOME_CHANGED")
        j.require(kind=="stop" and set(row)==fields
                  and (ac.is_stage(row["stage"]) if job["schema"] in (ac.SCHEMA,aw.SCHEMA,ae.SCHEMA,iv.SCHEMA) else row["stage"] in (ri.STAGES if job["schema"] in (ri.SCHEMA,gd.SCHEMA) else ("select","assess"))),
                  "PROJECT_RESEARCH_OUTCOME_CHANGED")
        stage=row["stage"];expected=row["receipt_sha256"]
    receipt=_receipt(root,stage)
    j.require(receipt["sha256"]==expected,"PROJECT_RESEARCH_RECEIPT_CHANGED")
    return row,receipt


def _settlement(claim,kind):
    outcome,receipt=_outcome(claim,kind)
    return u.seal(dict(claim_sha256=claim["sha256"],kind=kind,outcome_sha256=outcome["sha256"],
                       receipt_sha256=receipt["sha256"],anchor=receipt["anchor"]))


def _history(path,job):
    project=_project(path,job)
    entries=sorted(p.name for p in path.iterdir() if p.name.endswith((".claim.json",".settled.json")))
    claims=[name for name in entries if name.endswith(".claim.json")]
    settled=[name for name in entries if name.endswith(".settled.json")]
    j.require(len(settled) in (len(claims),len(claims)-1),"PROJECT_RESEARCH_HISTORY")
    records=[];previous=None;seen=set();last=None
    for i,name in enumerate(claims,1):
        prefix=f"{i:012d}"
        j.require(name==prefix+".claim.json","PROJECT_RESEARCH_HISTORY")
        claim=_read(path/name)
        ident=claim["identity"]
        j.require(set(claim)=={"project_sha256","sequence","identity","job_sha256","previous","prior_settlement","sha256"}
                  and claim["project_sha256"]==project["sha256"] and claim["sequence"]==i
                  and claim["previous"]==previous and claim["prior_settlement"]==last
                  and ident["registry"]==project["registry"] and ident["repository"]==project["repository"]
                  and ident["auth_file"]==project["settings"]["auth_file"]
                  and j.hex64(claim["job_sha256"]) and claim["job_sha256"] not in seen,
                  "PROJECT_RESEARCH_HISTORY")
        seen.add(claim["job_sha256"])
        finish=prefix+".settled.json"
        if i<=len(settled):
            j.require(settled[i-1]==finish,"PROJECT_RESEARCH_HISTORY")
            row=_read(path/finish)
            j.require(row.get("kind") in ("result","stop") and row==_settlement(claim,row["kind"]),
                      "PROJECT_RESEARCH_SETTLEMENT_CHANGED")
            # Do not inherit a write-capable native development chat into a managed read-only turn.
            prior_job=_read(r.safe_path(_job_root(ident)/"job.json"))
            previous=None if prior_job["schema"]==NATIVE_SCHEMA else dict(anchor=row["anchor"],sha256=row["receipt_sha256"])
            last=row["sha256"]
        else:row=None
        records.append((claim,row))
    return project,records,previous,last


def reserve(path,job,repository_id):
    """Caller holds project ownership lock throughout discovery."""
    ident=job["identity"]
    j.require(type(repository_id) is int and repository_id>0,"PROJECT_RESEARCH_REPOSITORY")
    meta=u.seal(dict(schema=SCHEMA,registry=ident["registry"],repository=ident["repository"],
                     repository_id=repository_id,settings=job["settings"]))
    if not cp._exists(path/"project.json"):
        rt.write_new(path/"project.json",meta)
    project,records,previous,last=_history(path,job)
    j.require(meta==project,"PROJECT_RESEARCH_SCOPE_CHANGED")
    matches=[(c,s) for c,s in records if c["job_sha256"]==job["sha256"]]
    if matches:
        claim,settled=matches[0]
        j.require(settled is None and claim["identity"]==ident,"PROJECT_RESEARCH_ALREADY_SETTLED")
        return claim
    if records and records[-1][1] is None:
        # The previous process may have stopped after persisting its result
        # but before releasing project ownership. Reconcile exact local
        # evidence, never re-send, refresh, or abandon the earlier turn.
        prior=records[-1][0]
        prior_root=r.safe_path(_job_root(prior["identity"]))
        has_result=cp._exists(prior_root/"result.json")
        has_stop=cp._exists(prior_root/"stop.json")
        j.require(has_result or has_stop,"PROJECT_RESEARCH_PENDING")
        j.require(not (has_result and has_stop),"PROJECT_RESEARCH_OUTCOME_CHANGED")
        value=_settlement(prior,"result" if has_result else "stop")
        rt.write_new(path/f"{prior['sequence']:012d}.settled.json",value)
        project,records,previous,last=_history(path,job)
    # A native continuation has its own immutable round receipts. Do not let
    # another activity replace an approved but unsettled continuation.
    _guard_feedback(records,job)
    sequence=len(records)+1
    claim=u.seal(dict(project_sha256=project["sha256"],sequence=sequence,identity=ident,
                      job_sha256=job["sha256"],previous=previous,prior_settlement=last))
    rt.write_new(path/f"{sequence:012d}.claim.json",claim)
    return claim


def _guard_feedback(records,job):
    if not records or records[-1][0]["job_sha256"]==job["sha256"]:
        return
    prior_root=r.safe_path(_job_root(records[-1][0]["identity"]))
    if cp._exists(prior_root/"completion-acceptance.json"):
        from codexia_manual_agent.standalone_host import native_work as nw
        prior_job=_read(prior_root/"job.json")
        j.require(r.status(job["identity"]["registry"],nw._work_id(prior_job))["state"]=="completed",
                  "NATIVE_ACCEPTANCE_PENDING")
    successor=prior_root/"successor-v1"
    if cp._exists(successor/"turn"/"claimed.json"):
        j.require(cp._exists(successor/"result.json"),"NATIVE_SUCCESSOR_PENDING")
    feedback=prior_root/"feedback-v1"
    if cp._exists(feedback):
        for path in r.safe_path(feedback).iterdir():
            if cp._exists(path/"approval.json"):
                j.require(cp._exists(path/"result.json"),"NATIVE_FEEDBACK_PENDING")


def guard_feedback(path,job):
    """Check an earlier approved continuation before requesting new approval."""
    if cp._exists(path/"project.json"):
        _,records,_,_=_history(path,job)
        _guard_feedback(records,job)


def pending(job):
    """Child read-only guard: only the reserved job may issue a new turn."""
    path=r.safe_path(location(job))
    _,records,_,_=_history(path,job)
    j.require(bool(records) and records[-1][1] is None
              and records[-1][0]["job_sha256"]==job["sha256"]
              and records[-1][0]["identity"]==job["identity"],"PROJECT_RESEARCH_NOT_OWNER")
    return records[-1][0]


def settle(path,job,kind):
    """Idempotent local settlement after exact final result or explicit stop."""
    _,records,_,_=_history(path,job)
    matches=[(c,s) for c,s in records if c["job_sha256"]==job["sha256"]]
    j.require(len(matches)==1,"PROJECT_RESEARCH_NOT_OWNER")
    claim,old=matches[0]
    value=_settlement(claim,kind)
    if old is not None:
        j.require(old==value,"PROJECT_RESEARCH_SETTLEMENT_CHANGED")
        return
    j.require(records[-1][0]==claim,"PROJECT_RESEARCH_NOT_OWNER")
    rt.write_new(path/f"{claim['sequence']:012d}.settled.json",value)

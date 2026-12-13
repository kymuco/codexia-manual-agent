"""Owner-selected independent CI evidence and a revision-bound review pause.

This is observation, not semantic completion or a grant. The operator trusts
the exact verifier revision and its mapping to the target, not merely green CI.
The host independently acquires metadata; it does not execute verifier code,
interpret logs as instructions, or admit model effects.
"""
import re
import subprocess
from codexia_manual_agent.standalone_host import (
    native_delegation as nd, project_discovery as d, project_cognition as pc,
    product_registry as r, chat_provisioning as cp, local_storage as rt,
    cwa_transport as u, program_authority as j,
)

SCHEMA="codexia.native-review.v1"
SPEC="codexia.native-review-verifier.v1"
DISCOVERY="codexia.native-review-discovery.v1"
FIELDS={"schema","target_repository","target_head","target_tree",
        "verifier_repository","verifier_repository_id","verifier_commit",
        "workflow_id","workflow_path","run_id","job_id","job_name","step_name"}


def validate_spec(spec,repository,publication):
    j.require(type(spec) is dict and set(spec)==FIELDS and spec["schema"]==SPEC,
              "NATIVE_REVIEW_SPEC")
    j.require(spec["target_repository"]==repository
              and spec["target_head"]==publication["head"]
              and spec["target_tree"]==publication["tree"],"NATIVE_REVIEW_TARGET")
    j.require(d._repo(spec["verifier_repository"])!=repository
              and nd.p.hex40(spec["verifier_commit"])
              and all(type(spec[k]) is int and spec[k]>0 for k in
                      ("verifier_repository_id","workflow_id","run_id","job_id"))
              and type(spec["workflow_path"]) is str
              and re.fullmatch(d.WORKFLOW,spec["workflow_path"])
              and all(type(spec[k]) is str and 0<len(spec[k])<=160
                      and not any(ord(c)<32 for c in spec[k]) for k in
                      ("job_name","step_name")), "NATIVE_REVIEW_SPEC")


def validate_input(spec,repository,publication):
    if type(spec) is dict and spec.get("schema")==DISCOVERY:
        j.require(set(spec)==FIELDS-{"run_id","job_id"},"NATIVE_REVIEW_DISCOVERY_SPEC")
        # Validate exactly the same target and verifier fields as the resolved
        # v1 receipt. The placeholder IDs are never queried or persisted.
        validate_spec(dict(spec,schema=SPEC,run_id=1,job_id=1),repository,publication)
    else:
        validate_spec(spec,repository,publication)


def _endpoints(spec):
    prefix="repos/"+d._repo(spec["verifier_repository"])
    if spec["schema"]==DISCOVERY:
        j.require(type(spec["workflow_id"]) is int and spec["workflow_id"]>0
                  and nd.p.hex40(spec["verifier_commit"]),"NATIVE_REVIEW_DISCOVERY_SPEC")
        query=(prefix+"/actions/workflows/"+str(spec["workflow_id"])+
               "/runs?event=push&head_sha="+spec["verifier_commit"]+"&per_page=100")
        return ("user",prefix,query)
    run=prefix+"/actions/runs/"+str(spec["run_id"])
    return ("user",prefix,run,run+"/jobs?per_page=100")


class VerifierRead:
    def __init__(self,spec,*,run=subprocess.run):
        self.allowed=_endpoints(spec)
        self.run=run

    def __call__(self,endpoint):
        j.require(endpoint in self.allowed,"NATIVE_REVIEW_GET_SCOPE")
        try:
            out=self.run(["gh","api",endpoint,"--hostname","github.com","--method","GET"],
                         capture_output=True,encoding="utf-8",timeout=60,check=False)
        except (OSError,UnicodeError,subprocess.TimeoutExpired):
            raise j.Blocked("NATIVE_REVIEW_READ_FAILED") from None
        j.require(out.returncode==0,"NATIVE_REVIEW_READ_FAILED")
        return j.strict('{"value":'+out.stdout+'}',limit=4_000_000)["value"]


def _verify_repository(spec,login,read):
    user,repo,*_=_endpoints(spec)
    j.require(read(user).get("login")==login,"NATIVE_REVIEW_LOGIN")
    row=read(repo)
    rid=spec["verifier_repository_id"]
    j.require(row.get("id")==rid and row.get("full_name")==spec["verifier_repository"]
              and row.get("private") is False,"NATIVE_REVIEW_REPOSITORY")


def _verify_run(spec,login,row):
    rid=spec["verifier_repository_id"]
    j.require(type(row) is dict and all(row.get(k)==v for k,v in dict(id=spec["run_id"],
                 workflow_id=spec["workflow_id"],path=spec["workflow_path"],
                 head_sha=spec["verifier_commit"],event="push",run_attempt=1,
                 status="completed",conclusion="success").items())
              and row.get("actor",{}).get("login")==login
              and row.get("triggering_actor",{}).get("login")==login
              and row.get("repository",{}).get("id")==rid
              and row.get("head_repository",{}).get("id")==rid,"NATIVE_REVIEW_RUN")
def _jobs(read,endpoint):
    data=read(endpoint)
    rows=data.get("jobs")
    j.require(type(rows) is list and 1<=len(rows)<=100 and data.get("total_count")==len(rows)
              and all(type(x) is dict for x in rows),"NATIVE_REVIEW_JOBS")
    return rows


def resolve(spec,login,read=None):
    """Resolve only the owner-pinned verifier commit and named workflow/job.

    Do not search for a green run: the complete exact query must contain one
    run, and that run must itself be successful on its first attempt. Ambiguous,
    pending, failed, or incomplete observations are blocked before approval.
    """
    if spec["schema"]==SPEC:
        return spec
    discover_read=VerifierRead(spec) if read is None else read
    _verify_repository(spec,login,discover_read)
    data=discover_read(_endpoints(spec)[2])
    runs=data.get("workflow_runs")
    j.require(type(runs) is list and data.get("total_count")==len(runs)==1
              and type(runs[0]) is dict and type(runs[0].get("id")) is int
              and runs[0]["id"]>0,"NATIVE_REVIEW_DISCOVERY_RUN")
    resolved=dict(spec,schema=SPEC,run_id=runs[0]["id"],job_id=1)
    _verify_run(resolved,login,runs[0])
    exact_read=VerifierRead(resolved) if read is None else read
    # Resolve a single named job, not any successful job from this run.
    rows=_jobs(exact_read,_endpoints(resolved)[3])
    jobs=[x for x in rows if x.get("name")==spec["job_name"]]
    j.require(len(jobs)==1 and type(jobs[0].get("id")) is int and jobs[0]["id"]>0,
              "NATIVE_REVIEW_DISCOVERY_JOB")
    return dict(resolved,job_id=jobs[0]["id"])


def verify(spec,login,read):
    _verify_repository(spec,login,read)
    _,_,run,jobs=_endpoints(spec)
    _verify_run(spec,login,read(run))
    rows=_jobs(read,jobs)
    selected=[x for x in rows if x.get("id")==spec["job_id"]]
    j.require(len(selected)==1 and all(selected[0].get(k)==v for k,v in dict(
        run_id=spec["run_id"],run_attempt=1,head_sha=spec["verifier_commit"],
        name=spec["job_name"],status="completed",conclusion="success").items()),
        "NATIVE_REVIEW_JOB")
    steps=selected[0].get("steps")
    j.require(type(steps) is list and len(steps)<=100,"NATIVE_REVIEW_STEP")
    chosen=[x for x in steps if x.get("name")==spec["step_name"]]
    j.require(len(chosen)==1 and chosen[0].get("status")=="completed"
              and chosen[0].get("conclusion")=="success"
              and type(chosen[0].get("number")) is int and chosen[0]["number"]>0,
              "NATIVE_REVIEW_STEP")
    return dict(run_id=spec["run_id"],job_id=spec["job_id"],
                step_number=chosen[0]["number"],conclusion="success",
                actor=login,run_attempt=1)


def path_for(root,slot):
    return root/"review-v1"/f"{slot:04d}.json"


def read_review(root,job,previous,receipt,slot):
    path=path_for(root,slot)
    if not cp._exists(path):
        return None
    row=nd._read(path)
    spec=row["spec"]
    validate_spec(spec,job["identity"]["repository"],previous["publication"])
    from codexia_manual_agent.standalone_host import native_feedback as nf
    j.require(row==u.seal(dict(schema=SCHEMA,job_sha256=job["sha256"],slot=slot,
                receipt_sha256=receipt["sha256"],observation=nf._snapshot(previous),
                spec=spec,verification=row["verification"],decision="READY FOR REVIEW"))
              and row["verification"]==dict(run_id=spec["run_id"],job_id=spec["job_id"],
                 step_number=row["verification"]["step_number"],conclusion="success",
                 actor=nd._read(root/"plan.json")["execution"]["actor"],run_attempt=1)
              and type(row["verification"]["step_number"]) is int
              and row["verification"]["step_number"]>0
              and previous["state"]=="draft_ci_passed","NATIVE_REVIEW_CHANGED")
    return row


def record_review(registry,wid,spec,*,approve,read=None,verifier_read=None,progress=lambda _:None):
    from codexia_manual_agent.standalone_host import native_work as nw, native_feedback as nf
    view=r.status(registry,wid)
    j.require(view["kind"]==nw.KIND,"NATIVE_REVIEW_KIND")
    validate_input(spec,view["repository"],view["publication"])
    requested=spec
    provided_read=verifier_read
    registry,_=r.base(registry)
    root=r.safe_path(view["activity"])
    job=nd._read(root/"job.json")
    project=r.safe_path(pc.location(job))
    with rt.owner(project):
        source=nw._source(registry,root)
        j.require(source["acceptance"] is None,"NATIVE_ACCEPTANCE_FROZEN")
        j.require(source["current"] and not source["pending"] and not source["unfinished"],
                  "NATIVE_REVIEW_PENDING")
        previous=source["previous"]
        receipt=source["receipt"]
        slot=source["completed_rounds"]
        validate_input(requested,view["repository"],previous["publication"])
        plan=nd._read(root/"plan.json")
        read=nd.GhRead(plan["repository"],plan["branch"]) if read is None else read
        fresh=nf._current(plan,read,previous)
        j.require(fresh["state"]=="draft_ci_passed" and nf._snapshot(fresh)==nf._snapshot(previous),
                  "NATIVE_REVIEW_TARGET_CI")
        spec=resolve(requested,plan["execution"]["actor"],provided_read)
        validate_spec(spec,view["repository"],previous["publication"])
        verifier_read=VerifierRead(spec) if provided_read is None else provided_read
        verification=verify(spec,plan["execution"]["actor"],verifier_read)
        body=dict(schema=SCHEMA,job_sha256=job["sha256"],slot=slot,
                  receipt_sha256=receipt["sha256"],observation=nf._snapshot(previous),
                  spec=spec,verification=verification,decision="READY FOR REVIEW")
        path=path_for(root,slot)
        if cp._exists(path):
            j.require(nd._read(path)==u.seal(body),"NATIVE_REVIEW_CHANGED")
        else:
            progress(j.canonical(body))
            progress("Owner selects the exact verifier and review pause. CI metadata does not prove semantic completion. No model dispatch or GitHub write.")
            approve()
            j.require(nf._snapshot(nf._current(plan,read,previous))==body["observation"],
                      "NATIVE_REVIEW_TARGET_CI")
            j.require(resolve(requested,plan["execution"]["actor"],provided_read)==spec,
                      "NATIVE_REVIEW_VERIFIER_CHANGED")
            j.require(verify(spec,plan["execution"]["actor"],verifier_read)==verification,
                      "NATIVE_REVIEW_VERIFIER_CHANGED")
            cp._folder(path.parent)
            nd._save(path,body)
    linked=nw.link_project(registry,view["repository"],expected_activity=view["activity"])
    j.require(linked.get("work_id")==wid,"NATIVE_REVIEW_WORK_CHANGED")
    return dict(linked,state="ready_for_human_review",review=verification,
                outer_feedback_requests=0,github_writes=0)

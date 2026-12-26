"""Optional independent read-only CI evidence, tied to a controller turn."""
import re
import subprocess
from . import chat_provisioning as cp, cwa_transport as u, program_authority as j
from . import local_storage as rt, tasks as t


# Conservatively treat an owner/name reference in the current human goal as
# a new scope. Only a sealed human goal may supply inherited CI scope; the
# previous result and model reports are never considered.
REPOSITORY_REFERENCE = re.compile(
    r"(?<![\w./-])[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?![\w./-])"
    r"|https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+"
)


def scope_goal(job):
    goal=job["goal"]
    if REPOSITORY_REFERENCE.search(goal):
        return goal
    return job.get("ci_scope_goal") or (job.get("context") or {}).get("goal") or goal


def request(body, goal):
    try:
        spec = j.strict(body, limit=4096)
    except Exception:
        return None
    if not isinstance(spec, dict) or set(spec) != {
        "repository", "branch", "head", "run_id", "job", "step", "marker"
    }:
        return None
    repo, branch, head = (spec[k] for k in ("repository","branch","head"))
    if not isinstance(repo, str) or not re.fullmatch(r"kymuco/[A-Za-z0-9_.-]{1,100}", repo):
        return None
    exact=re.escape(repo)
    if not (re.search(r"(?<![\w./-])"+exact+r"(?![\w./-])",goal)
            or re.search(r"(?<![\w./-])https://github\.com/"+exact+r"(?![\w.-])",goal)):
        return None
    if not isinstance(branch, str) or not re.fullmatch(r"[a-zA-Z0-9_./-]{1,200}",branch):
        return None
    if not isinstance(head, str) or not re.fullmatch(r"[0-9a-f]{40}",head):
        return None
    if type(spec["run_id"]) is not int or not 0 < spec["run_id"] < 10**16:
        return None
    for key in ("job","step","marker"):
        value = spec[key]
        if not isinstance(value,str) or len(value)>200 or t.display(value)!=value or "\n" in value or "\t" in value:
            return None
        if key != "marker" and not value.strip():
            return None
    if spec["marker"] and spec["marker"].strip() != spec["marker"]:
        return None
    return spec


def log_text(endpoint):
    result = subprocess.run(["gh","api","--hostname","github.com","--method","GET",endpoint],
                            capture_output=True,timeout=45)
    j.require(result.returncode==0 and len(result.stdout)<=8_000_000, "CI_LOG_UNAVAILABLE")
    return result.stdout.decode("utf-8")


def observe(spec):
    """No raw logs returned to LLM. Metadata is evidence of CI, not behavior."""
    repo, run_id = spec["repository"], spec["run_id"]
    path = "repos/"+repo+"/actions"
    if t.api("user").get("login")!="kymuco":
        return {"status":"unavailable","reason":"GITHUB_LOGIN_MISMATCH"}
    run = t.api(path+"/runs/"+str(run_id))
    if (run.get("head_sha")!=spec["head"] or run.get("head_branch")!=spec["branch"]
            or run.get("id")!=run_id or run.get("repository",{}).get("full_name")!=repo
            or (run.get("head_repository") or {}).get("full_name")!=repo):
        return {"status":"unavailable","reason":"CI_RUN_IDENTITY_MISMATCH"}
    attempt = run.get("run_attempt")
    if type(attempt) is not int or attempt<1:
        return {"status":"unavailable","reason":"CI_ATTEMPT_UNKNOWN"}
    snapshot = {"status":"observed","head":spec["head"],"branch":spec["branch"],
                "repository":repo,"run_id":run_id,"attempt":attempt,
                "run_status":run.get("status"),"run_conclusion":run.get("conclusion"),
                "job_found":False,"step_found":False,"marker_observed":None}
    if run.get("status")!="completed":
        return snapshot
    listing=t.api(path+"/runs/"+str(run_id)+"/attempts/"+str(attempt)+"/jobs?per_page=100")
    rows=listing.get("jobs")
    if not isinstance(rows,list) or listing.get("total_count")!=len(rows):
        return {"status":"unavailable","reason":"CI_JOBS_INCOMPLETE"}
    matches=[x for x in rows if x.get("name")==spec["job"]]
    if len(matches)!=1:
        return snapshot
    job=matches[0]
    jid=job.get("id")
    if type(jid) is not int or jid<=0 or job.get("head_sha")!=spec["head"] or job.get("run_id")!=run_id:
        return {"status":"unavailable","reason":"CI_JOB_IDENTITY_MISMATCH"}
    snapshot.update(job_found=True,job_id=jid,job=spec["job"],job_conclusion=job.get("conclusion"))
    steps=[x for x in job.get("steps",[]) if x.get("name")==spec["step"]]
    if len(steps)==1:
        snapshot.update(step_found=True,step=spec["step"],step_conclusion=steps[0].get("conclusion"))
    if spec["marker"] and snapshot["step_found"]:
        try:
            logs=log_text(path+"/jobs/"+str(jid)+"/logs")
            # Actions prefixes output lines with an ISO timestamp. Do not match
            # mentions inside shell commands. Raw logs never leave this process.
            lines=(re.sub(r"^\d{4}-\d\d-\d\dT\S+\s","",line).strip() for line in logs.splitlines())
            snapshot["marker_observed"]=any(line==spec["marker"] for line in lines)
            snapshot["marker_scope"]="job_log_only"
        except (OSError,ValueError,UnicodeError,subprocess.SubprocessError,j.Blocked):
            snapshot["marker_unavailable"]=True
    # Recheck attempt after reading jobs/logs, in case a rerun started.
    current=t.api(path+"/runs/"+str(run_id))
    if any(current.get(k)!=run.get(k) for k in ("head_sha","run_attempt","status","conclusion")):
        return {"status":"unavailable","reason":"CI_RUN_CHANGED"}
    return snapshot


def saved_observation(path,job,receipt,body):
    target=path/"ci-observation.json"
    basis={"task":job["sha256"],"receipt":receipt["sha256"],"request":j.sha(body)}
    if cp._exists(target):
        record=u.read_sealed(target)
        j.require(all(record[k]==v for k,v in basis.items()),"TASK_CI_OBSERVATION_CHANGED")
        return record["result"]
    spec=request(body,scope_goal(job))
    if spec is None:
        result={"status":"unavailable","reason":"CI_REQUEST_INVALID_OR_OUTSIDE_GOAL"}
    else:
        try:
            result=observe(spec)
        except Exception as exc:
            # Missing permissions, unavailable gh, malformed results etc. are
            # observations for Controller; never print exception bodies.
            result={"status":"unavailable","reason":type(exc).__name__}
    rt.write_new(target,u.seal(dict(basis,result=result)))
    return result

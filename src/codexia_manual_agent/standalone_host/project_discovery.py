"""P1b bounded GET-only discovery; no model judgment or execution authority.

A named target and observed CI shape are inputs to the existing admission,
not permission to run code. Discovery evidence is not a test-quality claim.
"""
from pathlib import Path, PurePosixPath
import re
import subprocess

from codexia_manual_agent.standalone_host import (
    product_admission as a, product_registry as r, program_authority as j,
    git_preparation as p, chat_provisioning as cp, cwa_transport as u,
    local_storage as rt, effortless_delegation as ed,
)

SCHEMA="codexia.project-discovery.v1"
DEFAULT_ROUTE="autonomous-v1"
WORKFLOW=r"\.github/workflows/[A-Za-z0-9_-][A-Za-z0-9_.-]*\.ya?ml"
REPOSITORY=r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+"
TEST_WORD=r"(?i)(?:^|[^a-z0-9])(?:tests?|pytest|unittest)(?:$|[^a-z0-9])"


def _repo(name):
    j.require(type(name) is str and re.fullmatch(REPOSITORY,name)
              and ".." not in name,"DISCOVERY_REPOSITORY")
    return name


class GhDiscovery:
    """Only fixed, repository-bound GET operations, never arbitrary URLs."""
    def __init__(self,repository,*,run=subprocess.run):
        self.prefix="repos/"+_repo(repository)
        self.run=run

    def __call__(self,endpoint):
        suffix=endpoint[len(self.prefix):] if endpoint.startswith(self.prefix+"/") or endpoint==self.prefix else None
        allowed=endpoint=="user" or suffix is not None and (
            suffix in ("","/git/matching-refs/heads/main","/actions/workflows?per_page=100")
            or re.fullmatch(r"/git/(commits|blobs)/[0-9a-f]{40}",suffix)
            or re.fullmatch(r"/git/trees/[0-9a-f]{40}\?recursive=1",suffix)
            or re.fullmatch(r"/actions/workflows/[0-9]+(?:/runs\?event=pull_request&status=success&per_page=10)?",suffix)
            or re.fullmatch(r"/actions/runs/[0-9]+/jobs\?per_page=100",suffix))
        j.require(allowed,"DISCOVERY_GET_SCOPE")
        try:
            result=self.run(["gh","api",endpoint,"--hostname","github.com","--method","GET"],
                            capture_output=True,encoding="utf-8",timeout=60,check=False)
        except (OSError,UnicodeError,subprocess.TimeoutExpired):
            raise j.Blocked("DISCOVERY_READ_FAILED") from None
        j.require(result.returncode==0,"DISCOVERY_READ_FAILED")
        # Use the same strict JSON parser for both object and array responses.
        return j.strict('{"value":'+result.stdout+'}',limit=4_000_000)["value"]


def _tree(get,head):
    j.require(p.hex40(head),"DISCOVERY_HEAD")
    c=get("/git/commits/"+head)
    tree=c["tree"]["sha"]
    j.require(c["sha"]==head and p.hex40(tree),"DISCOVERY_COMMIT")
    t=get("/git/trees/"+tree+"?recursive=1")
    j.require(t["sha"]==tree and t["truncated"] is False
              and type(t["tree"]) is list and len(t["tree"])<=10000,"DISCOVERY_TREE")
    rows={}
    for row in t["tree"]:
        path=row.get("path")
        j.require(type(path) is str and path not in rows and p.hex40(row.get("sha")),
                  "DISCOVERY_TREE_ROW")
        rows[path]=row
    return rows


def _regular(row):
    return row.get("mode")=="100644" and row.get("type")=="blob"


def _safe_python(path,row):
    if not _regular(row) or not path.endswith(".py"):return False
    try:return p.repo.allowed_path(path)==path
    except j.Blocked:return False


def _test(path):
    f=PurePosixPath(path)
    return (any(s.lower() in ("test","tests") for s in f.parts[:-1])
            or f.name.startswith("test_") or f.name.endswith("_test.py")
            or f.name in ("test.py","tests.py","conftest.py"))


def _source(path):
    f=PurePosixPath(path)
    return not _test(path) and f.name not in ("setup.py","__init__.py","__main__.py")


def _mentions(goal,name):
    return re.search(r"(?<![A-Za-z0-9_./-])"+re.escape(name)+r"(?![A-Za-z0-9_./-])",goal) is not None


def _select(rows,goal):
    sources=sorted(k for k,v in rows.items() if _safe_python(k,v) and _source(k))
    exact=[k for k in sources if _mentions(goal,k)]
    candidates=exact or [k for k in sources if _mentions(goal,PurePosixPath(k).name)
                         or _mentions(goal,PurePosixPath(k).stem)]
    j.require(len(candidates)==1,"DISCOVERY_TARGET_UNCLEAR")
    target=candidates[0];stem=PurePosixPath(target).stem
    tests=sorted(k for k,v in rows.items() if _safe_python(k,v) and _test(k)
                 and PurePosixPath(k).name in ("test_"+stem+".py",stem+"_test.py"))
    j.require(1<=len(tests)<=11,"DISCOVERY_TEST_CONTEXT_MISSING")
    return target,tests


def _positive(value):
    return type(value) is int and value>0


def _observed_jobs(get,run):
    data=get("/actions/runs/"+str(run["id"])+"/jobs?per_page=100")
    jobs=data["jobs"]
    if type(jobs) is not list or not 1<=len(jobs)<=5 or data["total_count"]!=len(jobs):
        return None
    required=[];repairs=[]
    for job in jobs:
        if (job.get("run_id")!=run["id"] or job.get("head_sha")!=run["head_sha"]
                or job.get("status")!="completed" or job.get("conclusion")!="success"):
            return None
        name=job.get("name");steps=job.get("steps")
        if type(name) is not str or type(steps) is not list or len(steps)>100:return None
        # Preserve all observed successful steps except runner lifecycle hooks.
        # Never treat skipped tests as successful verification.
        names=[]
        for step in steps:
            s=step.get("name")
            if type(s) is not str:return None
            if s in ("Set up job","Complete job") or s.startswith("Post "):continue
            if step.get("status")!="completed" or step.get("conclusion")!="success":return None
            names.append(s)
            if re.search(TEST_WORD,s):repairs.append([name,s])
        if not 1<=len(names)<=20 or len(names)!=len(set(names)):return None
        required.append([name,names])
    if not 1<=len(repairs)<=10 or len({x[0] for x in required})!=len(required):return None
    return required,repairs


def _ci(get,repo_id,rows):
    listing=get("/actions/workflows?per_page=100")
    workflows=listing["workflows"]
    j.require(type(workflows) is list and listing["total_count"]==len(workflows)<=100,
              "DISCOVERY_WORKFLOWS")
    eligible=[]
    for wf in workflows:
        path=wf.get("path");wid=wf.get("id")
        if not (_positive(wid) and wf.get("state")=="active" and type(path) is str
                and re.fullmatch(WORKFLOW,path) and _regular(rows.get(path,{}))):continue
        eligible.append((wid,path))
    # No unbounded scan through historical workflow runs.
    j.require(1<=len(eligible)<=8,"DISCOVERY_CI_UNPROVEN")
    choices=[];trees={}
    for wid,path in eligible:
        data=get("/actions/workflows/"+str(wid)+"/runs?event=pull_request&status=success&per_page=10")
        runs=data["workflow_runs"]
        j.require(type(runs) is list and len(runs)<=10,"DISCOVERY_CI_RUNS")
        for run in runs:
            head=run.get("head_sha")
            if not (_positive(run.get("id")) and p.hex40(head)
                    and run.get("event")=="pull_request" and run.get("workflow_id")==wid
                    and type(run.get("path")) is str and run["path"].split("@")[0]==path
                    and run.get("repository",{}).get("id")==repo_id
                    and run.get("head_repository",{}).get("id")==repo_id
                    and run.get("run_attempt")==1 and run.get("status")=="completed"
                    and run.get("conclusion")=="success"):continue
            if head not in trees:trees[head]=_tree(get,head)
            old=trees[head].get(path,{})
            if not _regular(old) or old.get("sha")!=rows[path]["sha"]:continue
            observed=_observed_jobs(get,run)
            if observed is None:continue
            jobs,repairs=observed
            choices.append(dict(workflow_id=wid,workflow_path=path,
                                workflow_blob=rows[path]["sha"],run_id=run["id"],
                                run_head=head,jobs=jobs,repair_steps=repairs))
            break
    j.require(len(choices)==1,"DISCOVERY_CI_UNPROVEN")
    return choices[0]


def repository_basis(repository,read):
    repository=_repo(repository)
    prefix="repos/"+repository
    def get(suffix):return read(prefix+suffix)
    repo=get("")
    j.require(repo.get("full_name")==repository and _positive(repo.get("id"))
              and repo.get("private") is False and repo.get("archived") is False
              and repo.get("default_branch")=="main","DISCOVERY_PUBLIC_MAIN_REQUIRED")
    refs=get("/git/matching-refs/heads/main")
    main=[x for x in refs if x.get("ref")=="refs/heads/main"]
    j.require(len(main)==1 and main[0]["object"]["type"]=="commit","DISCOVERY_MAIN")
    head=main[0]["object"]["sha"]
    rows=_tree(get,head)
    return repo,head,rows


def discover(repository,goal,auth_file,*,read):
    repository=_repo(repository);p.text(goal,1600)
    auth=u.settings(auth_file);u.check_settings(auth)
    repo,head,rows=repository_basis(repository,read)
    target,tests=_select(rows,goal)
    ci=_ci(lambda suffix:read("repos/"+repository+suffix),repo["id"],rows)
    return profile_result(repository,goal,auth,repo,head,target,tests,ci,read)


def profile_result(repository,goal,auth,repo,head,target,tests,ci,read,*,criteria=None,context_paths=(),additional_edits=()):
    actor=read("user")["login"]
    profile=dict(schema=a.REQUEST,pack="adaptive-development",repository=repository,
                 paths=[target,*tests,*context_paths],edit_paths=[target,*additional_edits],max_rounds=2,quality_revision=True,
                 repair_steps=ci["repair_steps"],transport=dict(auth_file=auth["auth_file"]),
                 execution=dict(workflow_id=ci["workflow_id"],actor=actor,
                                jobs=ci["jobs"],base_ref="main",polls=40,
                                criteria=criteria or ["Satisfy the delegated goal.",
                                          "Preserve independent tests and CI.",
                                          "Preserve existing behavior outside the requested change."]))
    request=cp.request_for_admission(dict(profile,purpose=goal))
    pinned,workflow=a.pin(request,lambda method,endpoint,body:
                          read(endpoint) if method=="GET" and body is None
                          else j.require(False,"DISCOVERY_GET_ONLY"))
    g=pinned.manifest["basis"]["profile"]
    j.require(g["commit"]==head and g["repository_id"]==repo["id"]
              and g["workflow_blob"]==ci["workflow_blob"]
              and g["workflow_path"]==ci["workflow_path"],"DISCOVERY_BASIS_CHANGED")
    return dict(profile={k:v for k,v in request.items() if k not in ("purpose","chats")},
                basis_sha256=j.digest(dict(profile=pinned.manifest,workflow=workflow)),
                evidence=dict(base_commit=head,repository_id=repo["id"],**ci))


def _legacy_job(registry,repository,goal,auth_file,attempt):
    identity=dict(schema=SCHEMA,registry=str(registry),repository=repository,goal=goal,
                  auth_file=auth_file,attempt=attempt)
    folder=registry.parent/("discoveries-"+j.sha(str(registry)))
    return identity,folder/j.digest(identity)


def delegate_repository(registry,repository,goal,auth_file,*,service,approve,
                        progress=lambda _:None,attempt="default"):
    repository=_repo(repository);p.text(goal,1600)
    j.require(type(attempt) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,64}",attempt),
              "DELEGATE_ATTEMPT")
    auth=u.settings(auth_file)
    registry,pilots=r.base(registry)
    identity,job=_legacy_job(registry,repository,goal,auth["auth_file"],attempt)
    folder=job.parent
    j.require(not folder.is_relative_to(pilots),"DELEGATE_STORAGE_SCOPE")
    # Do not create a competing legacy activity over an existing no-runner workspace.
    # Existing legacy journals retain their historical route and validation.
    if not cp._exists(job):
        from codexia_manual_agent.standalone_host import semantic_discovery as sd, autonomous_workspace as aw
        semantic=sd._location(registry,{k:v for k,v in identity.items() if k!="schema"})
        if cp._exists(semantic/"job.json"):
            from codexia_manual_agent.standalone_host import project_cognition as pc
            j.require(u.read_sealed(r.safe_path(semantic/"job.json"))["schema"]!=pc.NATIVE_SCHEMA,"NATIVE_ROUTE_CHANGED")
            j.require(sd._job(semantic)["schema"]!=aw.SCHEMA,"WORKSPACE_ROUTE_CHANGED")
    cp._folder(folder);cp._folder(job)
    path=job/"discovery.json"
    with rt.owner(job):
        if not cp._exists(path):
            progress("Inspecting repository and previous CI evidence...")
            reader=GhDiscovery(repository)
            route=job/"semantic-route.json"
            legacy=u.seal(dict(identity=identity,route="semantic-v1"))
            autonomous=u.seal(dict(identity=identity,route="autonomous-v1"))
            if cp._exists(route):
                route_value=u.read_sealed(r.safe_path(route))
                j.require(route_value in (legacy,autonomous),"DISCOVERY_ROUTE_CHANGED")
            elif DEFAULT_ROUTE=="autonomous-v1":
                route_value=autonomous
                rt.write_new(route,route_value)
            else:
                j.require(DEFAULT_ROUTE=="legacy-v1","DISCOVERY_ROUTE_CHANGED")
                try:
                    result=discover(repository,goal,auth["auth_file"],read=reader)
                except j.Blocked as exc:
                    if str(exc)!="DISCOVERY_TARGET_UNCLEAR":raise
                    route_value=legacy
                    rt.write_new(route,route_value)
            if cp._exists(route):
                from codexia_manual_agent.standalone_host import semantic_discovery as semantic
                progress("Selected public repository excerpts will be sent to the configured model provider for discovery.")
                result=semantic.discover(registry,repository,goal,auth["auth_file"],attempt=attempt,
                                         read=reader,launch=service.launch,progress=progress,
                                         autonomous=route_value==autonomous)
            rt.write_new(path,u.seal(dict(identity=identity,result=result)))
        saved=u.read_sealed(r.safe_path(path))
        j.require(set(saved)=={"identity","result","sha256"} and saved["identity"]==identity,
                  "DISCOVERY_RECORD_CHANGED")
        result=saved["result"];profile=result["profile"];evidence=result["evidence"]
        j.require(j.hex64(result["basis_sha256"]) and profile["repository"]==repository
                  and profile["transport"]==dict(auth_file=auth["auth_file"])
                  and profile["execution"]["workflow_id"]==evidence["workflow_id"]
                  and profile["execution"]["jobs"]==evidence["jobs"]
                  and profile["repair_steps"]==evidence["repair_steps"],
                  "DISCOVERY_RECORD_CHANGED")
        progress("Selected source: "+j.canonical(profile["edit_paths"]))
        progress("Observed historical successful CI run: "+str(evidence["run_id"]))
        purpose=result.get("purpose",goal)
        if "purpose" in result:
            j.require(result.get("goal")==goal and type(evidence.get("semantic")) is dict,
                      "DISCOVERY_RECORD_CHANGED")
            progress("Original direction: "+j.canonical(goal))
            progress("Proposed first improvement: "+j.canonical(purpose))
            progress("Why: "+j.canonical(evidence["semantic"]["reason"]))
        outcome=ed.delegate(registry,profile,purpose,service=service,approve=approve,
                            progress=progress,attempt=attempt,expected_basis=result["basis_sha256"],
                            discovery_identity=j.digest(identity) if "purpose" in result else None)
        if "purpose" in result:
            outcome=dict(outcome,delegated_goal=goal,selected_task=purpose,scope="first_increment")
        return outcome

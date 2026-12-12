"""Publish exact workspace bytes as an isolated draft, never regenerate them.

Reuse the existing development Port readback/CI contract. This opt-in route
is a candidate publication activity, not a Gen2 Work completion. Local
records assume a trusted operator/filesystem. No model receives write tools.
"""
import base64
from types import SimpleNamespace
from uuid import UUID
import time

from codexia_manual_agent.standalone_host import (
    autonomous_workspace as aw, autonomous_execution as ae, autonomous_cognition as ac,
    development_ports as dp, project_discovery as d, semantic_discovery as sd,
    git_preparation as p, program_authority as j, cwa_transport as u,
    chat_provisioning as cp, product_registry as r, local_storage as rt,
)

SCHEMA="codexia.workspace-publication.v1"


def _read(path):
    return u.read_sealed(r.safe_path(path))


def _save(path,body):
    value=u.seal(body)
    if cp._exists(path):j.require(_read(path)==value,"WORKSPACE_PUBLICATION_RECORD_CHANGED")
    else:rt.write_new(path,value)
    return value


def _candidate(result,repository):
    c=result["candidate"]
    j.require(result["state"]=="candidate_prepared" and result["repository"]==repository
              and result["publication_authorized"] is False and result["github_writes"]==0
              and set(c)=={"schema","repository","repository_id","base_commit","files","tests_executed",
                           "publication_authorized","candidate_sha256"}
              and c["schema"]=="codexia.workspace-candidate.v1" and c["repository"]==repository
              and type(c["repository_id"]) is int and c["repository_id"]>0
              and p.hex40(c["base_commit"]) and c["tests_executed"] is False
              and c["publication_authorized"] is False
              and c["candidate_sha256"]==j.digest({k:v for k,v in c.items() if k!="candidate_sha256"})
              and 0<len(j.canonical(c).encode())<=aw.MAX_CANDIDATE_BYTES
              and type(c["files"]) is list and bool(c["files"]),"WORKSPACE_PUBLICATION_CANDIDATE")
    paths=[]
    for f in c["files"]:
        j.require(type(f) is dict and set(f)=={"path","before_blob","before_sha256","after_blob","after_sha256","text"}
                  and type(f["path"]) is str and aw._editable(f["path"])
                  and aw._safe_text(f["text"]),"WORKSPACE_PUBLICATION_PATH")
        raw=f["text"].encode()
        j.require(f["after_blob"]==p.oid(raw) and f["after_sha256"]==p.sha(raw)
                  and ((f["before_blob"] is None and f["before_sha256"] is None)
                       or (p.hex40(f["before_blob"]) and j.hex64(f["before_sha256"])
                           and f["before_blob"]!=f["after_blob"])),"WORKSPACE_PUBLICATION_BYTES")
        paths.append(f["path"])
    j.require(paths==sorted(paths) and len({x.casefold() for x in paths})==len(paths),
              "WORKSPACE_PUBLICATION_PATH")
    return c


def _entries(candidate):
    return [dict(path=f["path"],sha=f["after_blob"],mode="100644",type="blob") for f in candidate["files"]]


class GhApi(dp.GhApi):
    """Only broaden byte/tree validation to the already approved exact candidate."""
    def __init__(self,plan,candidate):
        super().__init__(candidate["repository"])
        self.blobs={base64.b64encode(f["text"].encode()).decode("ascii") for f in candidate["files"]}
        self.tree=dict(base_tree=plan["base_tree"],tree=_entries(candidate))

    def validate_post(self,suffix,body):
        if suffix=="/git/blobs":
            j.require(set(body)=={"content","encoding"} and body["encoding"]=="base64"
                      and body["content"] in self.blobs,"WORKSPACE_PUBLICATION_POST")
        elif suffix=="/git/trees":
            j.require(body==self.tree,"WORKSPACE_PUBLICATION_POST")
        else:super().validate_post(suffix,body)


class Port(dp.Port):
    """Shared readback/CI methods, without the legacy single-snapshot GitProfile."""
    def __init__(self,plan,api,*,sleep):
        self.git=SimpleNamespace(repository=plan["repository"],repository_id=plan["repository_id"],
                                 commit=plan["base_commit"],tree=plan["base_tree"],
                                 workflow_path=plan["workflow_path"],workflow_blob=plan["workflow_blob"])
        self.execution=dp.Profile.restore(plan["execution"])
        self.api=api;self.sleep=sleep;self.prefix="repos/"+self.git.repository


def _expected(candidate,rows,get):
    """Revalidate candidate against exact immutable base, including new paths."""
    view=aw.Workspace(rows,get,head=candidate["base_commit"],
                      repository=candidate["repository"],repository_id=candidate["repository_id"])
    expected={k:dict(sha=v["sha"],mode=v["mode"],type=v["type"])
              for k,v in rows.items() if v["type"]!="tree"}
    for f in candidate["files"]:
        path=f["path"]
        if f["before_blob"] is None:
            j.require(view._can_create(path),"WORKSPACE_PUBLICATION_COLLISION")
        else:
            row=rows.get(path,{})
            j.require(row.get("mode")=="100644" and row.get("type")=="blob"
                      and row.get("sha")==f["before_blob"] and not view._case_alias(path),
                      "WORKSPACE_PUBLICATION_BASE_FILE")
            observed=ac.RepositoryView.observe(view,dict(decision="read",path=path,offset=0,count=1))
            j.require(observed.get("status")=="ok" and observed["sha256"]==f["before_sha256"],
                      "WORKSPACE_PUBLICATION_BASE_FILE")
        view.overlay[path]=f["text"]
        expected[path]=dict(sha=f["after_blob"],mode="100644",type="blob")
    j.require(len(expected)<=1000 and len(j.canonical(expected).encode())<=200000,
              "LEAF_PROOF_LIMIT")
    return expected


def _basis(candidate,read):
    repository=candidate["repository"]
    repo,head,rows=d.repository_basis(repository,read)
    j.require(repo["id"]==candidate["repository_id"] and head==candidate["base_commit"],
              "WORKSPACE_PUBLICATION_BASE_MOVED")
    def get(suffix):return read("repos/"+repository+suffix)
    commit=get("/git/commits/"+head)
    j.require(commit["sha"]==head and p.hex40(commit["tree"]["sha"]),"WORKSPACE_PUBLICATION_BASE_TREE")
    expected=_expected(candidate,rows,get)
    return rows,get,commit["tree"]["sha"],expected


def _plan(saved,candidate,read):
    rows,get,tree,expected=_basis(candidate,read)
    ci=d._ci(get,candidate["repository_id"],rows)
    actor=read("user")["login"]
    execution=dp.Profile(ci["workflow_id"],actor,tuple((n,tuple(s)) for n,s in ci["jobs"]),
                         ("Preserve existing CI; review actual behavior separately.",))
    wid=str(UUID(hex=j.digest(dict(result=saved["sha256"],schema=SCHEMA))[:32]))
    return dict(schema=SCHEMA,result_sha256=saved["sha256"],candidate_sha256=candidate["candidate_sha256"],
                repository=candidate["repository"],repository_id=candidate["repository_id"],
                base_commit=candidate["base_commit"],base_tree=tree,expected_tree_sha256=j.digest(expected),
                workflow_path=ci["workflow_path"],workflow_blob=ci["workflow_blob"],
                execution=execution.manifest,slot=wid,branch=dp.branch_for(wid),writes=len(candidate["files"])+4)


def _guard(plan,read):
    j.require(read("user").get("login")==plan["execution"]["actor"],"WORKSPACE_PUBLICATION_ACTOR_CHANGED")


def _publish(folder,plan,candidate,port,read):
    guard=lambda:_guard(plan,read)
    port.check_base(guard)
    j.require(port.head(plan["branch"],guard) is None,"BRANCH_EXISTS")
    rows,get,tree,expected=_basis(candidate,read)
    j.require(tree==plan["base_tree"] and j.digest(expected)==plan["expected_tree_sha256"]
              and rows[plan["workflow_path"]]["sha"]==plan["workflow_blob"],"WORKSPACE_PUBLICATION_BASIS_CHANGED")
    base_commit,base=port.tree(plan["base_commit"],guard)
    j.require(base_commit["tree"]["sha"]==tree and base=={
        k:dict(sha=v["sha"],mode=v["mode"],type=v["type"]) for k,v in rows.items() if v["type"]!="tree"},
        "WORKSPACE_PUBLICATION_BASIS_CHANGED")
    _save(folder/"started.json",dict(plan_sha256=plan["sha256"]))
    count=0;head_ref=None
    def write(suffix,body):
        nonlocal count
        port.check_base(guard)
        j.require(port.head(plan["branch"],guard)==head_ref,"BRANCH_MOVED")
        count+=1;j.require(count<=plan["writes"],"WORKSPACE_PUBLICATION_BUDGET")
        endpoint=port.prefix+suffix
        intent=_save(folder/f"write-{count:06d}-intent.json",dict(plan_sha256=plan["sha256"],
                    method="POST",endpoint=endpoint,body=body))
        guard()
        raw=port.api("POST",endpoint,body)
        j.require(type(raw) is dict,"WRITE_RESPONSE")
        _save(folder/f"write-{count:06d}-receipt.json",dict(intent_sha256=intent["sha256"],response=raw))
        return raw
    for f in candidate["files"]:
        result=write("/git/blobs",dict(content=base64.b64encode(f["text"].encode()).decode("ascii"),encoding="base64"))
        j.require(result.get("sha")==f["after_blob"],"BLOB_WRITE")
    new_tree=write("/git/trees",dict(base_tree=tree,tree=_entries(candidate)))["sha"]
    j.require(p.hex40(new_tree),"TREE_WRITE")
    head=write("/git/commits",dict(message="Codexia bounded reviewed candidate "+plan["slot"],
                                   tree=new_tree,parents=[plan["base_commit"]]))["sha"]
    j.require(p.hex40(head),"COMMIT_WRITE")
    commit,actual=port.tree(head,guard)
    j.require(commit["tree"]["sha"]==new_tree and [x["sha"] for x in commit["parents"]]==[plan["base_commit"]]
              and actual==expected,"COMMIT_READBACK")
    proof=_save(folder/"tree-proof.json",dict(plan_sha256=plan["sha256"],head=head,tree=new_tree,
                                               before_sha256=j.digest(base),after_sha256=j.digest(actual)))
    ref=write("/git/refs",dict(ref="refs/heads/"+plan["branch"],sha=head))
    j.require(ref.get("ref")=="refs/heads/"+plan["branch"] and ref.get("object",{}).get("sha")==head
              and ref["object"].get("type")=="commit","REF_RECEIPT_CHANGED")
    head_ref=head
    j.require(port.head(plan["branch"],guard)==head,"REF_READBACK")
    number=write("/pulls",dict(title="Codexia bounded reviewed candidate",head=plan["branch"],base="main",
                              draft=True,body="Draft only. Human review required. No merge."))["number"]
    pr=port.pr(number,plan["branch"],head,guard)
    port.check_base(guard);j.require(port.head(plan["branch"],guard)==head,"REF_READBACK")
    j.require(count==plan["writes"],"WORKSPACE_PUBLICATION_BUDGET")
    return dict(candidate_sha256=candidate["candidate_sha256"],branch=plan["branch"],base=plan["base_commit"],
                head=head,tree=new_tree,pr=number,files={f["path"]:f["after_blob"] for f in candidate["files"]},
                draft=True,merged=False,writes=count,tree_proof_sha256=proof["sha256"],
                pr_proof=dp.pr_projection(pr))


def delegate(registry,repository,goal,auth_file,*,attempt,runner_image=None,launch,approve,progress,sleep=time.sleep):
    """Prepare exact candidate and observe CI; local execution is optional."""
    if runner_image is not None:ae.image_id(runner_image)
    else:
        registry,_=r.base(registry)
        _,legacy=d._legacy_job(registry,repository,goal,u.settings(auth_file)["auth_file"],attempt)
        j.require(not cp._exists(legacy),"WORKSPACE_LEGACY_ACTIVITY_EXISTS")
    read=d.GhDiscovery(repository)
    result=sd.discover(registry,repository,goal,auth_file,attempt=attempt,read=read,launch=launch,
                       workspace=True,runner_image=runner_image,progress=progress)
    registry,_=r.base(registry)
    identity=dict(registry=str(registry),repository=repository,goal=goal,auth_file=u.settings(auth_file)["auth_file"],
                  attempt=attempt)
    if runner_image is not None:identity["runner_image"]=runner_image
    root=r.safe_path(sd._location(registry,identity))
    file=root/"result.json";saved=_read(file)
    j.require(saved["result"]==result and sd._job(root)["sha256"]==saved["job"],"WORKSPACE_PUBLICATION_RESULT")
    candidate=_candidate(result,repository)
    folder=cp._folder(root/"publication-v1")
    with rt.owner(folder):
        if cp._exists(folder/"plan.json"):
            plan=_read(folder/"plan.json")
        else:
            plan=_save(folder/"plan.json",_plan(saved,candidate,read))
        j.require(plan["schema"]==SCHEMA and plan["result_sha256"]==saved["sha256"]
                  and plan["candidate_sha256"]==candidate["candidate_sha256"]
                  and plan["repository"]==repository and plan["repository_id"]==candidate["repository_id"]
                  and plan["base_commit"]==candidate["base_commit"]
                  and plan["writes"]==len(candidate["files"])+4
                  and plan["branch"]==dp.branch_for(plan["slot"]),"WORKSPACE_PUBLICATION_PLAN")
        approval=dict(plan_sha256=plan["sha256"],decision="START")
        if cp._exists(folder/"approval.json"):
            j.require(_read(folder/"approval.json")==u.seal(approval),"WORKSPACE_PUBLICATION_APPROVAL")
        else:
            _guard(plan,read)
            progress("Ready to publish exact candidate as a draft; this can execute code in the repository's CI.")
            if runner_image is None:
                progress("No local test execution is configured. Review the candidate before START; repository CI is not independent behavioral verification.")
            progress(j.canonical(dict(repository=repository,base_commit=plan["base_commit"],
                        candidate_sha256=candidate["candidate_sha256"],changed_paths=[f["path"] for f in candidate["files"]],
                        candidate_file=str(file),summary=result["summary"],remaining=result["remaining"],
                        verification=result.get("verification"),independent_review=False)))
            approve()
            _save(folder/"approval.json",approval)
        port=Port(plan,GhApi(plan,candidate),sleep=sleep)
        if cp._exists(folder/"publication.json"):
            row=_read(folder/"publication.json")
            j.require(row["plan_sha256"]==plan["sha256"],"WORKSPACE_PUBLICATION_RECEIPT")
            publication=row["publication"]
        else:
            j.require(not cp._exists(folder/"started.json"),"WORKSPACE_PUBLICATION_INTERRUPTED")
            publication=_publish(folder,plan,candidate,port,read)
            _save(folder/"publication.json",dict(plan_sha256=plan["sha256"],publication=publication))
        j.require(publication["candidate_sha256"]==candidate["candidate_sha256"]
                  and publication["branch"]==plan["branch"] and publication["base"]==plan["base_commit"]
                  and publication["files"]=={f["path"]:f["after_blob"] for f in candidate["files"]}
                  and publication["draft"] is True and publication["merged"] is False,"WORKSPACE_PUBLICATION_RECEIPT")
        if cp._exists(folder/"ci.json"):
            row=_read(folder/"ci.json");j.require(row["plan_sha256"]==plan["sha256"],"WORKSPACE_PUBLICATION_CI")
            ci=dp.verify_ci(port.execution,publication,row["ci"])
        else:
            progress("Observing pinned CI for the exact draft...")
            ci=port.observe(plan["slot"],publication,guard=lambda:_guard(plan,read))
            # Preserve a known pending run identity across invocations.
            if cp._exists(folder/"ci-run.json"):
                bound=_read(folder/"ci-run.json")
                j.require(bound==u.seal(dict(plan_sha256=plan["sha256"],run_id=ci["run_id"])),"CI_RUN_CHANGED")
            elif ci["run_id"] is not None:
                _save(folder/"ci-run.json",dict(plan_sha256=plan["sha256"],run_id=ci["run_id"]))
            if ci["status"]=="completed":_save(folder/"ci.json",dict(plan_sha256=plan["sha256"],ci=ci))
        status="draft_ci_pending" if ci["status"]=="pending" else "draft_ci_passed" if dp.passed(port.execution,publication,ci) else "draft_ci_failed"
        outcome=dict(state=status,goal=goal,repository=repository,candidate_sha256=candidate["candidate_sha256"],
                    candidate_file=str(file),publication=publication,ci=ci,verification=result.get("verification"),
                    summary=result["summary"],remaining=result["remaining"],goal_completed=False,independent_review=False)
        if runner_image is None:outcome["local_execution"]="not_configured"
        return outcome

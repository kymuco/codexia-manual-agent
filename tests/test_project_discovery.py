"""P1b: derive a bounded scope from real repository/CI metadata, not guesses."""
import copy
import json
from types import SimpleNamespace as NS

import pytest

from codexia_manual_agent.standalone_host import (
    product_admission as a, program_authority as j, cwa_transport as u,
)
from test_dw92c_admission import env, ReadApi


class DiscoveryRead:
    def __init__(self,api):
        self.api=api
        self.calls=[]
        self.mode="normal"

    def __call__(self,endpoint):
        self.calls.append(endpoint)
        repo="repos/example/project"
        git=self.api.git
        if endpoint=="user":
            return dict(login="owner")
        if endpoint==repo+"/actions/workflows?per_page=100":
            workflows=[dict(id=17,path=git.workflow_path,state="active")]
            return dict(total_count=len(workflows),workflows=workflows)
        if endpoint==repo+"/actions/workflows/17/runs?event=pull_request&status=success&per_page=10":
            run=dict(id=19,head_sha=git.commit,event="pull_request",workflow_id=17,
                     path=git.workflow_path,repository=dict(id=123),head_repository=dict(id=123),
                     run_attempt=1,status="completed",conclusion="success")
            if self.mode=="wrong-repo":run["head_repository"]["id"]=999
            return dict(total_count=1,workflow_runs=[run])
        if endpoint==repo+"/actions/runs/19/jobs?per_page=100":
            step=dict(name="Tests",status="completed",conclusion="success")
            if self.mode=="skipped-test":step["conclusion"]="skipped"
            return dict(total_count=1,jobs=[dict(run_id=19,head_sha=git.commit,
                        status="completed",name="test (3.11)",conclusion="success",steps=[step])])
        result=self.api("GET",endpoint,None)
        if self.mode=="ambiguous" and "/git/trees/" in endpoint:
            result=copy.deepcopy(result)
            result["tree"].append(dict(path="other/math.py",sha="1"*40,mode="100644",type="blob"))
        return result


def discover(env,monkeypatch,goal="Correct src/math.py square",mode="normal"):
    from codexia_manual_agent.standalone_host import project_discovery as d
    registry,pilots,request,api,_=env
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    read=DiscoveryRead(api)
    read.mode=mode
    result=d.discover(request["repository"],goal,request["transport"]["auth_file"],read=read)
    return result,read,api


def test_discover_pins_source_independent_test_and_observed_ci(env,monkeypatch):
    result,read,api=discover(env,monkeypatch)
    p=result["profile"]
    assert p["paths"]==["src/math.py","tests/test_math.py"]
    assert p["edit_paths"]==["src/math.py"]
    assert p["pack"]=="adaptive-development" and p["quality_revision"] is True
    assert p["execution"]["actor"]=="owner" and p["execution"]["workflow_id"]==17
    assert p["execution"]["jobs"]==[["test (3.11)",["Tests"]]]
    assert p["repair_steps"]==[["test (3.11)","Tests"]]
    assert result["evidence"]["run_id"]==19
    assert result["evidence"]["base_commit"]==api.git.commit
    assert j.hex64(result["basis_sha256"]) and not api.writes
    assert "purpose" not in p and "chats" not in p


@pytest.mark.parametrize("goal,mode,reason",[
    ("Improve everything","normal","DISCOVERY_TARGET_UNCLEAR"),
    ("Fix math","ambiguous","DISCOVERY_TARGET_UNCLEAR"),
    ("Rewrite tests/test_math.py","normal","DISCOVERY_TARGET_UNCLEAR"),
    ("Correct other.py","normal","DISCOVERY_TEST_CONTEXT_MISSING"),
    ("Correct src/math.py","wrong-repo","DISCOVERY_CI_UNPROVEN"),
    ("Correct src/math.py","skipped-test","DISCOVERY_CI_UNPROVEN"),
])
def test_discovery_refuses_to_invent_scope(env,monkeypatch,goal,mode,reason):
    with pytest.raises(j.Blocked,match=reason):
        discover(env,monkeypatch,goal,mode)
    assert not env[3].writes


def test_discovery_read_adapter_has_no_arbitrary_endpoint():
    from codexia_manual_agent.standalone_host import project_discovery as d
    calls=[]
    def run(args,**kw):
        calls.append((args,kw))
        return NS(returncode=0,stdout='{"login":"owner"}')
    read=d.GhDiscovery("example/project",run=run)
    assert read("user")=={"login":"owner"}
    for endpoint in ("repos/other/project","repos/example/project/pulls","repos/example/project/actions/secrets",
                     "https://evil.invalid/","repos/example/project/git/refs"):
        with pytest.raises(j.Blocked,match="DISCOVERY_GET_SCOPE"):
            read(endpoint)
    assert len(calls)==1 and calls[0][0][-2:]==["--method","GET"]

"""Free-order tool use over a pinned repository, not a predetermined file plan."""
import base64
import json
from pathlib import Path

import pytest

from codexia_manual_agent.standalone_host import (
    program_authority as j, cwa_transport as u, product_registry as r,
    project_discovery as d, git_preparation as p,
)
from test_chat_provisioning import ChatFixture
from test_project_discovery import DiscoveryRead
from test_semantic_discovery import add_dependency
from test_dw92c_admission import env


class AutonomousChat(ChatFixture):
    def __init__(self,actions=None):
        super().__init__()
        self.materials=[]
        self.actions=actions or [
            dict(decision="list",query="",cursor=0),
            dict(decision="read",path="tests/test_math.py",offset=0,count=4000),
            dict(decision="read",path="src/math.py",offset=0,count=4000),
            dict(decision="propose",task="Correct square to return x*x.",
                 reason="Observed square implementation returns x.",
                 criteria=["square returns x*x"],
                 edit_paths=["src/math.py"],context_paths=["tests/test_math.py"]),
        ]

    def response_text(self,prompt):
        if not self.media[-1]:return super().response_text(prompt)
        raw,name=self.media[-1][0]
        assert name=="project-context.json"
        m=json.loads(raw);self.materials.append(m)
        return j.canonical(dict(self.actions[len(self.materials)-1],binding=m["binding"]))

    def launch(self,args,timeout,*,capture=False):
        if args[0]=="semantic":
            from codexia_manual_agent.standalone_host.semantic_discovery import child
            assert not capture
            child(Path(args[2]),client_for=lambda *a,**k:self,canonical=self.canonical)
        else:super().launch(args,timeout,capture=capture)


def research(env,monkeypatch,chat):
    from codexia_manual_agent.standalone_host import semantic_discovery as sd
    registry,pilots,request,api,_=env
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    reader=DiscoveryRead(api)
    def run():
        return sd.discover(registry,request["repository"],"Improve reliability.",
                           request["transport"]["auth_file"],attempt="default",
                           read=reader,launch=chat.launch,autonomous=True)
    return run,reader


def test_repository_tool_pages_without_global_candidate_cutoff():
    from codexia_manual_agent.standalone_host import autonomous_cognition as ac
    rows={f"src/module{i:04}.py":dict(mode="100644",type="blob",sha="1"*40,size=10)
          for i in range(410)}
    view=ac.RepositoryView(rows,lambda _:pytest.fail("Listing must not fetch blobs"))
    cursor=0;seen=[]
    while cursor is not None:
        out=view.observe(dict(decision="list",query="",cursor=cursor))
        assert out["status"]=="ok"
        seen.extend(x["path"] for x in out["files"]);cursor=out["next_cursor"]
    assert seen==sorted(rows)


def test_read_large_source_by_range_and_deny_unbound_paths():
    from codexia_manual_agent.standalone_host import autonomous_cognition as ac
    raw=("value = 12\n"*3000).encode()
    oid=p.oid(raw);calls=[]
    def get(endpoint):
        calls.append(endpoint)
        return dict(sha=oid,size=len(raw),encoding="base64",content=base64.b64encode(raw).decode())
    view=ac.RepositoryView({"src/large.py":dict(mode="100644",type="blob",sha=oid,size=len(raw))},get)
    for path in ("../auth.json","https://example.invalid/a.py","src/unknown.py"):
        assert view.observe(dict(decision="read",path=path,offset=0,count=100))["status"]=="error"
    assert calls==[]
    out=view.observe(dict(decision="read",path="src/large.py",offset=19000,count=3000))
    assert out["status"]=="ok" and out["text"]==raw.decode()[19000:22000]
    assert out["total_chars"]==len(raw) and out["blob"]==oid
    assert calls==["/git/blobs/"+oid]


def test_open_research_reads_docs_and_unrelated_test_before_source(env,monkeypatch):
    api=env[3]
    add_dependency(api,"docs/architecture.md",b"Architecture notes.\n"*1000)
    add_dependency(api,"src/helper.py",b"VALUE = 2\n")
    add_dependency(api,"tests/integration_behavior.py",b"assert True\n")
    chat=AutonomousChat([
        dict(decision="read",path="docs/architecture.md",offset=17000,count=1000),
        dict(decision="list",query="tests/",cursor=0),
        dict(decision="read",path="tests/integration_behavior.py",offset=0,count=4000),
        dict(decision="read",path="src/helper.py",offset=0,count=4000),
        dict(decision="read",path="unknown.py",offset=0,count=4000),
        dict(decision="read",path="src/math.py",offset=0,count=4000),
        dict(decision="propose",task="Correct square to return x*x.",reason="Observed implementation.",
             criteria=["square returns x*x"],edit_paths=["src/math.py"],
             context_paths=["tests/integration_behavior.py"]),
    ])
    run,reader=research(env,monkeypatch,chat)
    result=run()
    assert len(chat.sends)==7 and len(chat.payloads)==1
    assert chat.materials[0]["observation"]["status"]=="start"
    assert "candidates" not in chat.materials[0]
    assert chat.materials[1]["observation"]["text"]==("Architecture notes.\n"*1000)[17000:18000]
    assert chat.materials[5]["observation"]["status"]=="error"
    assert result["profile"]["paths"]==["src/math.py","tests/integration_behavior.py"]
    assert result["evidence"]["semantic"]["cognition"]=="model-selected-tools-v1"
    assert not api.writes and not r.ids(env[0])
    assert run()==result and len(chat.sends)==7


def test_proposal_without_observation_is_rejected_as_feedback(env,monkeypatch):
    chat=AutonomousChat([
        dict(decision="propose",task="Correct square.",reason="Guess.",
             criteria=["square returns x*x"],edit_paths=["src/math.py"],context_paths=[]),
        dict(decision="read",path="src/math.py",offset=0,count=4000),
        dict(decision="propose",task="Correct square.",reason="Observed implementation.",
             criteria=["square returns x*x"],edit_paths=["src/math.py"],context_paths=[]),
    ])
    run,_=research(env,monkeypatch,chat)
    result=run()
    assert chat.materials[1]["observation"]["status"]=="error"
    assert result["profile"]["edit_paths"]==["src/math.py"]
    assert len(chat.sends)==3 and not env[3].writes


def test_resource_slice_yields_then_resumes_without_new_chat(env,monkeypatch):
    from codexia_manual_agent.standalone_host import autonomous_cognition as ac
    monkeypatch.setattr(ac,"SLICE_SENDS",2)
    chat=AutonomousChat()
    run,_=research(env,monkeypatch,chat)
    with pytest.raises(j.Blocked,match="AUTONOMOUS_RESEARCH_YIELDED"):
        run()
    assert len(chat.sends)==2 and not env[3].writes
    result=run()
    assert result["profile"]["edit_paths"]==["src/math.py"]
    assert len(chat.sends)==4 and len(chat.payloads)==1
    assert run()==result and len(chat.sends)==4

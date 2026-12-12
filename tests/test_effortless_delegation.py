"""P1a single-command journey through real Admission and PersistentHost."""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from codexia_manual_agent import cli
from codexia_manual_agent.standalone_host import (
    product_cli as c, product_admission as a, chat_provisioning as cp,
    product_registry as r, cwa_transport as u, cwa_child as child,
    local_storage as rt, program_authority as j,
)
from codexia_manual_agent.standalone_host.runtime_factory import RuntimeFactory
from test_chat_provisioning import ChatFixture, setup
from test_dw92c_admission import env
from test_dw92d_native_transport import Client, fake_confirm, ModelFixture


@pytest.fixture
def journey(env,monkeypatch,capsys,request):
    auto=getattr(request,'param',False)
    registry,pilots,request,api,chat,_=setup(env,monkeypatch)
    goal=request.pop("purpose")
    if auto:goal="Correct src/math.py square, keep tests unchanged."
    if auto=="autonomous":
        from test_autonomous_cognition import AutonomousChat
        chat=AutonomousChat()
        goal="Improve the reliability of the project."
    if auto in ("semantic","multi"):
        from test_semantic_discovery import SemanticChat
        chat=SemanticChat()
        goal="Improve the reliability of the project."
    if auto=="multi":
        from test_semantic_discovery import add_dependency
        import test_ajc01_quality_revision as quality_fixture
        # A deliberately coupled API change: either isolated edit fails the
        # independent fixture test. The actual Gen2 candidate is checked below.
        add_dependency(api,"src/math.py",b"from fixture_helper import factor\n\ndef square(x):\n    return factor(x) + x\n")
        add_dependency(api,"src/helper.py",b"def factor(x):\n    return x\n")
        add_dependency(api,"tests/test_math.py",b"from fixture_math import square\nfrom fixture_helper import factor\n\ndef test_square():\n    assert square(3) == 9\n    assert factor(3, 4) == 12\n")
        original_answer=chat.response_text
        def answer(prompt):
            raw=original_answer(prompt)
            if not chat.media[-1]:return raw  # ordinary READY is not JSON
            value=json.loads(raw)
            if chat.materials[-1]["stage"]=="assess":
                value=dict(binding=value["binding"],decision="read",path="src/helper.py",
                           reason="Need the factor API before changing square.")
            elif value["decision"]=="propose":
                value.update(source_excerpt="return factor(x) + x",
                             test_excerpt="assert square(3) == 9",
                             task="Correct square through a two-input multiplication helper.",
                             criterion="square(3) == 9 and factor(3, 4) == 12",
                             reason="Square delegates to a helper with the wrong API and adds x.",
                             additional_edits=[dict(path="src/helper.py",excerpt="def factor(x):",
                                                    reason="Provide a two-input multiplication contract.")])
            return j.canonical(value)
        chat.response_text=answer
        def multi_patch():
            return dict(task="Correct square through a two-input multiplication helper.",
                        criteria=["square(3) == 9 and factor(3, 4) == 12"],
                        edits=[dict(path="src/math.py",before="return factor(x) + x\n",
                                    after="return factor(x, x)\n"),
                               dict(path="src/helper.py",before="def factor(x):\n    return x\n",
                                    after="def factor(x, y):\n    return x*y\n")])
        monkeypatch.setattr(quality_fixture,"patch",multi_patch)
    profile_path=pilots.parent/"project.json"
    rt.write_new(profile_path,request)
    cls=a.ex.GhApi
    original=cls.__init__
    def run(args,**kw):
        method=args[6]
        body=json.loads(kw["input"]) if method=="POST" else None
        return NS(returncode=0,stdout=json.dumps(api(method,args[2],body)))
    monkeypatch.setattr(cls,"__init__",lambda self,repo,**kw:original(self,repo,run=kw.get("run",run)))
    monkeypatch.setattr(a.ex.time,"sleep",lambda _:None)
    if auto:
        from test_ajc01_quality_revision import QualityTransport
        from test_project_discovery import DiscoveryRead
        from codexia_manual_agent.standalone_host import project_discovery as d, adaptive_development_ports as ap
        reader=DiscoveryRead(api)
        monkeypatch.setattr(d,'GhDiscovery',lambda repo:reader)
        # Older journey tests pin the historical route; the new test uses the real default.
        if auto!='autonomous':monkeypatch.setattr(d,'DEFAULT_ROUTE','legacy-v1',raising=False)
        orig=ap.GhApi.__init__
        monkeypatch.setattr(ap.GhApi,'__init__',lambda self,repo,**kw:orig(self,repo,run=kw.get('run',run)))
        model=QualityTransport(api,'adequate')
    else:model=ModelFixture()
    model.anchors={}
    latest_text={}
    sends=[]
    bind=RuntimeFactory().request_binding
    def launch(args,timeout,*,capture=False):
        if args[0]=="semantic":
            chat.launch(args,timeout,capture=capture)
            return
        if args[0]=="bootstrap":
            chat.launch(args,timeout,capture=capture)
            cid=chat.last
            anchor,text=chat.latest(cid)
            model.anchors[cid]=anchor
            latest_text[cid]=text
            return
        parser=argparse.ArgumentParser()
        child.add_child_parsers(parser.add_subparsers(dest="action",required=True))
        x=parser.parse_args(args)
        if x.action=="latest":
            return j.canonical(dict(anchor=model.latest(x.chat),text=latest_text[x.chat])).encode()
        assert x.action=="send" and not capture
        s,store,pending,g,ledger,intent=bind(x.root,x.request,active=True)
        path=u.record_path(store,g.request_id)
        prompt=u.render_prompt(pending.request)
        sends.append(g.request_id)
        result=model.send_once(g,prompt)
        latest_text[g.conversation_id]=result.response_text
        client=Client(g,prompt,path,mode="ok",text=result.response_text,
                      assistant=result.assistant_message_id,user=result.user_message_id)
        child.execute(x,bind=bind,client_for=lambda *a,**k:client,confirm=fake_confirm)
    monkeypatch.setattr(c,"launch",launch)
    calls=[]
    def execute(answer="START",*extra,goal_override=None):
        def confirm():
            calls.append(answer)
            if answer=="START":api.allow_effects=True
            return answer
        monkeypatch.setattr("builtins.input",confirm)
        source=["--repository","example/project","--auth-file",request["transport"]["auth_file"]] if auto else ["--profile",str(profile_path)]
        code=cli.main(["runtime","delegate","--registry",str(registry),*source,goal if goal_override is None else goal_override,*extra])
        out=capsys.readouterr()
        return code,out
    return NS(execute=execute,registry=registry,pilots=pilots,profile=profile_path,
              chat=chat,api=api,sends=sends,confirmations=calls)


def test_one_command_decline_then_complete_and_repeat(journey):
    x=journey
    code,out=x.execute("NO")
    assert code==1 and "START_DECLINED" in out.err
    assert len(x.chat.sends)==2 and not x.sends and not x.api.writes
    assert not r.ids(x.registry) and not list(x.pilots.iterdir())
    assert all(cid not in out.err for cid in x.chat.payloads)
    code,out=x.execute()
    assert code==0,out.err
    result=json.loads(out.out)
    assert result["state"]=="completed" and result["completion_id"]
    assert result["publication"]["draft"] and result["ci"]["conclusion"]=="success"
    assert len(x.confirmations)==2 and len(x.chat.sends)==2 and len(x.sends)==4
    assert len(x.api.writes)==5 and len(r.ids(x.registry))==1
    view=r.status(x.registry,result["work_id"])
    assert view["revoked"] and not view["pending_intents"] and not view["pending_post_intents"]
    before=len(x.api.calls)
    code,out=x.execute()
    assert code==0,out.err
    assert json.loads(out.out)==result
    assert len(x.confirmations)==2 and len(x.chat.sends)==2 and len(x.sends)==4
    assert len(x.api.writes)==5 and len(x.api.calls)==before


def test_delegate_unknown_bootstrap_is_not_replayed(journey):
    x=journey
    x.chat.mode="lost"
    code,out=x.execute()
    assert code==1 and "BOOTSTRAP_OUTCOME_UNKNOWN" in out.err
    x.chat.mode="normal"
    code,out=x.execute()
    assert code==1 and "BOOTSTRAP_OUTCOME_UNKNOWN" in out.err
    assert len(x.chat.sends)==1 and not x.confirmations and not x.api.writes and not r.ids(x.registry)


def test_delegate_invalid_profile_before_any_effect(journey):
    x=journey
    request=rt.read_json(x.profile)
    request["edit_paths"]=["../outside.py"]
    x.profile.write_text(json.dumps(request))
    code,out=x.execute()
    assert code==1
    assert not x.chat.sends and not x.sends and not x.confirmations and not x.api.writes


def test_delegate_rejects_changed_saved_plan(journey):
    x=journey
    assert x.execute("NO")[0]==1
    plans=list(x.registry.parent.glob("delegations-*/**/plan.json"))
    assert len(plans)==1
    plan=rt.read_json(plans[0])
    plan["request"]["purpose"]="different"
    plans[0].write_text(json.dumps(plan))
    code,out=x.execute()
    assert code==1 and "DELEGATE_PLAN_CHANGED" in out.err
    assert len(x.chat.sends)==2 and len(x.confirmations)==1 and not x.api.writes


def test_completed_work_with_unclosed_slice_reports_recovery(journey):
    x=journey
    code,out=x.execute()
    assert code==0,out.err
    result=json.loads(out.out)
    assert result["state"]=="completed"
    host=x.registry/"host-v1"/result["work_id"]
    last=sorted(host.glob("*.receipt.json"))[-1]
    # Simulate the durable state if the process stopped after canonical
    # completion and revocation, but before saving the final slice receipt.
    last.unlink()
    before=(len(x.chat.sends),len(x.sends),len(x.api.writes),len(x.confirmations))
    code,out=x.execute()
    assert code==0,out.err
    observed=json.loads(out.out)
    assert observed["state"]=="completed" and observed["completion_id"]==result["completion_id"]
    assert observed["stop_reason"]=="slice_recovery_required"
    assert (len(x.chat.sends),len(x.sends),len(x.api.writes),len(x.confirmations))==before


@pytest.mark.parametrize("journey",[True],indirect=True)
def test_repository_goal_without_profile_completes_and_reuses_discovery(journey):
    x=journey
    x.profile.unlink()
    code,out=x.execute()
    assert code==0,out.err
    result=json.loads(out.out)
    assert result["state"]=="completed" and result["completion_id"]
    assert len(x.chat.sends)==2 and len(x.sends)==4 and len(x.api.writes)==5
    assert len(x.confirmations)==1
    before=len(x.api.calls)
    code,out=x.execute()
    assert code==0,out.err
    assert json.loads(out.out)==result
    assert len(x.api.calls)==before and len(x.confirmations)==1


@pytest.mark.parametrize("journey",["semantic"],indirect=True)
def test_broad_goal_delegates_one_evidence_grounded_increment(journey):
    x=journey
    x.profile.unlink()
    code,out=x.execute()
    assert code==0,out.err
    result=json.loads(out.out)
    assert result["state"]=="completed" and result["completion_id"]
    assert result["delegated_goal"]=="Improve the reliability of the project."
    assert result["scope"]=="first_increment"
    assert result["selected_task"].startswith("Correct square to return x*x.")
    assert len(x.confirmations)==1 and len(x.chat.sends)==4 and len(x.sends)==4
    assert len(x.api.writes)==5
    before=len(x.api.calls)
    code,out=x.execute()
    assert code==0,out.err
    assert json.loads(out.out)==result
    assert len(x.api.calls)==before and len(x.chat.sends)==4


@pytest.mark.parametrize("journey",["semantic"],indirect=True)
def test_semantic_route_is_not_reselected_after_ambiguous_turn(journey,monkeypatch):
    from codexia_manual_agent.standalone_host import project_discovery as d
    x=journey
    x.chat.mode="lost"
    code,out=x.execute()
    assert code==1 and "SEMANTIC_OUTCOME_UNKNOWN" in out.err
    x.chat.mode="normal"
    def cannot_reselect(*args,**kwargs):
        pytest.fail("Interrupted semantic discovery must not switch to another route")
    monkeypatch.setattr(d,"discover",cannot_reselect)
    code,out=x.execute()
    assert code==1 and "SEMANTIC_OUTCOME_UNKNOWN" in out.err
    assert len(x.chat.sends)==1 and not x.sends and not x.api.writes and not x.confirmations


@pytest.mark.parametrize("journey",["semantic"],indirect=True)
def test_distinct_original_intents_do_not_share_prepared_work(journey):
    x=journey
    assert x.execute("NO")[0]==1
    code,out=x.execute("NO",goal_override="Improve the maintainability of the project.")
    assert code==1 and "START_DECLINED" in out.err
    plans=list(x.registry.parent.glob("delegations-*/**/plan.json"))
    assert len(plans)==2
    assert len(x.chat.sends)==8 and len(x.confirmations)==2
    # Four research turns in one chat, four separate Work READY chats.
    assert len(x.chat.payloads)==5
    assert not x.api.writes and not x.sends and not r.ids(x.registry)


@pytest.mark.parametrize("journey",["multi"],indirect=True)
def test_broad_goal_completes_one_multifile_draft(journey,monkeypatch):
    x=journey
    code,out=x.execute()
    assert code==0,out.err
    result=json.loads(out.out)
    assert result["state"]=="completed" and result["completion_id"]
    assert result["scope"]=="first_increment" and result["ci"]["conclusion"]=="success"
    assert len(x.confirmations)==1 and len(x.sends)==4 and len(x.chat.sends)==5
    assert len(x.api.writes)==6
    assert [endpoint for endpoint,_ in x.api.writes]==[
        "/git/blobs","/git/blobs","/git/trees","/git/commits","/git/refs","/pulls"]
    changed={row["path"] for row in x.api.writes[2][1]["tree"]}
    assert changed=={"src/math.py","src/helper.py"}
    # Exercise the exact fixture-produced candidate bytes, independently of
    # the simulated GitHub CI success. Verify that neither half alone works.
    import base64
    import sys
    from types import ModuleType
    from codexia_manual_agent.standalone_host import git_preparation as p
    blobs={p.oid(raw):raw for _,body in x.api.writes[:2]
           for raw in [base64.b64decode(body["content"])]}
    modified={row["path"]:blobs[row["sha"]] for row in x.api.writes[2][1]["tree"]}
    assert modified=={
        "src/math.py":b"from fixture_helper import factor\n\ndef square(x):\n    return factor(x, x)\n",
        "src/helper.py":b"def factor(x, y):\n    return x*y\n",
    }
    def check_variant(paths):
        with monkeypatch.context() as mp:
            for path,name in (("src/helper.py","fixture_helper"),("src/math.py","fixture_math")):
                module=ModuleType(name)
                mp.setitem(sys.modules,name,module)
                raw=modified[path] if path in paths else x.api.read.raw[path]
                exec(compile(raw,path,"exec"),module.__dict__)
            ns={}
            exec(compile(x.api.read.raw["tests/test_math.py"],"tests/test_math.py","exec"),ns)
            ns["test_square"]()
    for paths in (set(),{"src/math.py"},{"src/helper.py"}):
        with pytest.raises((AssertionError,TypeError)):check_variant(paths)
    check_variant(changed)
    assert x.api.next_tree["tests/test_math.py"]==x.api.base["tests/test_math.py"]
    assert x.api.next_tree[x.api.git.workflow_path]==x.api.base[x.api.git.workflow_path]
    assert x.api.refs["main"]==x.api.git.commit and not x.api.pr["merged"]
    view=r.status(x.registry,result["work_id"])
    assert not view["pending_intents"] and not view["pending_post_intents"] and view["revoked"]
    before=len(x.api.calls)
    code,out=x.execute()
    assert code==0 and json.loads(out.out)==result
    assert len(x.api.calls)==before and len(x.api.writes)==6 and len(x.confirmations)==1


@pytest.mark.parametrize("journey",["multi"],indirect=True)
def test_second_blob_unknown_outcome_never_replays_multifile_draft(journey):
    x=journey
    def interrupted(n):
        if n==2:raise TimeoutError("second blob outcome unknown")
    x.api.on_write=interrupted
    x.execute()
    assert len(x.api.writes)==2
    assert [endpoint for endpoint,_ in x.api.writes]==["/git/blobs","/git/blobs"]
    assert len(r.ids(x.registry))==1
    wid=r.ids(x.registry)[0]
    view=r.status(x.registry,wid)
    assert view["completion_id"] is None
    assert view["pending_post_intents"]
    x.api.on_write=lambda n:None
    before=(len(x.api.writes),len(x.sends),len(x.chat.sends),len(x.confirmations))
    x.execute()
    assert (len(x.api.writes),len(x.sends),len(x.chat.sends),len(x.confirmations))==before
    assert not x.api.pr and x.api.refs["main"]==x.api.git.commit


@pytest.mark.parametrize("journey",["autonomous"],indirect=True)
def test_default_delegation_uses_model_selected_tools_then_existing_gen2(journey):
    x=journey
    code,out=x.execute()
    assert code==0,out.err
    result=json.loads(out.out)
    assert result["state"]=="completed" and result["scope"]=="first_increment"
    assert len(x.chat.sends)==6 and len(x.chat.payloads)==3
    assert len(x.confirmations)==1 and len(x.api.writes)==5 and len(x.sends)==4
    before=len(x.api.calls)
    code,out=x.execute()
    assert code==0 and json.loads(out.out)==result
    assert len(x.api.calls)==before and len(x.chat.sends)==6

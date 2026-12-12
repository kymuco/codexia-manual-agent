"""P1c: evidence-directed first improvement from a broad human goal."""
import copy
import json
from pathlib import Path

import pytest

from codexia_manual_agent.standalone_host import (
    project_discovery as d, program_authority as j, cwa_transport as u,
    product_registry as r,
)
from test_chat_provisioning import ChatFixture
from test_project_discovery import DiscoveryRead
from test_dw92c_admission import env


class SemanticChat(ChatFixture):
    def __init__(self):
        super().__init__()
        self.finding="normal"
        self.materials=[]

    def response_text(self,prompt):
        if self.media[-1]:
            raw,name=self.media[-1][0]
            assert name=="project-context.json"
            data=json.loads(raw)
        elif "\nDATA:\n" in prompt:
            data=json.loads(prompt.split("\nDATA:\n",1)[1])
        else:return super().response_text(prompt)
        self.materials.append(data)
        response=dict(binding=data["binding"])
        if data["stage"]=="select":
            response.update(decision="inspect",target="src/math.py",
                            reason="Square calculation is a candidate worth inspecting.")
            if self.finding=="outside":response["target"]="other.py"
        else:
            response.update(decision="propose",target="src/math.py",
                            source_excerpt="return x",test_path="tests/test_math.py",
                            test_excerpt="assert True",task="Correct square to return x*x.",
                            reason="The function returns its input rather than its square.",
                            criterion="square returns x*x")
            if self.finding=="invented":response["source_excerpt"]="return 999"
            if self.finding=="bad-binding":response["binding"]="0"*64
            if self.finding=="stop":
                response=dict(binding=data["binding"],decision="stop",
                              reason="Existing test does not establish expected square behavior.")
        return j.canonical(response)

    def launch(self,args,timeout,*,capture=False):
        if args[0]=="semantic":
            from codexia_manual_agent.standalone_host.semantic_discovery import child
            assert not capture
            child(Path(args[2]),client_for=lambda *a,**k:self,canonical=self.canonical)
        else:super().launch(args,timeout,capture=capture)


def setup_semantic(env,monkeypatch):
    from codexia_manual_agent.standalone_host import semantic_discovery as sd
    registry,pilots,request,api,_=env
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    reader=DiscoveryRead(api)
    chat=SemanticChat()
    goal="Improve the reliability of the project."
    # Use the actual durable selection entry, with a real repository reader.
    def run(goal=goal):
        return sd.discover(registry,request["repository"],goal,
                           request["transport"]["auth_file"],attempt="default",
                           read=reader,launch=chat.launch)
    return run,chat,api,registry,pilots


def test_broad_goal_chooses_grounded_first_task_and_preserves_original(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    result=run()
    assert result["goal"]=="Improve the reliability of the project."
    assert result["purpose"].startswith("Correct square to return x*x.")
    assert result["profile"]["edit_paths"]==["src/math.py"]
    assert result["profile"]["execution"]["criteria"][0]=="square returns x*x"
    assert result["evidence"]["semantic"]["source_excerpt"]=="return x"
    assert result["evidence"]["semantic"]["test_excerpt"]=="assert True"
    assert [m["stage"] for m in chat.materials]==["select","assess"]
    assert "return x" not in j.canonical(chat.materials[0])
    assert "return x" in j.canonical(chat.materials[1])
    assert "DO_NOT_EXPORT_AUTH_BYTES" not in j.canonical(chat.materials)
    assert not api.writes and not r.ids(registry) and not list(pilots.iterdir())
    assert run()==result and len(chat.sends)==2


@pytest.mark.parametrize("finding,reason,sends",[
    ("outside","SEMANTIC_TARGET_NOT_OFFERED",1),
    ("invented","SEMANTIC_EXCERPT_NOT_OBSERVED",2),
    ("bad-binding","SEMANTIC_RESPONSE_BINDING",2),
    ("stop","SEMANTIC_NO_SUPPORTED_TASK",2),
])
def test_unsubstantiated_selection_cannot_start_work(env,monkeypatch,finding,reason,sends):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    chat.finding=finding
    for _ in range(2):
        with pytest.raises(j.Blocked,match=reason):
            run()
    assert len(chat.sends)==sends and not api.writes and not r.ids(registry)


def test_unknown_discovery_send_is_not_replayed(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    chat.mode="lost"
    with pytest.raises(j.Blocked,match="SEMANTIC_OUTCOME_UNKNOWN"):
        run()
    chat.mode="normal"
    with pytest.raises(j.Blocked,match="SEMANTIC_OUTCOME_UNKNOWN"):
        run()
    assert len(chat.sends)==1 and not api.writes


def test_saved_identity_recovers_without_new_selection(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    chat.mode="read-error"
    with pytest.raises(TimeoutError):
        run()
    chat.mode="normal"
    result=run()
    assert result["profile"]["edit_paths"]==["src/math.py"]
    assert len(chat.sends)==2


def test_new_discovery_uses_native_file_context(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    result=run()
    assert len(chat.media)==2 and all(len(items)==1 for items in chat.media)
    for (_,prompt),items,data in zip(chat.sends,chat.media,chat.materials):
        raw,name=items[0]
        assert type(raw) is bytes and name=="project-context.json"
        assert json.loads(raw)==data
        assert "project-context.json" in prompt and data["binding"] in prompt
        assert "Use available" in prompt
        assert "No tools or effects." not in prompt
        assert "return x" not in prompt
        assert "DO_NOT_EXPORT_AUTH_BYTES" not in raw.decode()
    assert result["evidence"]["semantic"]["context_transport"]=="native-file-v1"
    assert not api.writes
    assert run()==result and len(chat.sends)==2


def test_canonical_attachment_substitution_blocks_recovery(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    chat.mode="read-error"
    with pytest.raises(TimeoutError):
        run()
    payload=chat.payloads[chat.last]
    msg=payload["mapping"][payload["mapping"][payload["current_node"]]["parent"]]["message"]
    msg["metadata"]["attachments"][0]["id"]="file-substituted"
    chat.mode="normal"
    with pytest.raises(j.Blocked,match="MEDIA_READBACK_CHANGED"):
        run()
    assert len(chat.sends)==1 and not api.writes and not r.ids(registry)


def test_upload_before_dispatch_identity_is_not_replayed(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    calls=[]
    send=chat.send
    def interrupted(*args,**kwargs):
        assert kwargs["media"]
        calls.append(kwargs["media"])
        raise TimeoutError("upload may have happened before dispatch callback")
    monkeypatch.setattr(chat,"send",interrupted)
    with pytest.raises(j.Blocked,match="SEMANTIC_OUTCOME_UNKNOWN"):
        run()
    monkeypatch.setattr(chat,"send",send)
    with pytest.raises(j.Blocked,match="SEMANTIC_OUTCOME_UNKNOWN"):
        run()
    assert len(calls)==1 and not chat.sends and not api.writes and not r.ids(registry)


def test_legacy_semantic_job_keeps_text_only_contract(env,monkeypatch):
    from codexia_manual_agent.standalone_host import (
        semantic_discovery as sd, chat_provisioning as cp, local_storage as rt,
    )
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    registry,_=r.base(registry)
    request=env[2]
    settings=u.settings(request["transport"]["auth_file"])
    identity=dict(registry=str(registry),repository=request["repository"],
                  goal="Improve the reliability of the project.",
                  auth_file=settings["auth_file"],attempt="default")
    root=sd._location(registry,identity)
    cp._folder(root.parent);cp._folder(root)
    job=u.seal(dict(schema="codexia.semantic-discovery.v1",identity=identity,settings=settings))
    rt.write_new(root/"job.json",job)
    result=run()
    assert chat.media==[[],[]] and len(chat.sends)==2
    assert all("\nDATA:\n" in prompt for _,prompt in chat.sends)
    assert "context_transport" not in result["evidence"]["semantic"]
    assert u.read_sealed(root/"job.json")==job
    assert run()==result and len(chat.sends)==2


def test_research_continues_exact_conversation_and_parent(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    result=run()
    assert len(chat.sends)==2 and len(chat.payloads)==1
    cid=chat.sends[0][0]
    assert chat.sends[1][0]==cid
    payload=chat.payloads[cid];nodes=payload["mapping"]
    final=nodes[payload["current_node"]];user=nodes[final["parent"]]
    previous=nodes[user["parent"]]
    assert previous["message"]["author"]["role"]=="assistant"
    assert json.loads(previous["message"]["content"]["parts"][0])["decision"]=="inspect"
    assert result["evidence"]["semantic"]["cognition_continuity"]=="same-research-chat-v1"
    assert run()==result and len(chat.sends)==2 and not api.writes


def test_research_parent_changed_before_assessment_never_sends(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    launch=chat.launch
    def changed(args,timeout,**kwargs):
        if args[0]=="semantic" and Path(args[2]).name=="assess":
            payload=chat.payloads[chat.last]
            payload["mapping"][payload["current_node"]]["message"]["content"]["parts"]=["Different answer"]
        return launch(args,timeout,**kwargs)
    monkeypatch.setattr(chat,"launch",changed)
    with pytest.raises(j.Blocked,match="COGNITION_PARENT_CHANGED"):
        run()
    assert len(chat.sends)==1 and not api.writes and not r.ids(registry)


def test_assessment_known_identity_recovers_without_duplicate_upload(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    read=chat._get_conversation_payload
    fail=[True]
    def interrupted(cid):
        if len(chat.sends)==2 and fail[0]:raise TimeoutError("lost assessment readback")
        return read(cid)
    monkeypatch.setattr(chat,"_get_conversation_payload",interrupted)
    with pytest.raises(TimeoutError):
        run()
    assert len(chat.sends)==2 and len(chat.payloads)==1
    fail[0]=False
    result=run()
    assert result["profile"]["edit_paths"]==["src/math.py"]
    assert len(chat.sends)==2 and len(chat.media)==2 and not api.writes


def test_assessment_unknown_send_never_replayed(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    send=chat.send
    def interrupted(*args,**kwargs):
        if len(chat.sends)==1:chat.mode="lost"
        return send(*args,**kwargs)
    monkeypatch.setattr(chat,"send",interrupted)
    with pytest.raises(j.Blocked,match="SEMANTIC_OUTCOME_UNKNOWN"):
        run()
    chat.mode="normal"
    monkeypatch.setattr(chat,"send",send)
    with pytest.raises(j.Blocked,match="SEMANTIC_OUTCOME_UNKNOWN"):
        run()
    assert len(chat.sends)==2 and len(chat.payloads)==1 and not api.writes


def test_assessment_wrong_dispatch_parent_never_admitted(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    send=chat.send
    def wrong(*args,**kwargs):
        if len(chat.sends)==1 and kwargs.get("conversation") is not None:
            callback=kwargs["on_dispatch_identity"]
            def changed(value):
                callback(dict(value,parent_message_id="00000000-0000-0000-0000-000000000099"))
            kwargs["on_dispatch_identity"]=changed
        return send(*args,**kwargs)
    monkeypatch.setattr(chat,"send",wrong)
    with pytest.raises(j.Blocked):
        run()
    assert len(chat.sends)==1 and not api.writes and not r.ids(registry)


def test_project_research_context_survives_distinct_goals(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    first=run()
    second=run("Improve maintainability.")
    assert first["goal"]!=second["goal"]
    assert len(chat.sends)==4 and len(chat.payloads)==1
    assert len({cid for cid,_ in chat.sends})==1
    assert second["evidence"]["semantic"]["project_context_reused"] is True
    assert first["evidence"]["semantic"]["project_context_reused"] is False
    assert run()==first and run("Improve maintainability.")==second
    assert len(chat.sends)==4 and not api.writes and not r.ids(registry)


def test_unknown_research_outcome_fences_other_goal(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    chat.mode="lost"
    with pytest.raises(j.Blocked,match="SEMANTIC_OUTCOME_UNKNOWN"):
        run()
    chat.mode="normal"
    with pytest.raises(j.Blocked,match="PROJECT_RESEARCH_PENDING"):
        run("Improve maintainability.")
    assert len(chat.sends)==1 and not api.writes


def test_project_parent_drift_never_allocates_replacement(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    run()
    payload=chat.payloads[chat.last]
    payload["mapping"][payload["current_node"]]["message"]["content"]["parts"]=["Changed externally"]
    with pytest.raises(j.Blocked,match="COGNITION_PARENT_CHANGED"):
        run("Improve maintainability.")
    assert len(chat.sends)==2 and len(chat.payloads)==1 and not api.writes


def test_known_stop_allows_new_project_direction(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    chat.finding="stop"
    with pytest.raises(j.Blocked,match="SEMANTIC_NO_SUPPORTED_TASK"):
        run()
    chat.finding="normal"
    result=run("Improve maintainability.")
    assert result["evidence"]["semantic"]["project_context_reused"] is True
    assert len(chat.sends)==4 and len(chat.payloads)==1
    with pytest.raises(j.Blocked,match="SEMANTIC_NO_SUPPORTED_TASK"):
        run()
    assert len(chat.sends)==4 and not api.writes


def test_saved_project_result_is_reconciled_for_next_goal(env,monkeypatch):
    from codexia_manual_agent.standalone_host import project_cognition as pc
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    settle=pc.settle
    def interrupted(*args,**kwargs):
        raise RuntimeError("local result saved before project settlement")
    monkeypatch.setattr(pc,"settle",interrupted)
    with pytest.raises(RuntimeError,match="local result saved"):
        run()
    assert len(chat.sends)==2 and len(chat.payloads)==1
    monkeypatch.setattr(pc,"settle",settle)
    result=run("Improve maintainability.")
    assert result["evidence"]["semantic"]["project_context_reused"] is True
    assert len(chat.sends)==4 and len(chat.payloads)==1
    assert run()["goal"]=="Improve the reliability of the project."
    assert len(chat.sends)==4 and not api.writes


@pytest.mark.parametrize("schema,chat_count",[
    ("codexia.semantic-discovery.v2",2),
    ("codexia.semantic-discovery.v3",1),
])
def test_old_native_discovery_retains_its_contract(env,monkeypatch,schema,chat_count):
    from codexia_manual_agent.standalone_host import (
        semantic_discovery as sd, chat_provisioning as cp, local_storage as rt,
    )
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    registry,_=r.base(registry)
    request=env[2]
    settings=u.settings(request["transport"]["auth_file"])
    identity=dict(registry=str(registry),repository=request["repository"],
                  goal="Improve the reliability of the project.",
                  auth_file=settings["auth_file"],attempt="default")
    root=sd._location(registry,identity)
    cp._folder(root.parent);cp._folder(root)
    job=u.seal(dict(schema=schema,identity=identity,settings=settings))
    rt.write_new(root/"job.json",job)
    result=run()
    assert len(chat.payloads)==chat_count and len(chat.sends)==2
    assert all(chat.media)
    assert "project_context_reused" not in result["evidence"]["semantic"]
    assert u.read_sealed(root/"job.json")==job
    assert run()==result and len(chat.sends)==2


def add_dependency(api,path="src/helper.py",raw=b"def factor():\n    return 2\n"):
    from codexia_manual_agent.standalone_host import git_preparation as p
    api.read.raw[path]=raw
    api.base[path]=dict(path=path,sha=p.oid(raw),mode="100644",type="blob",size=len(raw))


def request_more(chat,path="src/helper.py"):
    original=chat.response_text
    def answer(prompt):
        value=json.loads(original(prompt))
        if chat.materials[-1]["stage"]=="assess":
            value=dict(binding=value["binding"],decision="read",path=path,
                       reason="Need the dependency contract before choosing a change.")
        return j.canonical(value)
    chat.response_text=answer


def test_research_selects_additional_evidence_and_hands_it_to_worker(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    add_dependency(api)
    request_more(chat)
    result=run()
    assert len(chat.sends)==3 and len(chat.payloads)==1
    assert [m["stage"] for m in chat.materials]==["select","assess","inspect-01"]
    assert chat.materials[-1]["additional"][0]["text"]=="def factor():\n    return 2\n"
    assert result["profile"]["paths"]==["src/math.py","tests/test_math.py","src/helper.py"]
    assert result["profile"]["edit_paths"]==["src/math.py"]
    assert result["evidence"]["semantic"]["final_stage"]=="inspect-01"
    assert result["evidence"]["semantic"]["additional_paths"]==["src/helper.py"]
    assert not api.writes and not r.ids(registry)
    assert run()==result and len(chat.sends)==3


@pytest.mark.parametrize("path",["../auth.json","https://example.org/a.py","src/math.py","unknown.py"])
def test_research_rejects_unoffered_or_already_read_file(env,monkeypatch,path):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    add_dependency(api)
    request_more(chat,path)
    with pytest.raises(j.Blocked,match="SEMANTIC_READ_NOT_OFFERED"):
        run()
    assert len(chat.sends)==2 and not api.writes and not r.ids(registry)


def test_extra_turn_recovery_reuses_saved_receipt(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    add_dependency(api);request_more(chat)
    read=chat._get_conversation_payload
    fail=[True]
    def interrupted(cid):
        if len(chat.sends)==3 and fail[0]:raise TimeoutError("readback interrupted")
        return read(cid)
    monkeypatch.setattr(chat,"_get_conversation_payload",interrupted)
    with pytest.raises(TimeoutError):
        run()
    fail[0]=False
    result=run()
    assert result["evidence"]["semantic"]["final_stage"]=="inspect-01"
    assert len(chat.sends)==3 and len(chat.payloads)==1 and not api.writes


def test_research_limit_settles_without_false_completion(env,monkeypatch):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    for i in range(4):
        add_dependency(api,"src/helper"+str(i)+".py",f"VALUE = {i}\n".encode())
    original=chat.response_text
    def answer(prompt):
        value=json.loads(original(prompt))
        m=chat.materials[-1]
        if m["stage"]!="select":
            value=dict(binding=value["binding"],decision="read",
                       path="src/helper"+str(len(m.get("additional",[])))+".py",
                       reason="Need another dependency.")
        return j.canonical(value)
    chat.response_text=answer
    with pytest.raises(j.Blocked,match="SEMANTIC_RESEARCH_BUDGET"):
        run()
    assert len(chat.sends)==5 and not api.writes and not r.ids(registry)
    with pytest.raises(j.Blocked,match="SEMANTIC_RESEARCH_BUDGET"):
        run()
    assert len(chat.sends)==5
    chat.response_text=original
    result=run("Improve maintainability.")
    assert result["evidence"]["semantic"]["project_context_reused"]
    assert len(chat.sends)==7 and len(chat.payloads)==1


@pytest.mark.parametrize("path,excerpt,reason",[
    ("src/helper.py","invented","SEMANTIC_EDIT_EXCERPT"),
    ("tests/test_math.py","assert True","SEMANTIC_EDIT_SCOPE"),
    ("src/math.py","return x","SEMANTIC_EDIT_SCOPE"),
    ("unknown.py","return 2","SEMANTIC_EDIT_SCOPE"),
])
def test_additional_edit_requires_read_source_and_exact_excerpt(env,monkeypatch,path,excerpt,reason):
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    add_dependency(api);request_more(chat)
    original=chat.response_text
    def answer(prompt):
        v=json.loads(original(prompt))
        if v["decision"]=="propose":
            v["additional_edits"]=[dict(path=path,excerpt=excerpt,reason="Needed for the same goal.")]
        return j.canonical(v)
    chat.response_text=answer
    with pytest.raises(j.Blocked,match=reason):
        run()
    assert len(chat.sends)==3 and not api.writes and not r.ids(registry)


def test_v5_research_contract_remains_readable_without_multi_promotion(env,monkeypatch):
    from codexia_manual_agent.standalone_host import (
        semantic_discovery as sd, chat_provisioning as cp, local_storage as rt,
    )
    run,chat,api,registry,pilots=setup_semantic(env,monkeypatch)
    registry,_=r.base(registry)
    request=env[2]
    settings=u.settings(request["transport"]["auth_file"])
    identity=dict(registry=str(registry),repository=request["repository"],
                  goal="Improve the reliability of the project.",
                  auth_file=settings["auth_file"],attempt="default")
    root=sd._location(registry,identity)
    cp._folder(root.parent);cp._folder(root)
    job=u.seal(dict(schema="codexia.semantic-discovery.v5",identity=identity,settings=settings))
    rt.write_new(root/"job.json",job)
    add_dependency(api);request_more(chat)
    result=run()
    assert result["profile"]["edit_paths"]==["src/math.py"]
    assert result["evidence"]["semantic"]["final_stage"]=="inspect-01"
    assert "editable_paths" not in result["evidence"]["semantic"]
    assert all("additional_edits" not in prompt for _,prompt in chat.sends)
    assert u.read_sealed(root/"job.json")==job
    assert run()==result and len(chat.sends)==3

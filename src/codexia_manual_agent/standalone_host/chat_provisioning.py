"""Prepare a native Work plan without manually creating READY conversations.

Provisioning has its own narrow effect: a new ordinary persistent READY turn.
It never grants Work authority or writes to GitHub. The existing Admission
and runtime remain the sole route to canonical Work creation and execution.
"""
import os
from pathlib import Path

from codexia_manual_agent.standalone_host import (
    cwa_transport as u, local_storage as rt, product_admission as a,
    native_context_media as nm,
    product_registry as r, program_authority as j,
)
from codexia_manual_agent.standalone_host.registry_storage import identity

SCHEMA = "codexia.chat-preparation.v1"
LANES = ("worker", "controller")
PLACEHOLDERS = {lane: "00000000-0000-0000-0000-00000000000" + str(i)
                for i, lane in enumerate(LANES, 1)}


def request_for_admission(request):
    j.require(type(request) is dict and "chats" not in request, "PREPARE_NO_MANUAL_CHATS")
    return a.normalize(dict(request, chats=PLACEHOLDERS))


def _marker(request, lane):
    j.require(lane in LANES, "BOOTSTRAP_LANE")
    return (a.research.MARKERS if request["pack"] == "reviewed-research"
            else a.dev.MARKERS)[lane]


def _prompt(job, lane):
    # No task data or credentials in the initialization turn.
    return "Reply with exactly the following single line, without formatting:\n" + _marker(job["request"], lane)


def _root(registry, plan):
    return registry / "chat-preparations-v1" / j.sha(os.path.normcase(str(plan)))


def _folder(path):
    path.mkdir(exist_ok=True)
    j.require(r.safe_path(path).is_dir(), "PREPARE_DIRECTORY")
    return path


def _load_job(root):
    root = r.safe_path(root)
    job = u.read_sealed(root / "preparation.json")
    j.require(set(job) == {"schema", "registry", "plan_path", "request", "settings",
                          "basis_sha256", "sha256"} and job["schema"] == SCHEMA
              and j.hex64(job["basis_sha256"]), "PREPARE_INTENT")
    registry, _ = r.base(job["registry"])
    plan = Path(job["plan_path"])
    j.require(plan.is_absolute() and _root(registry, plan) == root, "PREPARE_ROOT_CHANGED")
    normalized = request_for_admission(job["request"])
    j.require({k:v for k,v in normalized.items() if k!="chats"} == job["request"]
              and u.settings(normalized["transport"]["auth_file"]) == job["settings"],
              "PREPARE_INTENT_CHANGED")
    return job


def _intent(job, lane):
    return u.seal(dict(schema=SCHEMA, preparation_sha256=job["sha256"], lane=lane,
                       prompt_sha256=j.sha(_prompt(job, lane))))


def _dispatch(value):
    j.require(type(value) is dict and set(value) == {"conversation_id", "user_message_id",
                                                    "parent_message_id", "temporary"}
              and value["temporary"] is False, "BOOTSTRAP_DISPATCH")
    if value["conversation_id"] is not None:
        identity(value["conversation_id"])
    identity(value["user_message_id"])
    parent = value["parent_message_id"]
    j.require(type(parent) is str and parent.strip() == parent and 0 < len(parent) <= 256
              and parent != value["user_message_id"], "BOOTSTRAP_PARENT")
    return value


def _read_dispatch(path, intent):
    row = u.read_sealed(path / "dispatch.json")
    j.require(set(row) == {"intent_sha256", "identity", "sha256"}
              and row["intent_sha256"] == intent["sha256"], "BOOTSTRAP_DISPATCH_CHANGED")
    value=_dispatch(row["identity"])
    _check_edge(intent,value)
    return value


def _check_edge(intent,dispatch):
    parent=intent.get("continuation")
    if parent is not None:
        j.require(type(parent) is dict and set(parent)=={"conversation_id","parent_message_id","response_sha256"}
                  and j.hex64(parent["response_sha256"]),"COGNITION_CONTINUATION_INVALID")
        identity(parent["conversation_id"]);identity(parent["parent_message_id"])
        j.require(dispatch["conversation_id"]==parent["conversation_id"]
                  and dispatch["parent_message_id"]==parent["parent_message_id"],"COGNITION_DISPATCH_EDGE")


def _current_parent(client,canonical,parent,*,excluded_user=None):
    payload=client._get_conversation_payload(parent["conversation_id"])
    anchor,_=u.latest_from_payload(payload,parent["conversation_id"],canonical)
    j.require(anchor==parent,"COGNITION_PARENT_CHANGED")
    if excluded_user is not None:
        identity(excluded_user)
        nodes=payload.get("mapping")
        j.require(type(nodes) is dict,"PROJECT_RECOVERY_INVALID_HISTORY")
        for node in nodes.values():
            j.require(type(node) is dict,"PROJECT_RECOVERY_INVALID_HISTORY")
            message=node.get("message")
            if message is not None:
                j.require(type(message) is dict,"PROJECT_RECOVERY_INVALID_HISTORY")
                j.require(message.get("id")!=excluded_user,"TASK_SUPERSEDED_DISPATCH_VISIBLE")


def _read_observed(path, intent, dispatch):
    row = u.read_sealed(path / "observed.json")
    j.require(set(row) == {"intent_sha256", "conversation_id", "user_message_id",
                          "assistant_message_id", "sha256"}
              and row["intent_sha256"] == intent["sha256"]
              and row["user_message_id"] == dispatch["user_message_id"]
              and dispatch["conversation_id"] in (None, row["conversation_id"]),
              "BOOTSTRAP_OBSERVED_CHANGED")
    for k in ("conversation_id", "user_message_id", "assistant_message_id"):
        identity(row[k])
    j.require(row["assistant_message_id"] != row["user_message_id"], "BOOTSTRAP_OBSERVED_CHANGED")
    return row


def _read_receipt(path, intent, job, lane):
    return _read_turn_receipt(path,intent,lambda text: text.strip()==_marker(job["request"],lane))


def _media_ack(path,intent):
    row=u.read_sealed(path/"media-prepared.json")
    j.require(set(row)=={"intent_sha256","dispatch_sha256","refs","sha256"}
              and row["intent_sha256"]==intent["sha256"]
              and row["dispatch_sha256"]==u.read_sealed(path/"dispatch.json")["sha256"],
              "MEDIA_PREPARED_CHANGED")
    nm.validate_refs(row["refs"],intent["media_manifest"])
    return row


def _read_turn_receipt(path,intent,accept):
    dispatch = _read_dispatch(path, intent)
    observed = _read_observed(path, intent, dispatch)
    row = u.read_sealed(path / "receipt.json")
    fields={"intent_sha256", "observed_sha256", "anchor", "text", "sha256"}
    if "media_manifest" in intent:
        fields.add("media_prepared_sha256")
        j.require(row.get("media_prepared_sha256")==_media_ack(path,intent)["sha256"],"MEDIA_RECEIPT_CHANGED")
    j.require(set(row) == fields
              and row["intent_sha256"] == intent["sha256"]
              and row["observed_sha256"] == observed["sha256"]
              and type(row["text"]) is str and accept(row["text"])
              and row["anchor"] == dict(conversation_id=observed["conversation_id"],
                                        parent_message_id=observed["assistant_message_id"],
                                        response_sha256=j.sha(row["text"])),
              "BOOTSTRAP_RECEIPT_CHANGED")
    return row


def _exists(path):
    return path.exists() or path.is_symlink()


def _canonical_turn_receipt(client, canonical, prompt, accept, path, intent, observed, *, recovery_payload=None):
    cid, uid, mid = (observed[k] for k in ("conversation_id", "user_message_id", "assistant_message_id"))
    payload = client._get_conversation_payload(cid) if recovery_payload is None else recovery_payload
    j.require(type(payload) is dict and all(payload.get(k) in (None,cid)
              for k in ("conversation_id","id")), "BOOTSTRAP_CONVERSATION_CHANGED")
    text = canonical(payload, conversation_id=cid, user_id=uid, message_id=mid)
    j.require(type(text) is str and accept(text), "BOOTSTRAP_READY_MISMATCH")
    # Confirm the actual user prompt and a fresh branch. CWA already checks
    # exact current assistant/user and finality. A new chat's structural root
    # may not expose the transient request parent as a message.
    nodes = payload["mapping"]
    current = payload["current_node"]
    seen, mids, users = set(), set(), []
    user_parent=None
    while current is not None:
        j.require(type(current) is str and current not in seen and current in nodes,
                  "BOOTSTRAP_BRANCH_CHANGED")
        seen.add(current)
        node = nodes[current]
        j.require(type(node) is dict, "BOOTSTRAP_BRANCH_CHANGED")
        msg = node.get("message")
        if msg is not None:
            j.require(type(msg) is dict and type(msg.get("id")) is str
                      and msg["id"] not in mids, "BOOTSTRAP_BRANCH_CHANGED")
            mids.add(msg["id"])
            if msg.get("author", {}).get("role") == "user":
                if not users:user_parent=node.get("parent")
                users.append(msg)
        current = node.get("parent")
    parent=intent.get("continuation")
    if parent is None:
        j.require(len(users) == 1 and users[0]["id"] == uid, "BOOTSTRAP_NOT_NEW_CHAT")
    else:
        j.require(len(users)>=2 and users[0]["id"]==uid and cid==parent["conversation_id"]
                  and type(user_parent) is str and user_parent in nodes
                  and nodes[user_parent].get("message",{}).get("id")==parent["parent_message_id"]
                  and nodes[user_parent].get("message",{}).get("author",{}).get("role")=="assistant",
                  "COGNITION_CANONICAL_EDGE")
        # Project the exact previously current branch, not the globally newest
        # assistant. The previous receipt must still be supported by history.
        previous,_=u.latest_from_payload(dict(payload,current_node=user_parent),cid,canonical)
        j.require(previous==parent,"COGNITION_PARENT_CHANGED")
    if "media_manifest" in intent:
        ack=_media_ack(path,intent)
        j.require(nm.project(users[0],prompt,intent["media_manifest"])==ack["refs"],"MEDIA_READBACK_CHANGED")
    else:
        j.require(users[0].get("content", {}).get("parts") == [prompt],
                  "BOOTSTRAP_PROMPT_CHANGED")
    anchor = dict(conversation_id=cid, parent_message_id=mid, response_sha256=j.sha(text))
    body=dict(intent_sha256=intent["sha256"], observed_sha256=observed["sha256"],
              anchor=anchor, text=text)
    if "media_manifest" in intent:body["media_prepared_sha256"]=ack["sha256"]
    row=u.seal(body)
    if recovery_payload is not None:
        # Commit the recovered observation only after all ordinary checks.
        rt.write_new(path / "observed.json", observed)
    if intent.get("observe_native_activity") is True:
        from . import native_activity
        native_activity.capture(path,intent,observed,nodes,payload["current_node"],uid)
    rt.write_new(path / "receipt.json", row)
    return _read_turn_receipt(path,intent,accept)


def bootstrap(root, lane, *, client_for=None, canonical=None):
    """Child: one exclusive new-chat send, or read-only known-ID recovery."""
    job = _load_job(root)
    intent = _intent(job,lane)
    path = r.safe_path(Path(root)/lane)
    j.require(u.read_sealed(path/"intent.json") == intent, "BOOTSTRAP_INTENT_CHANGED")
    return _fresh_turn(path,intent,job["settings"],_prompt(job,lane),
                       lambda text: len(text.encode("utf-8"))<=1024 and text.strip()==_marker(job["request"],lane),
                       client_for=client_for,canonical=canonical)


def _fresh_turn(path,intent,settings,prompt,accept,*,client_for=None,canonical=None,media=None,excluded_user=None):
    """Durable preparation turn, optionally continuing an exact saved parent."""
    j.require(intent.get("prompt_sha256")==j.sha(prompt),"BOOTSTRAP_PROMPT_CHANGED")
    parent=intent.get("continuation")
    j.require(excluded_user is None or parent is not None,"TASK_RETRY_REQUIRES_PARENT")
    guard={"excluded_user":excluded_user} if excluded_user is not None else {}
    expected=nm.manifest(media) if media is not None else None
    j.require(expected==intent.get("media_manifest"),"MEDIA_INTENT_CHANGED")
    with rt.owner(path):
        j.require(u.read_sealed(path/"intent.json")==intent,"BOOTSTRAP_INTENT_CHANGED")
        if _exists(path/"receipt.json"):
            return _read_turn_receipt(path,intent,accept)
        client_for = u.client_for if client_for is None else client_for
        if canonical is None:
            from chatgpt_web_adapter.response_integrity import canonical_turn_text as canonical
        if _exists(path/"claimed.json"):
            j.require(u.read_sealed(path/"claimed.json") == u.seal(
                dict(intent_sha256=intent["sha256"])), "BOOTSTRAP_CLAIM_CHANGED")
            j.require(_exists(path/"observed.json"), "BOOTSTRAP_OUTCOME_UNKNOWN")
            dispatch = _read_dispatch(path,intent)
            observed = _read_observed(path,intent,dispatch)
            return _canonical_turn_receipt(client_for(settings,timeout=30),canonical,
                                           prompt,accept,path,intent,observed)
        j.require(not any(_exists(path/k) for k in ("dispatch.json","observed.json","media-prepared.json")),
                  "BOOTSTRAP_CLAIM_MISSING")
        # Ordinary native development uses a full natural turn, not the JSON preparation profile.
        native = intent.get("native_chat") is True
        client = client_for(settings,timeout=600 if native else 120)
        if parent is not None:_current_parent(client,canonical,parent,**guard)
        rt.write_new(path/"claimed.json",u.seal(dict(intent_sha256=intent["sha256"])))
        prepared = False
        def on_dispatch(value):
            value = _dispatch(value)
            j.require(excluded_user is None or value["user_message_id"]!=excluded_user,
                      "TASK_RETRY_USER_ID_REUSED")
            _check_edge(intent,value)
            rt.write_new(path/"dispatch.json",u.seal(dict(intent_sha256=intent["sha256"],identity=value)))
        def on_event(event):
            nonlocal prepared
            if event.get("type") == "request_payload_prepared":
                j.require(not prepared,"BOOTSTRAP_DUPLICATE_PREPARE")
                dispatch=_read_dispatch(path,intent)
                if media is None:u.check_prepared(event,dispatch,prompt)
                else:
                    refs=nm.prepared(event,dispatch,prompt,expected)
                    rt.write_new(path/"media-prepared.json",u.seal(dict(intent_sha256=intent["sha256"],
                                 dispatch_sha256=u.read_sealed(path/"dispatch.json")["sha256"],refs=refs)))
                if parent is not None:_current_parent(client,canonical,parent,**guard)
                prepared = True
        conversation=None if parent is None else {k:parent[k] for k in ("conversation_id","parent_message_id")}
        response = client.send(prompt,model="gpt-6-2",temporary=False,conversation=conversation,
                               on_dispatch_identity=on_dispatch,on_event=on_event,
                               verify_final_text=native,reasoning_effort=None,
                               **({"reconcile_stalled_stream":True}
                                  if native and parent is not None and media is None else {}),
                               **({"media":media} if media is not None else {}))
        j.require(prepared,"BOOTSTRAP_PREPARE_MISSING")
        dispatch = _read_dispatch(path,intent)
        # Record returned identifiers BEFORE the independent canonical GET.
        # A failure before this point is ambiguous; there is no resend.
        row = u.seal(dict(intent_sha256=intent["sha256"],
                          conversation_id=response.conversation.conversation_id,
                          assistant_message_id=response.conversation.message_id,
                          user_message_id=response.submitted_user_message_id))
        for k in ("conversation_id","assistant_message_id","user_message_id"):
            identity(row[k])
        j.require(row["user_message_id"] == dispatch["user_message_id"]
                  and dispatch["conversation_id"] in (None,row["conversation_id"]),
                  "BOOTSTRAP_RESPONSE_CHANGED")
        rt.write_new(path/"observed.json",row)
        return _canonical_turn_receipt(client,canonical,prompt,accept,path,intent,
                                       _read_observed(path,intent,dispatch))


def prepare(registry, request, plan_path, *, api, latest, launch, progress=lambda _:None, expected_basis=None):
    """Prepare the existing canonical admission plan with generated anchors."""
    normalized = request_for_admission(request)
    settings,_ = a.native_settings(normalized)
    registry,pilots = r.base(registry)
    plan_path = Path(plan_path).absolute()
    j.require(r.safe_path(plan_path.parent)==plan_path.parent
              and not plan_path.is_relative_to(registry) and not plan_path.is_relative_to(pilots),
              "PREPARE_PLAN_LOCATION")
    with rt.owner(registry):
        j.require(not _exists(plan_path),"PREPARE_PLAN_EXISTS")
        progress("Checking project and independent verification basis...")
        profile,workflow = a.pin(normalized,api)
        basis_sha256 = j.digest(dict(profile=profile.manifest,workflow=workflow))
        j.require(expected_basis is None or expected_basis==basis_sha256,'DISCOVERY_BASIS_CHANGED')
        root = _root(registry,plan_path)
        _folder(root.parent)
        _folder(root)
        job = u.seal(dict(schema=SCHEMA,registry=str(registry),plan_path=str(plan_path),
                         request={k:v for k,v in normalized.items() if k!="chats"},
                         settings=settings,basis_sha256=basis_sha256))
        if _exists(root/"preparation.json"):
            j.require(_load_job(root)==job,"PREPARE_INTENT_CHANGED")
        else:
            rt.write_new(root/"preparation.json",job)
        chats,anchors = {},{}
        for lane in LANES:
            path = _folder(root/lane)
            intent = _intent(job,lane)
            if _exists(path/"intent.json"):
                j.require(u.read_sealed(path/"intent.json")==intent,"BOOTSTRAP_INTENT_CHANGED")
            else:
                rt.write_new(path/"intent.json",intent)
            if not _exists(path/"receipt.json"):
                j.require(not _exists(path/"claimed.json") or _exists(path/"observed.json"),
                          "BOOTSTRAP_OUTCOME_UNKNOWN")
                progress("Preparing "+lane+" conversation...")
                try:
                    launch(["bootstrap","--root",str(root),"--lane",lane],u.SEND_SECONDS)
                except Exception:
                    if _exists(path/"claimed.json") and not _exists(path/"observed.json"):
                        raise j.Blocked("BOOTSTRAP_OUTCOME_UNKNOWN") from None
                    raise
            receipt = _read_receipt(path,intent,job,lane)
            cid = receipt["anchor"]["conversation_id"]
            j.require(cid not in chats.values(),"BOOTSTRAP_CHAT_COLLISION")
            chats[lane] = cid
            anchors[lane] = receipt["anchor"]
            progress(lane.capitalize()+" ready.")
        request = dict(job["request"],chats=chats)
        plan = a.make_plan(registry,request,api=api,latest=latest)
        j.require(plan["scope"]["anchors"] == anchors
                  and j.digest(dict(profile=plan["profile"],workflow=plan["workflow"])) == basis_sha256,
                  "PREPARE_BASIS_OR_ANCHOR_CHANGED")
        rt.write_new(plan_path,plan)
        progress("Work plan prepared; execution not authorized.")
        return plan

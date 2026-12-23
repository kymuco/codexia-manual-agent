"""Foreground recovery and bounded same-chat follow-up before draft publication."""
from . import chat_provisioning as cp, cwa_transport as u, local_storage as rt
from . import program_authority as j

LIMIT = 2
PROGRESS_HINT = ("\nIf investigation is incomplete with no writes or blockers, end with "
                 "CODEXIA_PROGRESS: INCOMPLETE. For blockers end with CODEXIA_PROGRESS: BLOCKED. "
                 "For no useful work end with CODEXIA_PROGRESS: STOP.")


def guard_reads(client, progress):
    """At most one session renewal per client. Never replay send()."""
    read = client._get_conversation_payload
    refreshed = False

    def guarded(cid):
        nonlocal refreshed
        try:
            return read(cid)
        except Exception as exc:
            if getattr(exc, "status_code", None) != 401 or refreshed:
                raise
        refreshed = True
        progress("Chat read returned 401. Renewing this session in memory once.")
        try:
            client.refresh_auth(persist=False)
            return read(cid)
        except Exception:
            raise j.Blocked("PROJECT_SESSION_RECHECK_FAILED") from None

    client._get_conversation_payload = guarded
    return client


def _recovery_snapshot(data, intent, prompt, cid, uid):
    """Classify the current branch without assuming a dispatch was sent."""
    j.require(type(data) is dict and all(data.get(k) in (None,cid)
              for k in ("conversation_id","id")), "PROJECT_RECOVERY_CHAT_CHANGED")
    nodes, current = data.get("mapping"), data.get("current_node")
    j.require(type(nodes) is dict and type(current) is str and current in nodes,
              "PROJECT_RECOVERY_INVALID_HISTORY")
    node = nodes[current]
    j.require(type(node) is dict and type(node.get("message")) is dict,
              "PROJECT_RECOVERY_INVALID_HISTORY")
    msg = node["message"]
    mid = msg["id"]
    cp.identity(mid)
    parent = intent.get("continuation")
    if parent and mid == parent["parent_message_id"]:
        # The old head being current does not establish non-delivery.
        visible = any(type(n) is dict and type(n.get("message")) is dict
                      and n["message"].get("id") == uid for n in nodes.values())
        j.require(not visible,"PROJECT_RECOVERY_BRANCH_CHANGED")
        raise j.Blocked("PROJECT_RECOVERY_DISPATCH_NOT_VISIBLE")
    seen = set()
    while current is not None:
        j.require(type(current) is str and current not in seen and current in nodes,
                  "PROJECT_RECOVERY_INVALID_HISTORY")
        seen.add(current)
        node = nodes[current]
        j.require(type(node) is dict,"PROJECT_RECOVERY_INVALID_HISTORY")
        user = node.get("message") or {}
        j.require(type(user) is dict,"PROJECT_RECOVERY_INVALID_HISTORY")
        if user.get("author",{}).get("role") == "user":
            j.require(user.get("id") == uid,"PROJECT_RECOVERY_BRANCH_CHANGED")
            j.require(user.get("content",{}).get("parts") == [prompt],
                      "BOOTSTRAP_PROMPT_CHANGED")
            if parent:
                previous = nodes.get(node.get("parent"))
                j.require(type(previous) is dict and type(previous.get("message")) is dict
                          and previous["message"].get("id") == parent["parent_message_id"]
                          and previous["message"].get("author",{}).get("role") == "assistant",
                          "PROJECT_RECOVERY_BRANCH_CHANGED")
            return mid, msg
        current = node.get("parent")
    raise j.Blocked("PROJECT_RECOVERY_BRANCH_CHANGED")


def recover(turn, intent, settings, prompt, cid, factory, canonical, accept, *, detailed=False):
    """Read one exact dispatched user turn. Do not search recent chats."""
    cp.identity(cid)
    if canonical is None:
        from chatgpt_web_adapter.response_integrity import canonical_turn_text as canonical
    with rt.owner(turn):
        j.require(u.read_sealed(turn/"intent.json")==intent and
                  u.read_sealed(turn/"claimed.json")==u.seal(dict(intent_sha256=intent["sha256"])),
                  "BOOTSTRAP_CLAIM_CHANGED")
        dispatch = cp._read_dispatch(turn,intent)
        j.require(dispatch["conversation_id"] in (None,cid), "PROJECT_RECOVERY_CHAT_CHANGED")
        client = (factory or u.client_for)(settings,timeout=45)
        try:
            data = client._get_conversation_payload(cid)
        except j.Blocked:
            raise
        except Exception:
            if detailed:
                raise
            raise j.Blocked("PROJECT_RECOVERY_READ_FAILED") from None
        uid = dispatch["user_message_id"]
        if detailed:
            mid, message = _recovery_snapshot(data,intent,prompt,cid,uid)
        else:
            message = data["mapping"][data["current_node"]]["message"]
            mid = message["id"]
            cp.identity(mid)
        j.require(mid!=uid and message["author"]["role"]=="assistant",
                  "PROJECT_RECOVERY_NOT_FINAL")
        observed = u.seal(dict(intent_sha256=intent["sha256"], conversation_id=cid,
                               assistant_message_id=mid,user_message_id=uid))
        try:
            return cp._canonical_turn_receipt(client,canonical,prompt,accept,turn,intent,
                                              observed,recovery_payload=data)
        except j.Blocked:
            raise
        except Exception as exc:
            if (detailed and type(exc).__name__ == "CanonicalTurnError"
                    and getattr(exc,"reason",None) == "turn_not_completed_or_not_current"
                    and message.get("end_turn") is not True):
                raise j.Blocked("PROJECT_RECOVERY_NOT_FINAL") from None
            raise j.Blocked("PROJECT_RECOVERY_NOT_VERIFIED") from None


def unfinished(text, *, legacy=False):
    lower = text.lower()
    if any(word in lower for word in (
        "access denied", "permission denied", "approval required", "need approval",
        "requires approval", "awaiting approval", "blocked by", "branch created: yes",
        "i created", "i committed", "i pushed", "i opened a pr", "please confirm",
        "codexia_progress: blocked", "codexia_progress: stop"
    )):
        return False
    # Older deployed workers supplied a prose report instead of a progress tag.
    lines = text.strip().splitlines()
    if any(line.startswith("CODEXIA_PROGRESS:") for line in lines):
        return [line for line in lines if line.startswith("CODEXIA_PROGRESS:")] == [
            "CODEXIA_PROGRESS: INCOMPLETE"] and lines[-1]=="CODEXIA_PROGRESS: INCOMPLETE"
    return (legacy and "incomplete — no draft delivered" in lower and
            "i did not complete the source-level investigation" in lower and
            "no repository mutations" in lower and
            "there was no observed github access denial" in lower)


def path(root, number):
    return root / ("native-followup-%02d" % number)


def request(plan, prior, number):
    prompt = f"""Continue the same unfinished assignment in {plan['repository']}.
Keep the original direction, login, immutable base {plan['base_commit']}, restrictions
and sole authorized branch {plan['branch']}. Verify the original account and base
before proceeding. Inspect relevant source and tests, then implement a distinct
useful improvement with tests and one draft PR if justified. Do not duplicate
work. No merge, live effects or workflow changes. Respect all approval gates.
Report evidence. End with CODEXIA_PROGRESS: BLOCKED for a real blocker,
CODEXIA_PROGRESS: STOP for no justified work, or CODEXIA_PROGRESS: INCOMPLETE
only if productive investigation remains unfinished and no write has occurred.
Continuation {number} of {LIMIT}."""
    body = dict(schema="codexia.native-followup.v1",number=number,
                plan_sha256=plan["sha256"],prior_sha256=prior["sha256"],
                continuation=prior["anchor"],native_chat=True,prompt_sha256=j.sha(prompt))
    return prompt,body


def replay(root, count, receipt):
    from . import native_delegation as nd
    j.require(type(count) is int and 1<=count<=LIMIT+1,"PROJECT_TURN_COUNT")
    plan = nd._read(root/"plan.json")
    for number in range(1,count):
        _,body = request(plan,receipt,number)
        turn = path(root,number)
        j.require(nd._read(turn/"intent.json")==u.seal(body),"PROJECT_FOLLOWUP_CHANGED")
        receipt = cp._read_turn_receipt(turn,u.seal(body),nd._accept)
    return receipt


def advance(root,job,plan,report,result,read,approve,progress,factory,canonical,*,legacy=False):
    from . import native_delegation as nd
    for number in range(1,LIMIT+1):
        turn = path(root,number)
        claimed = cp._exists(turn/"claimed.json")
        if not claimed:
            if cp._exists(root/"draft-bound.json") or cp._exists(root/"ci-bound.json"):
                return report,result,number
            if (result.get("reason")!="branch_not_observed" or not result["main_unchanged"]
                    or not unfinished(report["text"],legacy=legacy and number==1)):
                return report,result,number
            progress("Verified unfinished investigation. Continuing the same chat "
                     f"({number}/{LIMIT}); original scope only.")
            approve()
            j.require(u.seal(nd._plan(job,plan["execution"]["actor"],read))==plan,
                      "NATIVE_BASE_CHANGED")
            result = nd.observe(plan,read)
            if result.get("reason")!="branch_not_observed" or not result["main_unchanged"]:
                return report,result,number
        prompt,body = request(plan,report,number)
        cp._folder(turn)
        intent = nd._save(turn/"intent.json",body)
        if claimed and not cp._exists(turn/"observed.json"):
            report = recover(turn,intent,job["settings"],prompt,report["anchor"]["conversation_id"],
                             factory,canonical,nd._accept)
        else:
            try:
                report = cp._fresh_turn(turn,intent,job["settings"],prompt,nd._accept,
                                        client_for=factory,canonical=canonical)
            except Exception:
                if cp._exists(turn/"claimed.json") and not cp._exists(turn/"receipt.json"):
                    raise j.Blocked("PROJECT_FOLLOWUP_UNKNOWN_NO_RESEND") from None
                raise
        result = nd.observe(plan,read)
    return report,result,LIMIT+1

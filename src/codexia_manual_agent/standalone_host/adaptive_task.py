"""Resumable Controller-owned loop with serial worker replacement and self work."""
from itertools import count

from . import adaptive_prompt as prompts, chat_provisioning as cp, cwa_transport as u
from . import continuous as loop, program_authority as j, local_storage as rt, tasks as t
from . import ci_observation as ci, native_activity, task_recovery


def route(text):
    body, _, last = text.strip().rpartition("\n")
    if "CODEXIA_ACTION:" not in body:
        for action in ("DELEGATE", "REPLACE", "SELF", "CI_CHECK", "DONE", "ACCEPT", "BLOCKED"):
            if last.strip() == "CODEXIA_ACTION: " + action and (body.strip() or action == "ACCEPT"):
                return action, body.strip() + "\n"
    return "REVIEW", text.strip() + "\n"


def reference(receipt):
    return {k: receipt[k] for k in ("anchor", "sha256")} if receipt else None


def run(root, job, recover, max_turns, review, *, retry_unseen=False):
    if cp._exists(root/"result.json"):
        j.require(not recover and not retry_unseen, "TASK_NO_PENDING_DISPATCH")
        return t.saved(root)
    j.require(not review or job["review"], "TASK_SUPERVISION_CHANGED")
    session = loop.Session(job, max_turns, recover)
    parents = {"controller": job["parent"], "worker": job.get("worker_parent")}
    used = {p["anchor"]["conversation_id"] for p in parents.values() if p}
    incoming = source = observation = activity = None
    role, answer, feedback = "controller", "", None
    seen = set()
    for n in count(1):
        parent = parents[role]
        prompt = prompts.message(job, role, incoming, source, t.GITHUB_MENTION,
                                  route, j.canonical, feedback, observation, activity)
        intent = loop.bind(job, n, role, prompt, parent, incoming and incoming["sha256"])
        del intent["sha256"]
        intent = u.seal(dict(intent,observe_native_activity=True))
        repaired, feedback = bool(feedback), None
        base = loop.checkpoint(root, n)
        original_intent, original_prompt = intent, prompt
        path, excluded = task_recovery.selected(base,intent)
        if path != base and not excluded:
            j.require(n==1 and role=="controller" and parent==job["parent"]
                      and parent and job.get("context"),"TASK_REANCHOR_NOT_INHERITED")
            path=cp._folder(path)
            prompt,intent=task_recovery.reanchor_request(prompt,intent)
            # Both inherited chats are retired; never send a stale assignment
            # into a Worker that has lost its corresponding Controller context.
            parent=parents["controller"]=parents["worker"]=None
        elif excluded:
            path=cp._folder(path)
            prompt,intent=task_recovery.retry_request(prompt,intent)
        fresh = not cp._exists(path/"receipt.json")
        allow_retry = fresh and retry_unseen
        if allow_retry:
            # The flag authorizes only the first interrupted turn encountered
            # by this invocation, never a later failure during new work.
            retry_unseen=False
            j.require(excluded is None and parent is not None
                      and cp._exists(path/"claimed.json") and cp._exists(path/"dispatch.json")
                      and not cp._exists(path/"observed.json"),"TASK_RETRY_REQUIRES_UNSEEN_DISPATCH")
        try:
            receipt = session.turn(path,prompt,intent,parent,f"{n} · {role.title()}",
                                   excluded_user=excluded)
        except task_recovery.Waiting as exc:
            return "WAITING",exc.message()
        except j.Blocked as exc:
            if (str(exc)=="COGNITION_PARENT_CHANGED" and n==1 and role=="controller"
                    and path==base and job.get("context") and parent==job["parent"]
                    and parent and not allow_retry and not session.recover
                    and not any(cp._exists(base/name) for name in
                                ("claimed.json","dispatch.json","observed.json","receipt.json"))):
                task_recovery.approve_reanchor(base,original_intent)
                path,_=task_recovery.selected(base,original_intent)
                path=cp._folder(path)
                prompt,intent=task_recovery.reanchor_request(original_prompt,original_intent)
                parent=parents["controller"]=parents["worker"]=None
                # The rejected inherited turn did not consume a native send.
                if session.remaining is not None:
                    session.remaining+=1
                print("Recovery · inherited chat changed before dispatch; fresh Controller",flush=True)
                try:
                    receipt=session.turn(path,prompt,intent,parent,f"{n} · Controller · reanchor")
                except task_recovery.Waiting as waiting:
                    return "WAITING",waiting.message()
            elif allow_retry and str(exc)=="PROJECT_RECOVERY_DISPATCH_NOT_VISIBLE":
                task_recovery.approve_retry(base,original_intent)
                path,excluded=task_recovery.selected(base,original_intent)
                path=cp._folder(path)
                prompt,intent=task_recovery.retry_request(original_prompt,original_intent)
                print("Recovery · original dispatch preserved; one operator-authorized new attempt",flush=True)
                try:
                    receipt=session.turn(path,prompt,intent,parent,f"{n} · {role.title()} · retry",
                                         excluded_user=excluded)
                except task_recovery.Waiting as waiting:
                    return "WAITING",waiting.message()
            else:
                raise
        if receipt is None:
            return "PAUSED", answer
        cid = receipt["anchor"]["conversation_id"]
        if parent:
            j.require(cid == parent["anchor"]["conversation_id"], "TASK_CHAT_CHANGED")
        else:
            j.require(cid not in used, "TASK_CHAT_NOT_FRESH")
        used.add(cid)
        other = "worker" if role == "controller" else "controller"
        if parents[other]:
            j.require(cid != parents[other]["anchor"]["conversation_id"],
                      "TASK_CONTROLLER_NOT_SEPARATE")
        parents[role] = receipt
        t.write_result(path, receipt["text"], "notes.md")
        answer = receipt["text"]
        activity = native_activity.read(path,receipt)
        if role == "worker":
            if fresh:
                print("Worker ·", t.display(answer[:240]), flush=True)
            incoming, source, role, observation = receipt, "worker", "controller", None
            continue
        action, answer = route(answer)
        if (action == "REVIEW" and not repaired and answer.strip() in (
                "CODEXIA_ACTION: DELEGATE", "CODEXIA_ACTION: REPLACE", "CODEXIA_ACTION: SELF")):
            # A bare continuation is unambiguous but not executable. Keep the
            # same Controller and one existing repair allowance; do not route it.
            feedback = (
                "Empty continuation not sent. Reconcile any previous tool effects "
                "before retrying uncertain writes. Supply a concrete next action, "
                "SCOPE and CHECK with one final routing line, or give a complete "
                "terminal report within the original human scope."
            )
            if fresh:
                print("Controller · ROUTING_REPAIR", flush=True)
            continue
        if action in ("DELEGATE", "REPLACE", "SELF"):
            if not prompts.focused.valid(answer):
                if not repaired:
                    feedback = "Assignment not sent. Supply a concrete action, SCOPE and CHECK."
                    continue
                action = "REVIEW"
            else:
                key = (action, j.sha(" ".join(answer.split())))
                if key in seen:
                    if not repaired:
                        feedback = ("Repeated assignment not sent. Choose a different outcome, "
                                    "SELF or REPLACE if appropriate, or report an actual blocker.")
                        continue
                    action = "STALLED"
                seen.add(key)
        if action == "ACCEPT":
            if incoming and source == "worker":
                action, answer = "DONE", incoming["text"]
            else:
                action, answer = "REVIEW", receipt["text"]
        if fresh:
            print("Controller ·", action,
                  t.display(answer[:200]) if action in ("DELEGATE","REPLACE","SELF") else "",
                  flush=True)
        if action == "CI_CHECK":
            checked = ci.saved_observation(path, job, receipt, answer)
            if source == "ci" and observation == checked:
                if repaired:
                    action = "STALLED"
                    answer = "Repeated CI observation produced no new evidence.\n" + answer
                else:
                    feedback = ("CI observation unchanged. Choose productive work, use available "
                                "waiting mechanisms or explain what evidence remains unavailable.")
            observation = checked
            if action == "CI_CHECK":
                incoming, source, role = receipt, "ci", "controller"
                continue
        if action in ("DELEGATE", "REPLACE", "SELF"):
            if action == "REPLACE":
                parents["worker"] = None
            incoming, source, observation = receipt, "self" if action == "SELF" else "assignment", None
            role = "controller" if action == "SELF" else "worker"
            continue
        j.require(not session.recover, "TASK_NO_PENDING_DISPATCH")
        t.write_result(root, answer)
        result = u.seal(dict(task=job["sha256"], status=action, turns=n,
                             receipt=receipt["sha256"], digest=j.sha(answer),
                             worker_parent=reference(parents["worker"])))
        rt.write_new(root/"result.json", result)
        return action, answer

"""Resumable Controller-owned loop with serial worker replacement and self work."""
from itertools import count

from . import adaptive_prompt as prompts, chat_provisioning as cp, cwa_transport as u
from . import continuous as loop, program_authority as j, local_storage as rt, tasks as t
from . import ci_observation as ci, native_activity


def route(text):
    body, _, last = text.strip().rpartition("\n")
    if "CODEXIA_ACTION:" not in body:
        for action in ("DELEGATE", "REPLACE", "SELF", "CI_CHECK", "DONE", "ACCEPT", "BLOCKED"):
            if last.strip() == "CODEXIA_ACTION: " + action and (body.strip() or action == "ACCEPT"):
                return action, body.strip() + "\n"
    return "REVIEW", text.strip() + "\n"


def reference(receipt):
    return {k: receipt[k] for k in ("anchor", "sha256")} if receipt else None


def run(root, job, recover, max_turns, review):
    if cp._exists(root/"result.json"):
        j.require(not recover, "TASK_NO_PENDING_DISPATCH")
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
        path = loop.checkpoint(root, n)
        fresh = not cp._exists(path/"receipt.json")
        receipt = session.turn(path, prompt, intent, parent, f"{n} · {role.title()}")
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

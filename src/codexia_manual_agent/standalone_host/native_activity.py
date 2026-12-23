"""Minimal observable metadata from the admitted conversation ancestry."""
import re
from . import cwa_transport as u, local_storage as rt, program_authority as j


def summarize(nodes,current,uid):
    count=directed=0
    model=effort=None
    saw_user=False
    while current is not None:
        node=nodes[current]
        msg=node.get("message") or {}
        if msg.get("id")==uid:
            saw_user=True
            break
        author=msg.get("author") or {}
        role=author.get("role")
        recipient=msg.get("recipient")
        if role in ("tool","function"):
            count+=1
        if role=="assistant":
            if isinstance(recipient,str) and recipient not in ("all",""):
                directed+=1
            metadata=msg.get("metadata")
            if isinstance(metadata,dict):
                value=metadata.get("model_slug")
                if model is None and isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}",value):
                    model=value
                value=metadata.get("reasoning_effort")
                if effort is None and value in ("none","min","low","standard","medium","extended","high","xhigh","max"):
                    effort=value
        current=node.get("parent")
    return dict(ancestry_only=True,user_boundary_found=saw_user,tool_role_messages=count,
                directed_assistant_messages=directed,reported_model_slug=model,
                reported_reasoning_effort=effort,
                limitation="Only canonical ancestry nodes; zero does not establish zero tool calls.")


def capture(path,intent,observed,nodes,current,uid):
    target=path/"native-activity.json"
    basis=dict(intent=intent["sha256"],observed=observed["sha256"])
    if target.exists() or target.is_symlink():
        row=u.read_sealed(target)
        j.require(all(row[k]==v for k,v in basis.items()),"TASK_NATIVE_ACTIVITY_CHANGED")
        return
    try:
        summary=summarize(nodes,current,uid)
    except (KeyError,TypeError,AttributeError):
        summary={"status":"unavailable","limitation":"Conversation metadata could not be interpreted."}
    rt.write_new(target,u.seal(dict(basis,summary=summary)))


def read(path,receipt):
    target=path/"native-activity.json"
    if not target.exists() and not target.is_symlink():
        return None
    row=u.read_sealed(target)
    j.require(row["intent"]==receipt["intent_sha256"] and row["observed"]==receipt["observed_sha256"],
              "TASK_NATIVE_ACTIVITY_CHANGED")
    return row["summary"]

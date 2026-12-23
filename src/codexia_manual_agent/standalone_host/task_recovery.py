"""Retry only pre-dispatch transport failures; recover known dispatched turns by read."""
import time

from . import chat_provisioning as cp, cwa_transport as u, local_storage as rt
from . import native_watch as watch, program_authority as j


def diagnose(path,exc):
    row={"error":type(exc).__name__[:64],"claimed":cp._exists(path/"claimed.json"),
         "dispatch":cp._exists(path/"dispatch.json"),"observed":cp._exists(path/"observed.json")}
    status=getattr(exc,"status_code",None)
    if type(status) is int and 100<=status<=599:
        row["http_status"]=status
    stage=getattr(exc,"request_stage",None)
    # Keep only known stage identifiers. Never log exception text, headers or bodies.
    if stage in ("chat_requirements","conversation_stream","conversation_prepare",
                 "conversation_fetch","conversation_list","create_conversation"):
        row["stage"]=stage
    print("Transport ·",row,flush=True)
    # Append a sequential sealed observation; no secret-bearing tracebacks.
    for n in range(1,10001):
        dest=path/f"transport-{n}.json"
        if not cp._exists(dest):
            rt.write_new(dest,u.seal(row))
            break


def retry_delay(exc,attempt):
    status=getattr(exc,"status_code",None)
    if status==429:
        value=getattr(exc,"retry_after",None)
        # Honour only explicit, usable delay metadata; don't guess at reset time.
        if type(value) in (int,float) and 0<value<=120:
            return value
        return None
    if status in (408,500,502,503,504):
        return (2,5)[attempt]
    if status is None and (isinstance(exc,(TimeoutError,ConnectionError))
            or type(exc).__name__ in ("RequestError","ConversationTimeoutError")):
        return (2,5)[attempt]
    return None


def fresh(path,operation):
    for attempt in range(3):
        try:
            return operation()
        except Exception as exc:
            diagnose(path,exc)
            # Claim is written before send. A claimed turn may have effects.
            if cp._exists(path/"claimed.json") or attempt==2:
                raise
            delay=retry_delay(exc,attempt)
            if delay is None:
                raise
            print(f"Transport · pre-dispatch retry in {delay}s",flush=True)
            time.sleep(delay)


def recover(path,intent,settings,prompt,cid,factory,canonical,accept):
    for attempt in range(3):
        try:
            return watch.recover(path,intent,settings,prompt,cid,factory,canonical,accept)
        except j.Blocked as exc:
            # Only observe the exact known dispatch. No repeated send, and no
            # speculative recovery when canonical evidence disagrees.
            if str(exc)!="PROJECT_RECOVERY_NOT_FINAL" or attempt==2:
                raise
            print("Transport · waiting for known conversation reply",flush=True)
            time.sleep((2,5)[attempt])

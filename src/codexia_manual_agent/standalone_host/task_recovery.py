"""Retry only pre-dispatch transport failures; recover known dispatched turns by read."""
import time

from . import chat_provisioning as cp, cwa_transport as u, local_storage as rt
from . import native_watch as watch, program_authority as j


def diagnose(path,exc):
    row={"error":type(exc).__name__[:64],"claimed":cp._exists(path/"claimed.json"),
         "dispatch":cp._exists(path/"dispatch.json"),"observed":cp._exists(path/"observed.json")}
    if isinstance(exc,j.Blocked) and str(exc) in (
            "PROJECT_RECOVERY_NOT_FINAL","PROJECT_RECOVERY_DISPATCH_NOT_VISIBLE",
            "PROJECT_RECOVERY_BRANCH_CHANGED","PROJECT_RECOVERY_INVALID_HISTORY",
            "PROJECT_RECOVERY_NOT_VERIFIED","PROJECT_RECOVERY_CHAT_CHANGED",
            "BOOTSTRAP_PROMPT_CHANGED"):
        row["reason"]=str(exc)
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
    if getattr(exc,"request_stage",None)=="canonical_final_text":
        return None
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


def read_failure(exc):
    status=getattr(exc,"status_code",None)
    if status==429:
        return j.Blocked("TASK_RECOVERY_RATE_LIMITED_NO_RESEND")
    if status in (401,403):
        return j.Blocked("TASK_RECOVERY_AUTH_REQUIRED_NO_RESEND")
    return j.Blocked("PROJECT_RECOVERY_READ_FAILED")


def fresh(path,operation,*,read_only=False):
    if read_only:
        j.require(cp._exists(path/"claimed.json") and cp._exists(path/"observed.json"),
                  "TASK_READ_ONLY_REQUIRES_OBSERVED")
    for attempt in range(3):
        try:
            return operation()
        except Exception as exc:
            diagnose(path,exc)
            # Claim is written before send. A claimed turn may have effects.
            if (cp._exists(path/"claimed.json") and not read_only) or attempt==2:
                raise
            delay=retry_delay(exc,attempt)
            if delay is None:
                raise
            print(f"Transport · {'read-only' if read_only else 'pre-dispatch'} retry in {delay}s",flush=True)
            time.sleep(delay)


def recover(path,intent,settings,prompt,cid,factory,canonical,accept):
    for attempt in range(3):
        try:
            return watch.recover(path,intent,settings,prompt,cid,factory,canonical,accept,
                                 detailed=True)
        except j.Blocked as exc:
            # Only poll an exact known user turn whose reply is not final.
            diagnose(path,exc)
            if str(exc)!="PROJECT_RECOVERY_NOT_FINAL" or attempt==2:
                raise
            delay=(2,5)[attempt]
            print("Transport · waiting for known conversation reply",flush=True)
        except Exception as exc:
            diagnose(path,exc)
            delay=retry_delay(exc,attempt) if attempt<2 else None
            if delay is None:
                raise read_failure(exc) from None
            print(f"Transport · read-only recovery retry in {delay}s",flush=True)
        time.sleep(delay)

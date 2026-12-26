"""Retry only pre-dispatch transport failures; recover known dispatched turns by read."""
import math
import time

from . import chat_provisioning as cp, cwa_transport as u, local_storage as rt
from . import native_watch as watch, program_authority as j


class Waiting(Exception):
    """Resumable read-only wait, not a completed task or send permission."""

    def __init__(self,row):
        self.row=row
        super().__init__(row["reason"])

    def message(self):
        text=("Последняя подтверждённая проверка нашла точное поручение без завершённого ответа."
              if self.row["provider_state"]=="user_visible" else
              "Доставка поручения не подтверждена канонической историей; повторной отправки не будет.")
        if self.row["reason"]=="rate_limited":
            text+=" HTTP 429. "
            until=self.row["retry_not_before"]
            text+=("Чтение не ранее "+time.strftime("%Y-%m-%d %H:%M:%S UTC",time.gmtime(until))+"."
                   if until is not None else "Дождись восстановления доступа перед возобновлением.")
        return text


def diagnostics(path):
    return sorted(path.glob("transport-*.json"),key=lambda p:int(p.stem.split("-")[-1]))


def provider_seen(path):
    return any(u.read_sealed(p).get("reason")=="PROJECT_RECOVERY_NOT_FINAL"
               for p in diagnostics(path))


def retry_not_before(exc):
    value=getattr(exc,"retry_after",None)
    if type(value) in (int,float) and value>0:
        try:
            until=time.time()+value
            if math.isfinite(until) and until<=253402300799:
                return until
        except OverflowError:
            pass
    return None


def active_wait(path):
    if cp._exists(path/"receipt.json"):
        return None
    rows=diagnostics(path)
    if not rows:
        return None
    row=u.read_sealed(rows[-1])
    wait=row.get("waiting")
    if wait is not None:
        intent=u.read_sealed(path/"intent.json")
        cp._read_dispatch(path,intent)
        j.require(wait["intent"]==intent["sha256"]
                  and wait["dispatch"]==u.read_sealed(path/"dispatch.json")["sha256"],
                  "TASK_WAIT_CHANGED")
    return wait


def check_cooldown(path):
    j.require(len(diagnostics(path))<10000,"TASK_TRANSPORT_JOURNAL_FULL")
    wait=active_wait(path)
    if wait is not None and wait["retry_not_before"] is not None:
        if time.time()<wait["retry_not_before"]:
            raise Waiting(wait)


def foreground_delay(row):
    # Only explicit provider delay metadata or a visible pending user turn
    # warrants another autonomous read. An unknown cooldown never does.
    if row["reason"]=="rate_limited":
        until=row["retry_not_before"]
        return None if until is None else max(15,until-time.time())
    if row["reason"]=="reply_pending" and row["provider_state"]=="user_visible":
        return 15
    return None


def wait_now(path):
    wait=active_wait(path)
    j.require(wait is not None,"TASK_WAIT_MISSING")
    raise Waiting(wait)


def diagnose(path,exc):
    row={"error":type(exc).__name__[:64],"claimed":cp._exists(path/"claimed.json"),
         "dispatch":cp._exists(path/"dispatch.json"),"observed":cp._exists(path/"observed.json")}
    if isinstance(exc,j.Blocked) and str(exc) in (
            "COGNITION_PARENT_CHANGED","PROJECT_RECOVERY_NOT_FINAL","PROJECT_RECOVERY_DISPATCH_NOT_VISIBLE",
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
    if row["claimed"] and row["dispatch"] and (status==429 or
            row.get("reason")=="PROJECT_RECOVERY_NOT_FINAL"):
        intent=u.read_sealed(path/"intent.json")
        cp._read_dispatch(path,intent)
        visible=row.get("reason")=="PROJECT_RECOVERY_NOT_FINAL" or provider_seen(path)
        row["waiting"]=dict(reason="rate_limited" if status==429 else "reply_pending",
                            provider_state="user_visible" if visible else
                                "response_ids_recorded" if row["observed"] else "outcome_unknown",
                            retry_not_before=retry_not_before(exc) if status==429 else None,
                            intent=intent["sha256"],
                            dispatch=u.read_sealed(path/"dispatch.json")["sha256"])
    print("Transport ·",row,flush=True)
    # Append a sequential sealed observation; no secret-bearing tracebacks.
    for n in range(1,10001):
        dest=path/f"transport-{n}.json"
        if not cp._exists(dest):
            rt.write_new(dest,u.seal(row))
            return
    raise j.Blocked("TASK_TRANSPORT_JOURNAL_FULL")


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
            if cp._exists(path/"claimed.json") and not read_only:
                raise
            delay=retry_delay(exc,attempt) if attempt<2 else None
            if delay is None:
                if read_only and getattr(exc,"status_code",None)==429:
                    wait_now(path)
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
            if str(exc)!="PROJECT_RECOVERY_NOT_FINAL":
                raise
            if attempt==2:
                wait_now(path)
            delay=(2,5)[attempt]
            print("Transport · waiting for known conversation reply",flush=True)
        except Exception as exc:
            diagnose(path,exc)
            delay=retry_delay(exc,attempt) if attempt<2 else None
            if delay is None:
                if getattr(exc,"status_code",None)==429:
                    wait_now(path)
                raise read_failure(exc) from None
            print(f"Transport · read-only recovery retry in {delay}s",flush=True)
        time.sleep(delay)


# The original turn is immutable. An operator may authorize at most one new
# attempt after a fresh read found the exact dispatch absent. This is not proof
# of non-delivery. The new attempt has its own intent, claim and user identity.
RETRY_SUFFIX = ("\n\nOperator-approved recovery from the last verified conversation state. "
                "A prior attempt was not found in the visible history; its effects are uncertain. "
                "Before any external change, independently recheck the current authorized target "
                "and existing effects. Do not repeat completed work or widen the human scope.")


def _retry_record(path,intent):
    j.require("continuation" in intent and u.read_sealed(path/"intent.json")==intent,
              "TASK_RETRY_INTENT_CHANGED")
    j.require(u.read_sealed(path/"claimed.json")==u.seal(dict(intent_sha256=intent["sha256"]))
              and not cp._exists(path/"observed.json") and not cp._exists(path/"receipt.json"),
              "TASK_RETRY_NOT_UNOBSERVED")
    dispatch=cp._read_dispatch(path,intent)
    rows=diagnostics(path)
    j.require(bool(rows),"TASK_RETRY_MISSING_OBSERVATION")
    j.require(not provider_seen(path),"TASK_RETRY_PREVIOUSLY_VISIBLE")
    observation=u.read_sealed(rows[-1])
    j.require(observation.get("reason")=="PROJECT_RECOVERY_DISPATCH_NOT_VISIBLE"
              and observation.get("claimed") is True and observation.get("dispatch") is True
              and observation.get("observed") is False,"TASK_RETRY_MISSING_OBSERVATION")
    return u.seal(dict(schema="codexia.unseen-retry.v1",intent=intent["sha256"],
                       dispatch=u.read_sealed(path/"dispatch.json")["sha256"],
                       observation=observation["sha256"],
                       old_user_message_id=dispatch["user_message_id"],
                       authorization="operator_retry_unseen"))


def approve_retry(path,intent):
    j.require(not cp._exists(path/"retry-authorized.json") and not cp._exists(path/"retry"),
              "TASK_RETRY_ALREADY_AUTHORIZED")
    rt.write_new(path/"retry-authorized.json",_retry_record(path,intent))


# A changed inherited parent is recoverable only before any send was claimed.
# Keep the original intent and exact negative observation; never reuse the old
# chat or reclassify an unknown dispatched turn as a new task.
REANCHOR_SUFFIX = ("\n\nThe inherited Controller chat changed before this task dispatched a turn. "
                   "Continue from the sealed previous human goal and local report, not from the "
                   "changed remote chat. Reconcile the authorized target and existing effects "
                   "before writing; preserve all human restrictions. If required historical "
                   "authority is unclear, stop before writing rather than infer permission. "
                   "A repository explicitly named in an inherited human goal may be used for "
                   "read-only CI_CHECK if the current goal does not name a different repository.")


def _reanchor_record(path,intent):
    j.require(intent.get("number")==1 and intent.get("role")=="controller"
              and "continuation" in intent and u.read_sealed(path/"intent.json")==intent,
              "TASK_REANCHOR_INTENT_CHANGED")
    j.require(not any(cp._exists(path/name) for name in
                      ("claimed.json","dispatch.json","observed.json","receipt.json",
                       "media-prepared.json","retry-authorized.json","retry")),
              "TASK_REANCHOR_ALREADY_CLAIMED")
    rows=diagnostics(path)
    j.require(bool(rows),"TASK_REANCHOR_MISSING_OBSERVATION")
    row=u.read_sealed(rows[-1])
    j.require(row.get("reason")=="COGNITION_PARENT_CHANGED"
              and all(row.get(k) is False for k in ("claimed","dispatch","observed")),
              "TASK_REANCHOR_MISSING_OBSERVATION")
    return u.seal(dict(schema="codexia.pre-dispatch-reanchor.v1",intent=intent["sha256"],
                       observation=row["sha256"]))


def approve_reanchor(path,intent):
    j.require(not cp._exists(path/"reanchor-authorized.json") and not cp._exists(path/"reanchor"),
              "TASK_REANCHOR_ALREADY_AUTHORIZED")
    rt.write_new(path/"reanchor-authorized.json",_reanchor_record(path,intent))


def reanchor_request(prompt,intent):
    from .adaptive_prompt import BRANCH_PREFLIGHT
    prompt+=REANCHOR_SUFFIX
    if BRANCH_PREFLIGHT not in prompt:
        prompt+=BRANCH_PREFLIGHT
    body={k:v for k,v in intent.items() if k not in ("sha256","continuation","prior_sha256")}
    body["prompt_sha256"]=j.sha(prompt)
    return prompt,u.seal(body)


def selected(path,intent=None):
    reanchor=path/"reanchor-authorized.json"
    if cp._exists(reanchor):
        intent=u.read_sealed(path/"intent.json") if intent is None else intent
        j.require(u.read_sealed(reanchor)==_reanchor_record(path,intent),
                  "TASK_REANCHOR_AUTHORIZATION_CHANGED")
        return path/"reanchor",None
    j.require(not cp._exists(path/"reanchor"),"TASK_REANCHOR_NOT_AUTHORIZED")
    marker=path/"retry-authorized.json"
    if not cp._exists(marker):
        j.require(not cp._exists(path/"retry"),"TASK_RETRY_NOT_AUTHORIZED")
        return path,None
    intent=u.read_sealed(path/"intent.json") if intent is None else intent
    row=u.read_sealed(marker)
    j.require(row==_retry_record(path,intent),"TASK_RETRY_AUTHORIZATION_CHANGED")
    return path/"retry",row["old_user_message_id"]


def retry_request(prompt,intent):
    prompt+=RETRY_SUFFIX
    body={k:v for k,v in intent.items() if k!="sha256"}
    body["prompt_sha256"]=j.sha(prompt)
    return prompt,u.seal(body)

"""Owner acceptance of an exact native result through canonical Gen2 admission.

This workflow starts at acceptance, not retrospectively at development.
It establishes owner-attested satisfaction of this Work's objective only.
It never establishes independent behavioral truth or standing project authority.
"""
from datetime import UTC,datetime
from types import SimpleNamespace

from codexia_manual_agent.completion_core import (
    CompletionAdmissionService, CompletionClaim, CompletionCriterionResult,
    WorkCompletion, WorkCompletionAdmissionService, project_work_completion,
    project_admitted_completion_claims,
)
from codexia_manual_agent.evidence_core import EvidenceAdmission
from codexia_manual_agent.pack_core import PackAdmission, PackBinding, PackMemberBinding, PackMemberKind, PackWorkflowBinding
from codexia_manual_agent.work_core import WorkSnapshot, WorkState
from codexia_manual_agent.workflow_core import WorkflowAdmission, WorkflowBinding, WorkflowRun, WorkflowRunSnapshot, WorkflowRunState
from codexia_manual_agent.standalone_host import (
    native_delegation as nd, native_feedback as nf, native_work as nw,
    project_cognition as pc, chat_provisioning as cp, product_registry as r,
    local_storage as rt, cwa_transport as u, program_authority as j,
)

SCHEMA="codexia.native-owner-acceptance.v1"
FILENAME="completion-acceptance.json"
PROVIDER="codexia:native-owner-acceptance@1.0.0"
DELIVERY_SCHEMA="codexia.native-draft-delivery.v1"
DELIVERY_PROVIDER="codexia:native-draft-delivery@1.0.0"


def frozen(root):
    return cp._exists(root/FILENAME)


def _eligible(source):
    judgment=source["latest_judgment"]
    j.require(source["previous"]["state"]=="draft_ci_passed" and
              ((judgment is not None and judgment["decision"]=="review" and
                judgment["head"]==source["publication"]["head"]) or source["review"] is not None),
              "NATIVE_ACCEPTANCE_REVIEW_REQUIRED")
    j.require(not source["pending"] and not source["unfinished"],"NATIVE_ACCEPTANCE_PENDING")
    from codexia_manual_agent.standalone_host import native_research as ns,native_verification as nv
    for slot in range(source["completed_rounds"]+1):
        j.require(not cp._exists(ns.folder(source["root"],slot)/"turn"/"intent.json")
                  or cp._exists(ns.result_path(source["root"],slot)),"NATIVE_ACCEPTANCE_PENDING_RESEARCH")
        j.require(not cp._exists(nv.folder(source["root"],slot)/"intent.json")
                  or cp._exists(nv.result_path(source["root"],slot)),"NATIVE_ACCEPTANCE_PENDING_VERIFICATION")


def _delivery_reason(source):
    from codexia_manual_agent.standalone_host.native_successor import DELIVERY_POLICY
    origin=source["origin"]
    j.require(origin is not None and origin.get("delivery_policy")==DELIVERY_POLICY
              and source["job"]["identity"]["goal"].startswith("Deliver a reviewable isolated draft"),
              "NATIVE_DELIVERY_POLICY_REQUIRED")
    judgment=source["latest_judgment"]
    j.require(judgment is not None and judgment["decision"]=="review"
              and judgment["head"]==source["publication"]["head"],"NATIVE_DELIVERY_REVIEW_REQUIRED")
    return judgment["reason"].strip()


def _body(source,reason,created_at,*,delivery=False):
    nd.p.text(reason,1600)
    j.require(reason==reason.strip(),"NATIVE_ACCEPTANCE_REASON")
    stamp=datetime.fromisoformat(created_at)
    j.require(stamp.tzinfo is not None and stamp.isoformat()==created_at,"NATIVE_ACCEPTANCE_TIME")
    result=dict(schema=SCHEMA,job_sha256=source["job"]["sha256"],
                receipt_sha256=source["receipt"]["sha256"],
                observation=nf._snapshot(source["previous"]),slot=source["completed_rounds"],
                evidence_sha256=j.digest([ref.to_dict() for ref in source["refs"]]),
                reason=reason,created_at=created_at,decision="ACCEPT WORK")
    if delivery:
        j.require(reason==_delivery_reason(source),"NATIVE_DELIVERY_REASON")
        result.update(schema=DELIVERY_SCHEMA,decision="DRAFT DELIVERED",origin_sha256=source["origin"]["sha256"])
    return result


def read_acceptance(source):
    if not frozen(source["root"]):return None
    _eligible(source)
    row=nd._read(source["root"]/FILENAME)
    j.require(row==u.seal(_body(source,row["reason"],row["created_at"],
                               delivery=row["schema"]==DELIVERY_SCHEMA)),"NATIVE_ACCEPTANCE_CHANGED")
    return row


def _bindings(accepted):
    delivery=accepted["schema"]==DELIVERY_SCHEMA
    name="codexia:native-draft-delivery" if delivery else "codexia:native-owner-acceptance"
    schema=DELIVERY_SCHEMA if delivery else SCHEMA
    criterion=":exact-current-reviewable-draft" if delivery else ":exact-current-owner-attestation"
    binding=WorkflowBinding.create(workflow_id=name,version="1.0.0",
                                  definition_digest=j.sha(schema+criterion))
    pack=PackBinding.create(pack_id=name,version="1.0.0",
                           definition_digest=j.sha(schema+":pack"),
                           members=(PackMemberBinding.create(kind=PackMemberKind.WORKFLOW,
                               semantic_id=binding.workflow_id,version=binding.version,
                               binding_digest=binding.binding_digest),))
    return binding,pack


def _checkpoint(snapshot,events,count):
    return WorkSnapshot(work=snapshot.work,state=WorkState.ACTIVE,revision=count,
                        last_event_digest=events[count-1].event_digest if count else None,
                        terminal_event_id=None)


def _run(snapshot,accepted):
    binding,_=_bindings(accepted)
    return WorkflowRun.create(snapshot=snapshot,binding=binding,
                             workflow_run_id=nw._id(dict(acceptance=accepted["sha256"],kind="workflow")),
                             created_at=accepted["created_at"])


def _pin(snapshot,workflow,accepted):
    _,pack=_bindings(accepted)
    return PackWorkflowBinding.create(workflow=workflow,snapshot=snapshot,pack=pack,
                                      binding_id=nw._id(dict(acceptance=accepted["sha256"],kind="pack")),
                                      created_at=accepted["created_at"])


def _claim(snapshot,workflow,pin,source):
    accepted=source["acceptance"]
    return CompletionClaim.create(snapshot=snapshot,workflow=workflow,pack_binding=pin,
                                  summary=accepted["reason"],evidence_refs=source["refs"],
                                  claim_id=nw._id(dict(acceptance=accepted["sha256"],kind="claim")),
                                  created_at=accepted["created_at"])


def _completion(snapshot,claim,event,accepted):
    return WorkCompletion.create(snapshot=snapshot,claim=claim,claim_admission_event=event,
                                 completion_id=nw._id(dict(acceptance=accepted["sha256"],kind="completion")),
                                 created_at=accepted["created_at"])


def validate_suffix(snapshot,events,refs,source):
    """Validate exact allowed canonical suffix, including every crash prefix."""
    count=len(refs)
    suffix=events[count:]
    accepted=source["acceptance"]
    if not suffix:
        j.require(snapshot.state is WorkState.ACTIVE,"NATIVE_COMPLETION_STATE")
        return None
    j.require(accepted is not None and refs==source["refs"] and 1<=len(suffix)<=4,
              "NATIVE_COMPLETION_HISTORY")
    run=_run(_checkpoint(snapshot,events,count),accepted)
    j.require(suffix[0]==run.to_start_event(),"NATIVE_COMPLETION_WORKFLOW")
    workflow=WorkflowRunSnapshot(run=run,state=WorkflowRunState.ACTIVE,terminal_event_id=None)
    if len(suffix)>=2:
        pin=_pin(_checkpoint(snapshot,events,count+1),workflow,accepted)
        j.require(suffix[1]==pin.to_event(),"NATIVE_COMPLETION_PACK")
    if len(suffix)>=3:
        claim=_claim(_checkpoint(snapshot,events,count+2),workflow,pin,source)
        j.require(project_admitted_completion_claims(events)==(claim,) and
                  suffix[2].kind=="completion.claim-admitted","NATIVE_COMPLETION_CLAIM")
    if len(suffix)==4:
        complete=_completion(_checkpoint(snapshot,events,count+3),claim,suffix[2],accepted)
        j.require(suffix[3]==complete.to_event() and project_work_completion(events)==complete and
                  snapshot.state is WorkState.COMPLETED and snapshot.terminal_event_id==complete.completion_id,
                  "NATIVE_COMPLETION_TERMINAL")
        return complete
    j.require(snapshot.state is WorkState.ACTIVE,"NATIVE_COMPLETION_STATE")
    return None


class _Criterion:
    def __init__(self,claim,binding,provider):
        self.claim=claim
        self.binding=binding
        self.provider=provider
    def evaluate(self,context):
        ok=context.claim==self.claim and not context.capabilities
        reason=("Exact delegated reviewable-draft delivery." if self.provider==DELIVERY_PROVIDER else "Exact owner-attested result acceptance.")
        return CompletionCriterionResult(accepted=ok,reason=reason if ok
                                         else "Acceptance claim or capability context differs.")


class _Resolver:
    def __init__(self,claim,binding,pack,provider):
        self.claim=claim
        self.binding=binding
        self.pack=pack
        self.provider=provider
    def resolve(self,*,provider_ref,workflow,pack_binding):
        j.require(provider_ref==self.provider and workflow.run.binding==self.binding and pack_binding.pack==self.pack,
                  "NATIVE_COMPLETION_PROVIDER")
        return SimpleNamespace(workflow_binding=self.binding,pack_binding_digest=self.pack.binding_digest,
                               criterion=_Criterion(self.claim,self.binding,self.provider))


def _finish(store,snapshot,source):
    wid=snapshot.work.work_id
    _,refs=nw._projection(store,snapshot,source)
    if snapshot.state is WorkState.COMPLETED:return
    for ref in source["refs"][len(refs):]:
        EvidenceAdmission(store).record(store.snapshot(wid),ref)
    events=store.events(wid);snapshot=store.snapshot(wid)
    count=len(source["refs"]); accepted=source["acceptance"]
    run=_run(_checkpoint(snapshot,events,count),accepted)
    workflow=WorkflowAdmission(store).admit_start(run)
    events=store.events(wid);snapshot=store.snapshot(wid)
    pin=_pin(_checkpoint(snapshot,events,count+1),workflow,accepted)
    PackAdmission(store).admit_workflow_binding(pin)
    events=store.events(wid);snapshot=store.snapshot(wid)
    claim=_claim(_checkpoint(snapshot,events,count+2),workflow,pin,source)
    binding,pack=_bindings(accepted)
    provider=DELIVERY_PROVIDER if accepted["schema"]==DELIVERY_SCHEMA else PROVIDER
    CompletionAdmissionService(store=store,resolver=_Resolver(claim,binding,pack,provider)).admit(claim,provider_ref=provider)
    events=store.events(wid);snapshot=store.snapshot(wid)
    complete=_completion(snapshot,claim,events[-1],accepted)
    WorkCompletionAdmissionService(store).admit(complete)


def accept_result(registry,wid,head,reason,*,approve,progress=lambda _:None,read=None,delivery=False):
    """Record an explicit owner decision, no chat dispatch, merge or remote write."""
    view=r.status(registry,wid)
    j.require(view["kind"]==nw.KIND,"NATIVE_ACCEPTANCE_KIND")
    j.require(head==view["publication"]["head"],"NATIVE_ACCEPTANCE_HEAD")
    nd.p.text(reason,1600)
    registry,_=r.base(registry)
    root=r.safe_path(view["activity"]);job=nd._read(root/"job.json")
    pilot=r.safe_path(r.entry(registry,wid)["root"])
    with rt.owner(r.safe_path(pc.location(job))):
        with rt.owner(pilot):
            _,_,source,snapshot=nw._validated(pilot)
            j.require(source["publication"]["head"]==head,"NATIVE_ACCEPTANCE_HEAD")
            if delivery:
                j.require(reason==_delivery_reason(source),"NATIVE_DELIVERY_REASON")
                if source["acceptance"] is None:
                    from codexia_manual_agent.standalone_host import native_successor as ns
                    ns.validate_origin(registry,job,r.safe_path(pc.location(job)),source["origin"])
            if source["acceptance"] is None:
                j.require(source["current"],"NATIVE_ACCEPTANCE_NOT_CURRENT")
                _eligible(source)
                store=rt.RuntimeStore(pilot/"work.sqlite3",existing=True)
                _,refs=nw._projection(store,snapshot,source)
                j.require(refs==source["refs"],"NATIVE_ACCEPTANCE_EVIDENCE_PENDING")
                plan=nd._read(root/"plan.json")
                read=nd.GhRead(plan["repository"],plan["branch"]) if read is None else read
                fresh=nf._current(plan,read,source["previous"])
                j.require(nf._snapshot(fresh)==nf._snapshot(source["previous"]),"NATIVE_ACCEPTANCE_STALE")
                body=_body(source,reason,datetime.now(UTC).isoformat(),delivery=delivery)
                progress("Record delivery of the exact reviewable draft under the previously selected criterion; not product acceptance." if delivery else "Accept this exact draft as satisfying this Work objective only. This does not merge, independently verify behavior, or authorize more work.")
                progress(j.canonical(dict(objective=job["identity"]["goal"],publication=source["publication"],reason=reason)))
                approve()
                j.require(nf._snapshot(nf._current(plan,read,source["previous"]))==body["observation"],
                          "NATIVE_ACCEPTANCE_STALE")
                nd._save(root/FILENAME,body)
                source=nw._source(registry,root)
            else:
                j.require(source["acceptance"]["reason"]==reason and
                          (source["acceptance"]["schema"]==DELIVERY_SCHEMA)==delivery,"NATIVE_ACCEPTANCE_CHANGED")
                store=rt.RuntimeStore(pilot/"work.sqlite3",existing=True)
            _finish(store,snapshot,source)
    return r.status(registry,wid)


def accept_delivery(registry,wid,*,approve,progress=lambda _:None,read=None):
    """Close a draft-delivery objective under its explicit originating policy."""
    view=r.status(registry,wid)
    j.require(view["kind"]==nw.KIND,"NATIVE_ACCEPTANCE_KIND")
    source=nw._source(registry,view["activity"])
    reason=_delivery_reason(source)
    return accept_result(registry,wid,view["publication"]["head"],reason,
                         approve=approve,progress=progress,read=read,delivery=True)

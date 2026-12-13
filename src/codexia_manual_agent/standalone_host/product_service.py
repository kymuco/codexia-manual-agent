"""Installed product composition; no historical CLI or Supervisor dependency."""
from pathlib import Path
from types import SimpleNamespace

from codexia_manual_agent.standalone_host import (
    cwa_transport as u, product_registry as r, program_authority as j,
    local_storage as rt,
)
from codexia_manual_agent.standalone_host.runtime_factory import RuntimeFactory
from codexia_manual_agent.standalone_host.persistent_host import PersistentHost, history

CHILD_MODULE='codexia_manual_agent.standalone_host.cwa_child'


def launch(args,timeout,*,capture=False):
    # Trusted package directory, never the task checkout. No inherited PYTHONPATH.
    return u.launch_child(args,timeout,module=CHILD_MODULE,cwd=Path(__file__).resolve().parent,capture=capture)


class ProductService:
    def __init__(self,*,launch=launch):
        self.launch=launch
        self.factory=RuntimeFactory(launch=launch)
        self.host=PersistentHost(r,self.factory)

    def native_session(self,registry,wid):
        rec=r.entry(registry,wid);s,*_=r.load_session(rec['root'])
        j.require(s['effect_mode']=='github-live' and s['scope']['mode']==u.MODE,'HOST_NATIVE_TRANSPORT_REQUIRED')
        return rec,s

    def arm(self,registry,wid,approval):
        self.native_session(registry,wid)
        return self.host.arm(registry,wid,approval)

    def observe(self,registry,wid,approval,*,previous_owner_stopped=False):
        return u.observe_remote(registry,wid,approval,previous_owner_stopped=previous_owner_stopped,
                                registry_api=r,host_api=SimpleNamespace(load_arm=self.host.load_arm,history=history),
                                bind=self.factory.request_binding,check=u.check_settings,launch=self.launch)

    def revoke(self,registry,wid,approval):
        """Stop existing local authority; never claim to cancel external work."""
        registry,_=r.base(registry)
        with rt.owner(registry):
            rec,s=self.native_session(registry,wid);root=Path(rec['root'])
            j.require(approval==rec['session_sha256'],'REGISTRY_EXACT_SESSION_REQUIRED')
            with rt.owner(root):
                view=r.inspect(root);j.require(view['grant_admitted'],'REGISTRY_NO_GRANT')
                if not view['revoked']:
                    self.factory(root,recovery_only=True).revoke()
                return r.inspect(root)


def delegate_native(registry,repository,goal,auth_file,*,attempt,login,approve,progress,
                    follow_through_image=None,read=None,client_for=None,canonical=None,
                    research_client_for=None,research_canonical=None,run=None,sleep=None):
    """One foreground product journey using existing durable native operations.

    Optional follow-through has an explicit one-invocation budget: one initial
    developer turn, one proposal-only research turn, one differential witness
    pair and at most one feedback turn on the original draft. This is owner
    consent to a bounded activity, not a provider ACL or standing authority.
    No arbitrary new task, merge, publication grant, or semantic completion.
    """
    import time
    from codexia_manual_agent.standalone_host import (
        native_delegation as nd, native_work as nw, native_research as ns,
        native_verification as nv, native_feedback as nf, autonomous_execution as ae,
    )
    if follow_through_image is not None:ae.image_id(follow_through_image)
    sleep=time.sleep if sleep is None else sleep
    admitted=False
    def consent():
        nonlocal admitted
        if admitted:return
        if follow_through_image is not None:
            progress("One bounded foreground Work: initial draft, one research proposal, "
                     "at most two isolated unittest executions using the selected local image, "
                     "and one evidence-based continuation of the same draft. "
                     "Model-selected Python may execute in the existing isolated runner. "
                     "Native connector restrictions are instructions, not technical ACLs. "
                     "No merge, new project, live market or standing authority. "
                     "A new invocation needs fresh consent for any new effects.")
            progress("Selected image: "+follow_through_image)
        approve()
        admitted=True
    options=dict(attempt=attempt,login=login,approve=consent,progress=progress,
                 read=read,client_for=client_for,canonical=canonical)
    initial=nd.delegate(registry,repository,goal,auth_file,**options)
    # An existing canonical turn is observed, never resubmitted. Bound polling
    # so a foreground invocation returns if GitHub remains queued.
    for _ in range(12):
        if initial["state"]!="draft_ci_pending":break
        progress("Waiting for the existing draft's CI; no new developer request.")
        sleep(15)
        initial=nd.delegate(registry,repository,goal,auth_file,**options)
    if initial["state"] not in ("draft_ci_passed","draft_ci_failed"):
        return initial
    activity=initial["activity"]
    def link():
        return nw.link_project(registry,repository,expected_activity=activity)
    work=link()
    wid=work["work_id"]
    def observe():
        return nw.observe_registered(registry,wid,read=read)
    def result(state,**extra):
        current=link()
        j.require(current["work_id"]==wid,"PRODUCT_WORK_CHANGED")
        return dict(state=state,delegation=initial,work=current,work_id=wid,
                    publication=current["publication"],goal_completed=False,
                    provider_scope_enforced=False,**extra)
    observed=observe()
    if (follow_through_image is None or work["feedback_rounds"]!=0
            or observed["state"] not in ("feedback_approval_required",
                                         "research_witness_approval_required")):
        return result(observed["state"],observation=observed)
    # Never insert research behind an existing independent test or an
    # unfinished feedback turn. Slot zero is the only authorized frontier.
    root=r.safe_path(activity)
    if (nv.folder(root,0)/"intent.json").exists() and not ns.result_path(root,0).exists():
        return result(observed["state"],observation=observed)
    if (root/"feedback-v1"/"0001"/"round.json").exists():
        return result(observed["state"],observation=observed)
    research=ns.propose(registry,wid,approve=consent,progress=progress,read=read,
                        client_for=research_client_for,canonical=research_canonical,
                        expected_slot=0)
    if research["state"]!="research_proposed":
        return result(research["state"],research=research)
    checked=nv.verify_native(registry,wid,follow_through_image,None,
                             approve=consent,progress=progress,read=read,run=run,
                             expected_slot=0)
    # Only an observed exact witness may trigger this optional continuation.
    # The original draft and current round are checked by the existing
    # feedback admission path; neither the owner nor this composition chooses
    # the developer's implementation or how it interprets the experiment.
    feedback=nf.advance_project(registry,repository,approve=consent,progress=progress,
                                read=read,client_for=client_for,canonical=canonical,
                                expected_activity=activity,expected_round=1)
    if feedback["state"]=="feedback_ci_pending":
        for _ in range(12):
            progress("Waiting for the existing feedback revision's CI; no resend.")
            sleep(15)
            observed=observe()
            if observed["state"]!="feedback_ci_pending":break
    observed=observe()
    return result(observed["state"],research=research,verification=checked,
                  feedback=feedback,observation=observed)

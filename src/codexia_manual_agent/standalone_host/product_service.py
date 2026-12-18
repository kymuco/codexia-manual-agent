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
                    follow_through_image=None,follow_through_ci=False,follow_through_rounds=2,read=None,client_for=None,canonical=None,
                    research_client_for=None,research_canonical=None,run=None,sleep=None,successor_origin=None,project_direction=None,recover_chat=None):
    """One foreground product journey using existing durable native operations.

    Optional follow-through has an explicit one-invocation budget: one initial
    developer turn and a bounded number of proposal-only research turns,
    differential witness pairs and feedback turns on the original draft. This is owner
    consent to a bounded activity, not a provider ACL or standing authority.
    No arbitrary new task, merge, publication grant, or semantic completion.
    """
    import time
    from codexia_manual_agent.standalone_host import (
        native_delegation as nd, native_work as nw, native_research as ns,
        native_verification as nv, native_feedback as nf, autonomous_execution as ae,
    )
    j.require(type(follow_through_rounds) is int and 1<=follow_through_rounds<=3,
              "PRODUCT_FOLLOW_THROUGH_BUDGET")
    j.require(type(follow_through_ci) is bool and not (follow_through_ci and follow_through_image is not None),
              "PRODUCT_FOLLOW_THROUGH_MODE")
    if follow_through_image is not None:ae.image_id(follow_through_image)
    sleep=time.sleep if sleep is None else sleep
    admitted=False
    def consent():
        nonlocal admitted
        if admitted:return
        if follow_through_ci:
            progress("One foreground Work: initial draft and model-directed continuation "
                     "on the same draft using existing GitHub CI. No preset iteration limit. "
                     "Stop on explicit model judgment, a genuine blocker or cancellation. "
                     "No local target execution, Docker, SSH, new workflow or merge. "
                     "Native connector restrictions are instructions, not technical ACLs. "
                     "CI metadata is not independent semantic verification. "
                     "A new invocation needs fresh consent for any new effects.")
        elif follow_through_image is not None:
            progress(f"One bounded foreground Work: initial draft, up to {follow_through_rounds} "
                     f"research proposals, {2*follow_through_rounds} isolated unittest executions "
                     f"using the selected local image, and {follow_through_rounds} "
                     "evidence-based continuations of the same draft. "
                     "Model-selected Python may execute in the existing isolated runner. "
                     "Native connector restrictions are instructions, not technical ACLs. "
                     "No merge, new project, live market or standing authority. "
                     "A new invocation needs fresh consent for any new effects.")
            progress("Selected image: "+follow_through_image)
        approve()
        admitted=True
    options=dict(attempt=attempt,login=login,approve=consent,progress=progress,
                 read=read,client_for=client_for,canonical=canonical)
    if successor_origin is not None:options["successor_origin"]=successor_origin
    if project_direction is not None:options["project_direction"]=project_direction
    if recover_chat is not None:options["recover_chat"]=recover_chat
    initial=nd.delegate(registry,repository,goal,auth_file,**options)
    # Pending CI is not a cognitive decision to stop. Observe the existing
    # dispatch until settled, blocked or cancelled in the semantic route.
    # Preserve the historical polling policy for explicitly legacy routes.
    polls=0
    while initial["state"]=="draft_ci_pending" and (follow_through_ci or polls<12):
        progress("Waiting for the existing draft's CI; no new developer request.")
        sleep(15)
        initial=nd.delegate(registry,repository,goal,auth_file,**options)
        polls+=1
    if initial["state"] not in ("draft_ci_passed","draft_ci_failed"):
        return initial
    activity=initial["activity"]
    def link():
        return nw.link_project(registry,repository,expected_activity=activity)
    work=link()
    wid=work["work_id"]
    def observe():
        value=nw.observe_registered(registry,wid,read=read)
        if value["state"]=="feedback_observed":value=nw.observe_registered(registry,wid,read=read)
        return value
    def result(state,**extra):
        current=link()
        j.require(current["work_id"]==wid,"PRODUCT_WORK_CHANGED")
        if follow_through_ci:
            extra.update(verification_mode="github-ci-only",independent_behavioral_verification=False)
            if "judgment" in extra.get("observation",{}):extra["judgment"]=extra["observation"]["judgment"]
        return dict(state=state,delegation=initial,work=current,work_id=wid,
                    publication=current["publication"],goal_completed=current["goal_completed"],
                    provider_scope_enforced=False,**extra)
    observed=observe()
    # A restarted foreground journey may already own an approved response
    # with an unsettled CI run. Observe it without another chat dispatch or
    # approval. An unknown response is a different state and is never replayed.
    while follow_through_ci and observed["state"]=="feedback_ci_pending":
        progress("Observing previously dispatched feedback CI; no resend.")
        sleep(15)
        observed=observe()
    if follow_through_image is None and not follow_through_ci:
        return result(observed["state"],observation=observed)
    root=r.safe_path(activity)
    latest={}
    while True:
        work=link()
        slot=work["feedback_rounds"]
        eligible=("feedback_approval_required","research_witness_approval_required",
                  "awaiting_new_evidence")
        if follow_through_ci:
            eligible+=("feedback_recovery_required",)
        if observed["state"] not in eligible:
            return result(observed["state"],observation=observed,**latest)
        if not follow_through_ci and slot>=follow_through_rounds:
            return result("activity_budget_exhausted" if follow_through_rounds>1
                          else observed["state"],observation=observed,**latest)
        if follow_through_ci:
            # No local or portable witness scheduling, no new research chat.
            # Continue only on an unconsumed CI observation. Do not silently
            # take over a previously started experiment or reviewed frontier.
            if (observed["state"] not in ("feedback_approval_required","awaiting_new_evidence","feedback_recovery_required")
                    or ns.folder(root,slot).exists() or nv.folder(root,slot).exists()):
                return result(observed["state"],observation=observed,**latest)
        elif (nv.folder(root,slot)/"intent.json").exists() and not ns.result_path(root,slot).exists():
            return result(observed["state"],observation=observed,**latest)
        pending=root/"feedback-v1"/f"{slot+1:04d}"
        if (pending/"round.json").exists():
            record=nd._read(pending/"round.json")
            turn=pending/"turn"
            # A recorded response can be reconciled by _fresh_turn without
            # resending. A claim alone cannot establish the remote outcome.
            unknown=(turn/"claimed.json").exists() and not (turn/"observed.json").exists()
            if (not follow_through_ci or record.get("judgment_mode")!=nf.JUDGMENT_MODE
                    or record["evidence"] or unknown):
                return result(observed["state"],observation=observed,**latest)
        elif observed["state"]=="feedback_recovery_required":
            return result(observed["state"],observation=observed,**latest)
        if not follow_through_ci:
            research=ns.propose(registry,wid,approve=consent,progress=progress,read=read,
                                client_for=research_client_for,canonical=research_canonical,
                                expected_slot=slot)
            latest=dict(research=research)
            if research["state"]!="research_proposed":
                return result(research["state"],**latest)
            if ns.repeated_witness(root,slot,research["publication"],
                                  research["proposal"]["witness_sha256"],follow_through_image):
                return result("research_duplicate_experiment",**latest)
            checked=nv.verify_native(registry,wid,follow_through_image,None,
                                     approve=consent,progress=progress,read=read,run=run,
                                     expected_slot=slot)
            latest["verification"]=checked
        feedback=nf.advance_project(registry,repository,approve=consent,progress=progress,
                                    read=read,client_for=client_for,canonical=canonical,
                                    expected_activity=activity,expected_round=slot+1,semantic=follow_through_ci)
        latest["feedback"]=feedback
        if feedback["state"]=="feedback_ci_pending":
            observed=feedback
            polls=0
            while observed["state"]=="feedback_ci_pending" and (follow_through_ci or polls<12):
                progress("Waiting for the existing feedback revision's CI; no resend.")
                sleep(15)
                observed=observe()
                polls+=1
        observed=observe()
        if link()["feedback_rounds"]!=slot+1:
            return result(observed["state"],observation=observed,**latest)


def resume_native(registry,wid,*,approve,progress,read=None,client_for=None,canonical=None,sleep=None):
    """Resume the exact registered current Native Work with GitHub-only checks.

    Reuse the original goal, attempt, authenticated account and chat identity;
    never create another task to recover an existing one. An initial draft
    must already be settled and linked. Any new effects require consent in
    this invocation; known observations do not. No standing grant.
    """
    from codexia_manual_agent.standalone_host import native_work as nw, native_delegation as nd
    view=r.status(registry,wid)
    j.require(view["kind"]==nw.KIND,"PRODUCT_RESUME_NATIVE_ONLY")
    if view["goal_completed"]:return view
    source=nw._source(registry,view["activity"])
    j.require(source["current"] and nw._work_id(source["job"])==wid,
              "PRODUCT_RESUME_NOT_CURRENT")
    job=source["job"]
    ident=job["identity"]
    plan=nd._read(source["root"]/"plan.json")
    return delegate_native(registry,ident["repository"],ident["goal"],ident["auth_file"],
                           attempt=ident["attempt"],login=plan["execution"]["actor"],
                           approve=approve,progress=progress,read=read,client_for=client_for,
                           canonical=canonical,sleep=sleep,follow_through_ci=True)


def continue_project(registry,wid,direction,**kwargs):
    """Continue from an accepted Work without asking the owner for a task."""
    from codexia_manual_agent.standalone_host.native_successor import select_and_continue
    return select_and_continue(registry,wid,direction,**kwargs)


def _project_entry(registry,repository,direction,auth_file,login,options,recover_chat=None):
    """Resolve existing project Work or admit a first draft-delivery objective."""
    from codexia_manual_agent.standalone_host import native_delegation as nd, native_successor as ns, native_work as nw, project_discovery as d
    j.require(auth_file is not None and login is not None,"PROJECT_ENTRY_IDENTITY_REQUIRED")
    repository=d._repo(repository)
    auth_file=u.settings(auth_file)["auth_file"]
    current=nw.link_project(registry,repository)
    if recover_chat is not None:
        j.require(current["state"]=="initial_delegation_pending","PROJECT_RECOVERY_NOT_PENDING")
        options=dict(options,recover_chat=recover_chat)
    if current["state"]=="no_native_activity":
        return delegate_native(registry,repository,ns.root_goal(direction),auth_file,
                               attempt="project-root",login=login,project_direction=direction,
                               follow_through_ci=True,**options),True
    root=r.safe_path(current["activity"])
    job=nd._read(root/"job.json")
    plan=nd._read(root/"plan.json")
    ident=job["identity"]
    j.require(ident["repository"]==repository and ident["auth_file"]==auth_file
              and plan["execution"]["actor"]==login,"PROJECT_ENTRY_IDENTITY_CHANGED")
    origin=nd._read(root/ns.ORIGIN) if (root/ns.ORIGIN).exists() else None
    j.require((origin is not None and origin.get("delivery_policy")==ns.DELIVERY_POLICY
               and origin.get("delivery_direction")==direction) or
              (origin is None and current.get("goal_completed") is True),
              "PROJECT_ENTRY_DIRECTION_OR_POLICY_CHANGED")
    if current["state"]=="initial_delegation_pending":
        return delegate_native(registry,repository,ident["goal"],auth_file,
                               attempt=ident["attempt"],login=login,follow_through_ci=True,**options),True
    return current,False


def own_project(registry,wid,direction,*,approve,progress,read=None,selector_client_for=None,
                selector_canonical=None,client_for=None,canonical=None,sleep=None,
                repository=None,auth_file=None,login=None,recover_chat=None):
    """Foreground project responsibility: one consent, no fixed Work count.

    Every new objective is explicitly a reviewable draft delivery. Product
    acceptance remains separate. Cancellation exits this invocation; no
    standing authority, no automatic restart, no unknown effect replay.
    """
    from codexia_manual_agent.standalone_host import native_successor as ns,native_completion as nc,native_work as nw
    j.require((wid is None)==(repository is not None),"PROJECT_ENTRY_TARGET")
    j.require(recover_chat is None or repository is not None,"PROJECT_RECOVERY_REPOSITORY_REQUIRED")
    if client_for is None:
        from . import native_watch
        def client_for(settings,*,timeout):
            return native_watch.guard_reads(u.client_for(settings,timeout=timeout),progress)
        if selector_client_for is None:selector_client_for=client_for
    admitted=False
    delivered=[]
    def consent():
        nonlocal admitted
        if admitted:return
        progress("Foreground project responsibility in the same repository: choose, develop and deliver "
                 "as many distinct reviewable drafts as model judgment warrants, using existing GitHub CI only. "
                 "No merge, prior draft mutation, workflow changes, live effects or other repositories. "
                 "Delivery is not product acceptance or independent behavioral proof. "
                 "Cancel this invocation to stop further scheduling. Native connector permissions are not enforced by prompts. "
                 "A new invocation requires consent for new effects.")
        approve()
        admitted=True
    options=dict(approve=consent,progress=progress,read=read,client_for=client_for,
                 canonical=canonical,sleep=sleep)
    first_ready=False
    if repository is not None:
        entry,driven=_project_entry(registry,repository,direction,auth_file,login,options,recover_chat)
        if driven and entry["state"] not in ("model_recommends_review","completed","native_acceptance_pending"):
            return dict(entry,delivered=delivered,project_completed=False)
        wid=entry["work_id"]
        first_ready=driven and entry["state"]=="model_recommends_review"
    else:
        j.require(auth_file is None and login is None,"PROJECT_ENTRY_IDENTITY_ONLY")
    view=r.status(registry,wid)
    j.require(view["kind"]==nw.KIND,"PROJECT_RESPONSIBILITY_NATIVE_ONLY")
    if not view["goal_completed"]:
        source=nw._source(registry,view["activity"])
        origin=source["origin"]
        j.require(origin is not None and origin.get("delivery_policy")==ns.DELIVERY_POLICY
                  and origin.get("delivery_direction")==direction,"PROJECT_RESPONSIBILITY_DELIVERY_REQUIRED")
        if not first_ready and view["observed_phase"]!="native_acceptance_pending":
            out=resume_native(registry,wid,**options)
            if out["state"]!="model_recommends_review":
                return dict(out,delivered=delivered,project_completed=False)
        accepted=nc.accept_delivery(registry,wid,approve=consent,progress=progress,read=read)
        delivered.append(dict(work_id=wid,completion_id=accepted["completion_id"],
                              publication=accepted["publication"]))
    while True:
        out=continue_project(registry,wid,direction,draft_delivery=True,
                             selector_client_for=selector_client_for,selector_canonical=selector_canonical,**options)
        if out["state"] not in ("model_recommends_review","completed","native_acceptance_pending"):
            return dict(out,delivered=delivered,project_completed=False)
        new=out["work_id"]
        j.require(new!=wid,"PROJECT_RESPONSIBILITY_STALLED")
        accepted=nc.accept_delivery(registry,new,approve=consent,progress=progress,read=read)
        j.require(accepted["state"]=="completed" and accepted["acceptance_basis"]=="delegated_draft_delivery",
                  "PROJECT_RESPONSIBILITY_DELIVERY_REQUIRED")
        delivered.append(dict(work_id=new,completion_id=accepted["completion_id"],
                              publication=accepted["publication"]))
        progress("Delivered draft PR #"+str(accepted["publication"]["pr"])+". Evaluating next useful work.")
        wid=new

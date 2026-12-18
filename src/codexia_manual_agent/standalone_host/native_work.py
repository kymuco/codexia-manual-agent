"""Observation-only bridge from native activity receipts to canonical Gen2 Work.

The existing project journal remains the source of native admission/recovery.
The canonical Work holds evidence relations, not a second executor or grant.
A recorded draft, green CI, or prose judgment is never WorkCompletion.
"""
from uuid import UUID

from codexia_manual_agent.evidence_core import EvidenceAdmission, EvidenceRef, project_evidence_refs
from codexia_manual_agent.work_core import Work, WorkIngressBinding, WorkState
from codexia_manual_agent.standalone_host import (
    native_delegation as nd, native_feedback as nf, project_cognition as pc,
    project_discovery as d, semantic_discovery as sd, chat_provisioning as cp,
    product_registry as r, registry_storage as rs, local_storage as rt,
    program_authority as j, cwa_transport as u,
)

SCHEMA="codexia.native-work-observation.v1"
KIND="native-observation"


def _id(value):
    return str(UUID(hex=j.digest(value)[:32]))


def _work_id(job):
    return _id(dict(schema=SCHEMA,job=job["sha256"]))


def _ingress(job):
    return WorkIngressBinding.create(source_namespace="codexia.native.activity",
                                     source_id=job["sha256"],payload_digest=job["sha256"])


def _ref(root,job,path,kind):
    path=r.safe_path(path)
    j.require(path.is_relative_to(root),"NATIVE_EVIDENCE_SCOPE")
    relative=path.relative_to(root).as_posix()
    row=nd._read(path)
    return EvidenceRef.create(
        evidence_id=_id(dict(job=job["sha256"],record=relative)),
        evidence_digest=j.digest(row),evidence_kind="codexia.native."+kind+".v1",
        locator=path.as_uri(),
    )


def _source(registry,activity):
    registry,pilots=r.base(registry)
    root=r.safe_path(activity)
    job=nd._read(root/"job.json")
    ident=job["identity"]
    j.require(job["schema"]==nd.SCHEMA and ident["registry"]==str(registry)
              and root==sd._location(registry,ident) and not root.is_relative_to(pilots),
              "NATIVE_WORK_ACTIVITY_CHANGED")
    project=r.safe_path(pc.location(job))
    _,history,_,_=pc._history(project,job)
    matches=[(claim,settled) for claim,settled in history if claim["job_sha256"]==job["sha256"]]
    j.require(len(matches)==1 and matches[0][1] is not None,"NATIVE_WORK_UNSETTLED")
    claim,_=matches[0]
    saved,receipt=pc._outcome(claim,"result")
    previous=saved["result"]
    initial_anchor=receipt["anchor"]
    plan=nd._read(root/"plan.json")
    j.require(plan["job_sha256"]==job["sha256"] and plan["repository"]==ident["repository"]
              and plan["branch"]==nd._branch(job) and previous["publication"]["branch"]==plan["branch"]
              and previous["publication"]["base"]==plan["base_commit"]
              and previous["conversation_id"]==initial_anchor["conversation_id"],
              "NATIVE_WORK_SCOPE_CHANGED")
    refs=[_ref(root,job,root/"native-turn"/"receipt.json","chat-receipt"),
          _ref(root,job,root/"result.json","draft-observation")]
    from . import native_watch
    for number in range(1,previous.get("outer_chat_requests",1)):
        refs.append(_ref(root,job,native_watch.path(root,number)/"receipt.json","pre-draft-followup"))
    origin=None
    if cp._exists(root/"successor-origin.json"):
        origin=nd._read(root/"successor-origin.json")
        index=next(i for i,pair in enumerate(history) if pair[0]==claim)
        from codexia_manual_agent.standalone_host import native_successor as successor
        if origin.get("schema")==successor.ROOT_SCHEMA:
            j.require(index==0 and origin==u.seal(successor.root_origin(job,plan,origin["delivery_direction"])),
                      "PROJECT_ROOT_HISTORY")
            kind="project-root-origin"
        else:
            j.require(index>0 and history[index-1][0]["job_sha256"]==origin["predecessor_job_sha256"]
                      and origin["child_identity_sha256"]==j.digest(ident), "NATIVE_SUCCESSOR_HISTORY")
            kind="successor-origin"
        refs.append(_ref(root,job,root/"successor-origin.json",kind))
    from codexia_manual_agent.standalone_host import native_review as nr, native_verification as nv, native_research as ns
    completed_rounds=0
    latest_judgment=None
    unfinished=False
    research=ns.read_result(root,job,previous,receipt,0)
    if research is not None:
        refs.append(_ref(root,job,ns.result_path(root,0),"research-proposal"))
    verification=nv.read_result(root,job,previous,receipt,0)
    if verification is not None:
        refs.append(_ref(root,job,nv.result_path(root,0),"independent-witness"))
    review=nr.read_review(root,job,previous,receipt,0)
    if review is not None:
        refs.append(_ref(root,job,nr.path_for(root,0),"independent-review"))
    folder=root/"feedback-v1"
    pending=False
    if cp._exists(folder):
        entries=nf.feedback_entries(folder,"NATIVE_WORK_FEEDBACK_HISTORY")
        for i,path in enumerate(entries,1):
            if not cp._exists(path/"result.json"):
                unfinished=True
                j.require(i==len(entries),"NATIVE_WORK_FEEDBACK_GAP")
                if cp._exists(path/"round.json"):
                    record=nd._read(path/"round.json")
                    j.require(record["schema"]==nf.SCHEMA and record["job_sha256"]==job["sha256"]
                              and record["round"]==i and record["parent"]==receipt["anchor"]
                              and record["parent_receipt_sha256"]==receipt["sha256"]
                              and record["prior_publication"]==previous["publication"]
                              and record["observation"]["publication"]==previous["publication"],
                              "NATIVE_WORK_FEEDBACK_CHANGED")
                    if cp._exists(path/"approval.json"):
                        intent=nf._intent(job,plan,record)
                        j.require(nd._read(path/"turn"/"intent.json")==intent
                                  and nd._read(path/"approval.json")==nd.u.seal(dict(
                                      intent_sha256=intent["sha256"],decision="START FEEDBACK")),
                                  "NATIVE_WORK_FEEDBACK_APPROVAL_CHANGED")
                        pending=True
                else:
                    j.require(not any(path.iterdir()),"NATIVE_WORK_FEEDBACK_HISTORY")
                break
            out,receipt,_=nf._prior_round(path,job,plan,previous,receipt,i)
            previous=out["observation"]
            refs.extend((_ref(root,job,path/"turn"/"receipt.json","chat-receipt"),
                         _ref(root,job,path/"result.json","draft-observation")))
            completed_rounds=i
            latest_judgment=out.get("judgment")
            research=ns.read_result(root,job,previous,receipt,i)
            if research is not None:
                refs.append(_ref(root,job,ns.result_path(root,i),"research-proposal"))
            verification=nv.read_result(root,job,previous,receipt,i)
            if verification is not None:
                refs.append(_ref(root,job,nv.result_path(root,i),"independent-witness"))
            review=nr.read_review(root,job,previous,receipt,i)
            if review is not None:
                refs.append(_ref(root,job,nr.path_for(root,i),"independent-review"))
    review_dir=root/"review-v1"
    if cp._exists(review_dir):
        allowed={nr.path_for(root,i).name for i in range(completed_rounds+1)}
        j.require(all(p.name in allowed and r.safe_path(p).is_file()
                      for p in r.safe_path(review_dir).iterdir()),"NATIVE_REVIEW_HISTORY")
    source=dict(job=job,root=root,registry=registry,anchor=initial_anchor,refs=tuple(refs),
                previous=previous,receipt=receipt,completed_rounds=completed_rounds,
                review=review,unfinished=unfinished,latest_judgment=latest_judgment,
                publication=previous["publication"],ci=previous["ci"],pending=pending,
                current=history[-1][0]==claim,origin=origin)
    from codexia_manual_agent.standalone_host import native_completion as nc
    source["acceptance"]=nc.read_acceptance(source)
    if source["acceptance"] is not None:
        kind="draft-delivery" if source["acceptance"]["schema"]==nc.DELIVERY_SCHEMA else "owner-acceptance"
        source["refs"]+=(_ref(root,job,root/nc.FILENAME,kind),)
    return source


def _session(source,snapshot):
    job=source["job"]
    body=dict(schema=SCHEMA,work_id=snapshot.work.work_id,work_digest=snapshot.work.work_digest,
              registry=str(source["registry"]),activity=str(source["root"]),job_sha256=job["sha256"],
              scope=dict(mode="native-observation-only",anchors={"native":source["anchor"]}),
              effect_mode="observation-only")
    return dict(body,session_sha256=j.digest(body))


def _check_work(snapshot,job):
    j.require(snapshot.work.work_id==_work_id(job)
              and snapshot.work.ingress==_ingress(job)
              and snapshot.work.objective==job["identity"]["goal"]
              and snapshot.state in (WorkState.ACTIVE,WorkState.COMPLETED),"NATIVE_WORK_BINDING_CHANGED")


def _validated(root):
    root=r.safe_path(root)
    s=rt.read_json(r.safe_path(root/"session.json"))
    j.require(s.get("schema")==SCHEMA,"NATIVE_WORK_SESSION")
    source=_source(s["registry"],s["activity"])
    registry,pilots=r.base(source["registry"])
    wid=_work_id(source["job"])
    j.require(root==pilots/("native-"+wid),"NATIVE_WORK_ROOT_SCOPE")
    store=rs.ReadStore(root/"work.sqlite3")
    with store._connect() as db:
        j.require([x[0] for x in db.execute("SELECT work_id FROM g2_work_v1")]==[wid],
                  "NATIVE_WORK_STORE_COUNT")
    snapshot=store.snapshot(wid)
    _check_work(snapshot,source["job"])
    j.require(s==_session(source,snapshot),"NATIVE_WORK_SESSION_CHANGED")
    return s,store,source,snapshot


def load_session(root):
    s,store,_,_=_validated(root)
    # No execution ledger, no executable Pack adapter.
    return s,store,None,KIND,None


def _projection(store,snapshot,source):
    events=store.events(snapshot.work.work_id)
    refs=project_evidence_refs(events)
    j.require(len(events)==snapshot.revision
              and (events[-1].event_digest if events else None)==snapshot.last_event_digest
              and refs==source["refs"][:len(refs)] and len(refs)<=len(source["refs"]),
              "NATIVE_WORK_EVIDENCE_CHANGED")
    from codexia_manual_agent.standalone_host import native_completion as nc
    nc.validate_suffix(snapshot,events,refs,source)
    return events,refs


def inspect(root,*,timeline=False):
    s,store,source,snapshot=_validated(root)
    events,refs=_projection(store,snapshot,source)
    from codexia_manual_agent.completion_core import project_work_completion
    completion=project_work_completion(events)
    phase=("native_completed" if completion is not None else
           "native_acceptance_pending" if source["acceptance"] is not None else
           "native_recovery_required" if source["pending"] else
           "native_evidence_pending" if len(refs)!=len(source["refs"]) else
           "native_observed" if source["current"] else "native_superseded")
    out=dict(work_id=s["work_id"],session_sha256=s["session_sha256"],kind=KIND,
             state=snapshot.state.value,revision=snapshot.revision,head_digest=snapshot.last_event_digest,
             repository=source["job"]["identity"]["repository"],activity=s["activity"],
             objective=snapshot.work.objective,objective_sha256=j.sha(snapshot.work.objective),
             observed_phase=phase,completion_id=completion.completion_id if completion else None,attention_id=None,
             grant_admitted=False,revoked=None,goal_completed=completion is not None,provider_scope_enforced=False,
             historical_observation=True,publication=source["publication"],ci=source["ci"],
             latest_judgment=source["latest_judgment"],
             evidence_count=len(refs),feedback_rounds=max(0,sum(x.evidence_kind=="codexia.native.chat-receipt.v1" for x in refs)-1),
             source_evidence_count=len(source["refs"]),roles=0,capabilities=0,
             pending_intents=[],pending_post_intents=[],role_handoffs_unresolved=[],
             capability_handoffs_unresolved=[])
    if source["origin"] is not None and "predecessor_work_id" in source["origin"]:
        out.update({k:source["origin"][k] for k in ("predecessor_work_id","predecessor_completion_id","selection_sha256")})
    if source["acceptance"] is not None:
        from codexia_manual_agent.standalone_host import native_completion as nc
        delivery=source["acceptance"]["schema"]==nc.DELIVERY_SCHEMA
        out.update(acceptance_basis="delegated_draft_delivery" if delivery else "owner_attestation",
                   independent_behavioral_verification=False,acceptance_reason=source["acceptance"]["reason"])
        if delivery:out.update(objective_kind="reviewable_draft_delivery",product_goal_verified=False)
    j.require(store.snapshot(s["work_id"])==snapshot,"NATIVE_WORK_CONCURRENT_OBSERVATION")
    if timeline:
        out["timeline"]=[dict(sequence=x.sequence,kind=x.kind,event_id=x.event_id,
                             event_digest=x.event_digest,created_at=x.created_at) for x in events]
        out["evidence_refs"]=[x.to_dict() for x in refs]
    return out


def link_project(registry,repository,*,expected_activity=None):
    """Register/synchronize one current settled native activity, entirely locally."""
    repository=d._repo(repository)
    registry,pilots=r.base(registry)
    project=pc.location(dict(identity=dict(registry=str(registry),repository=repository)))
    empty=dict(state="no_native_activity",repository=repository,goal_completed=False)
    if not cp._exists(project/"project.json"):
        return empty
    project=r.safe_path(project)
    j.require(not project.is_relative_to(pilots),"NATIVE_WORK_PROJECT_SCOPE")
    with rt.owner(project):
        claims=sorted(path for path in project.iterdir() if path.name.endswith(".claim.json"))
        if not claims:
            return empty
        claim=nd._read(claims[-1])
        ident=claim["identity"]
        j.require(ident["repository"]==repository and ident["registry"]==str(registry),
                  "NATIVE_WORK_PROJECT_CHANGED")
        activity=r.safe_path(pc._job_root(ident))
        j.require(expected_activity is None or str(activity)==str(expected_activity),"PROJECT_ACTIVITY_CHANGED")
        job=nd._read(activity/"job.json")
        _,history,_,_=pc._history(project,job)
        j.require(history and history[-1][0]==claim and job["sha256"]==claim["job_sha256"],
                  "NATIVE_WORK_PROJECT_CHANGED")
        if job["schema"]!=nd.SCHEMA:
            return empty
        if history[-1][1] is None:
            return dict(empty,state="initial_delegation_pending",activity=str(activity))
        source=_source(registry,activity)
        wid=_work_id(job)
        root=cp._folder(pilots/("native-"+wid))
        with rt.owner(root):
            if cp._exists(root/"session.json"):
                s,_,existing,_=_validated(root)
                j.require(existing["job"]==job,"NATIVE_WORK_SESSION_CHANGED")
            path=root/"work.sqlite3"
            if cp._exists(path):
                r.safe_path(path)
            store=rt.RuntimeStore(path)
            snapshot=store.create(Work.create(work_id=wid,objective=ident["goal"],ingress=_ingress(job)))
            _check_work(snapshot,job)
            with store._connect() as db:
                j.require([x[0] for x in db.execute("SELECT work_id FROM g2_work_v1")]==[wid],
                          "NATIVE_WORK_STORE_COUNT")
            session=_session(source,snapshot)
            if cp._exists(root/"session.json"):
                j.require(rt.read_json(r.safe_path(root/"session.json"))==session,
                          "NATIVE_WORK_SESSION_CHANGED")
            else:
                rt.write_new(root/"session.json",session)
            _,refs=_projection(store,snapshot,source)
            for ref in source["refs"][len(refs):]:
                EvidenceAdmission(store).record(store.snapshot(wid),ref)
        r.register(registry,root,session["session_sha256"])
        return inspect(root)


def observe_registered(registry,wid,*,read=None):
    """Observe one explicitly registered native Work; no chat or remote write.

    Reconcile existing local evidence only. A pending approval or uncertain
    dispatch is reported, never resumed by the observer. The selected activity
    cannot be replaced by a different current claim between local reads.
    """
    view=r.status(registry,wid)
    j.require(view["kind"]==KIND,"NATIVE_OBSERVER_KIND")
    if view["observed_phase"]=="native_evidence_pending":
        view=link_project(registry,view["repository"],expected_activity=view["activity"])
        j.require(view.get("work_id")==wid,"NATIVE_OBSERVER_WORK_CHANGED")
    common=dict(work_id=wid,repository=view["repository"],evidence_count=view["evidence_count"],
                goal_completed=False,outer_feedback_requests=0,github_writes=0,
                provider_scope_enforced=False)
    if view["observed_phase"] in ("native_completed","native_acceptance_pending"):
        return dict(common,state="completed" if view["goal_completed"] else "native_acceptance_pending",
                    **{"completion_id":view["completion_id"]}) | {"goal_completed":view["goal_completed"]}
    if view["observed_phase"]=="native_superseded":
        return dict(common,state="native_superseded")
    def denied(*args,**kwargs):
        raise j.Blocked("NATIVE_OBSERVER_EFFECT_DENIED")
    observed=nf.advance_project(registry,view["repository"],observe_only=True,reconcile_known=True,
                               expected_activity=view["activity"],read=read,
                               approve=denied,progress=denied,client_for=denied)
    j.require(observed.get("outer_feedback_requests")==0,"NATIVE_OBSERVER_EFFECT")
    if observed["state"]=="feedback_observed":
        linked=link_project(registry,view["repository"],expected_activity=view["activity"])
        j.require(linked.get("work_id")==wid,"NATIVE_OBSERVER_WORK_CHANGED")
        common["evidence_count"]=linked["evidence_count"]
    return dict(observed,**common)

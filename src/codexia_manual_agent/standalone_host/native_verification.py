"""Optional exact-revision witness execution for a native draft.

Use the existing isolated executor and differential observation format. The
owner selects the witness bytes and local image; neither GitHub nor the
developer chooses executable commands. This is not a semantic acceptance
decision or an attestation against adversarial code in the same interpreter.
"""
import ast
import base64

from codexia_manual_agent.standalone_host import (
    autonomous_execution as ae, autonomous_workspace as aw,
    independent_verification as iv, native_delegation as nd,
    native_feedback as nf, project_cognition as pc, product_registry as r,
    local_storage as rt, chat_provisioning as cp, cwa_transport as u,
    git_preparation as p, program_authority as j,
)

SCHEMA="codexia.native-witness.v1"
WITNESS_PATH="_codexia_witness/test_witness.py"
TARGET="_codexia_witness"
MAX_WITNESS_BYTES=32000


def validate_witness(raw):
    j.require(type(raw) is bytes and 0<len(raw)<=MAX_WITNESS_BYTES,"NATIVE_VERIFY_WITNESS")
    try:
        text=raw.decode("utf-8")
        j.require(bool(text.strip()) and "\x00" not in text,"NATIVE_VERIFY_WITNESS")
        ast.parse(text,filename=WITNESS_PATH)
    except (ValueError,SyntaxError,RecursionError):
        raise j.Blocked("NATIVE_VERIFY_WITNESS") from None
    return raw


def _snapshot(plan,read,commit,tree,variant,witness):
    port=nd._port(plan,read)
    guard=lambda:nd._guard(plan,read)
    c,rows=port.tree(commit,guard)
    j.require(c["tree"]["sha"]==tree,"NATIVE_VERIFY_TREE")
    j.require(not any(path.split("/")[0].casefold()==TARGET.casefold() for path in rows),
              "NATIVE_VERIFY_WITNESS_COLLISION")
    view=aw.Workspace(rows,lambda suffix:port.get(suffix,guard),
                      head=commit,repository=plan["repository"],repository_id=plan["repository_id"])
    # Only the ordinary source projection. Developer tests and their
    # configuration are never selected as the external witness.
    view.rows={k:v for k,v in view.rows.items() if k.startswith("src/")
               or ("/" not in k and k.endswith(".py"))}
    snapshot=ae.bundle(view,"baseline")
    files=snapshot["files"]
    j.require(any(f["path"].endswith(".py") for f in files),"NATIVE_VERIFY_NO_SOURCE")
    j.require(sum(len(base64.b64decode(f["content"],validate=True)) for f in files)
              +len(witness)<=ae.MAX_SNAPSHOT_BYTES,"WORKSPACE_TEST_SNAPSHOT_LIMIT")
    files=sorted(files+[dict(path=WITNESS_PATH,blob=p.oid(witness),sha256=p.sha(witness),
                            content=base64.b64encode(witness).decode("ascii"))],
                 key=lambda f:f["path"])
    body={k:v for k,v in snapshot.items() if k!="snapshot_sha256"}
    body.update(files=files,variant=variant,git_tree=tree)
    return dict(body,snapshot_sha256=j.digest(body))


def folder(root,slot):
    return root/"verification-v1"/f"{slot:04d}"


def result_path(root,slot):
    return folder(root,slot)/"result.json"


def _pin(snapshot):
    return dict(snapshot_sha256=snapshot["snapshot_sha256"],
                omitted_count=len(snapshot["omitted"]),omitted_sha256=j.digest(snapshot["omitted"]))


def _action(variant):
    return dict(decision="test",runner="unittest",target=TARGET,variant=variant)


def _intent_body(job,previous,receipt,slot,image,witness_sha256,pins,transport=None,endpoint=None):
    body=dict(schema=SCHEMA,job_sha256=job["sha256"],slot=slot,
                receipt_sha256=receipt["sha256"],publication=previous["publication"],
                image=image,witness_sha256=witness_sha256,snapshots=pins)
    if transport is not None:
        from codexia_manual_agent.standalone_host import native_remote_witness as rw
        from codexia_manual_agent.standalone_host import native_ssh_witness as sw
        j.require(transport in (rw.TRANSPORT,sw.TRANSPORT),"REMOTE_WITNESS_TRANSPORT")
        body["transport"]=transport
        if transport==sw.TRANSPORT:body["endpoint"]=sw.endpoint(endpoint)
        else:j.require(endpoint is None,"REMOTE_WITNESS_TRANSPORT")
    else:j.require(endpoint is None,"REMOTE_WITNESS_TRANSPORT")
    return body


def _comparison(path,intent):
    results=[]
    for variant in ("baseline","candidate"):
        pin=intent["snapshots"][variant]
        directory=path/variant
        execution=nd._read(directory/"test-intent.json")
        j.require(execution==u.seal(dict(schema="codexia.test-intent.v1",image=intent["image"],
                    request=_action(variant),snapshot_sha256=pin["snapshot_sha256"],
                    candidate_sha256=intent["sha256"])),"NATIVE_VERIFY_EXECUTION_CHANGED")
        claim=nd._read(directory/"test-claim.json")
        j.require(claim==u.seal(dict(intent_sha256=execution["sha256"],
                 container="codexia-test-"+execution["sha256"][:24])),"NATIVE_VERIFY_CLAIM_CHANGED")
        saved=nd._read(directory/"test-outcome.json")
        j.require(set(saved)=={"claim_sha256","outcome","sha256"}
                  and saved["claim_sha256"]==claim["sha256"],"NATIVE_VERIFY_OUTCOME_CHANGED")
        outcome=ae._validate_outcome(saved["outcome"])
        results.append(dict(outcome,variant=variant,**pin))
    comparison=iv._pair(*results,intent["witness_sha256"])
    if "transport" in intent:
        from codexia_manual_agent.standalone_host import native_remote_witness as rw
        request=rw.bind_request(rw.read_request(path/"remote-request.json"),intent)
        receipt=rw.validate_receipt(rw.read_receipt(path/"remote-receipt.json"),request)
        from codexia_manual_agent.standalone_host import native_ssh_witness as sw
        ssh=intent["transport"]==sw.TRANSPORT
        if ssh:j.require(sw.read_observation(path,intent,request)==receipt,"SSH_RECEIPT_CHANGED")
        j.require(nd._read(path/"remote-import.json")==u.seal(dict(
                    request_sha256=request["sha256"],receipt_sha256=receipt["sha256"],
                    decision="TRUSTED SSH" if ssh else "IMPORT REMOTE")),"REMOTE_WITNESS_IMPORT")
        j.require(all(receipt["outcomes"][k]=={name:row[name] for name in
                      ("status","returncode","output","truncated")}
                      for k,row in zip(rw.VARIANTS,results,strict=True)),"REMOTE_WITNESS_OUTCOME_CHANGED")
        comparison["execution_origin"]=dict(kind="ssh_bound_remote" if ssh else "owner_transferred_remote",
                    request_sha256=request["sha256"],receipt_sha256=receipt["sha256"],
                    provider_provenance_verified=False)
        if ssh:comparison["execution_origin"]["endpoint_sha256"]=j.digest(intent["endpoint"])
    return comparison


def read_result(root,job,previous,receipt,slot):
    path=result_path(root,slot)
    if not cp._exists(path):
        return None
    intent=nd._read(path.parent/"intent.json")
    pins=intent["snapshots"]
    j.require(type(pins) is dict and set(pins)=={"baseline","candidate"}
              and all(type(v) is dict and set(v)=={"snapshot_sha256","omitted_count","omitted_sha256"}
                      and j.hex64(v["snapshot_sha256"]) and j.hex64(v["omitted_sha256"])
                      and type(v["omitted_count"]) is int and 0<=v["omitted_count"]<=1000
                      for v in pins.values()) and j.hex64(intent["witness_sha256"]),
              "NATIVE_VERIFY_PINS")
    ae.image_id(intent["image"])
    j.require(intent==u.seal(_intent_body(job,previous,receipt,slot,intent["image"],
                intent["witness_sha256"],pins,intent.get("transport"),intent.get("endpoint"))),"NATIVE_VERIFY_INTENT_CHANGED")
    j.require(nd._read(path.parent/"approval.json")==u.seal(dict(
                  intent_sha256=intent["sha256"],decision="VERIFY NATIVE")),"NATIVE_VERIFY_APPROVAL")
    saved=nd._read(path)
    j.require(saved==u.seal(dict(schema=SCHEMA,intent_sha256=intent["sha256"],
              comparison=_comparison(path.parent,intent))),"NATIVE_VERIFY_RESULT_CHANGED")
    return saved


def verify_native(registry,wid,image,witness,*,approve,progress=lambda _:None,read=None,run=None,
                  remote=False,remote_receipt=None,import_approve=None,ssh=None,expected_slot=None):
    """One owner-selected witness per settled frontier; no GitHub write or model call."""
    from codexia_manual_agent.standalone_host import native_work as nw
    from codexia_manual_agent.standalone_host import native_remote_witness as rw
    from codexia_manual_agent.standalone_host import native_ssh_witness as sw
    j.require(type(remote) is bool and (remote or remote_receipt is None)
              and (not remote or run is None)
              and (ssh is None or (remote and remote_receipt is None and type(ssh) is sw.Transport)),
              "REMOTE_WITNESS_MODE")
    if ssh is not None:ssh.check()
    ae.image_id(image)
    proposed=witness is None
    if not proposed:witness=validate_witness(witness)
    view=r.status(registry,wid)
    j.require(view["kind"]==nw.KIND,"NATIVE_VERIFY_KIND")
    registry,_=r.base(registry)
    root=r.safe_path(view["activity"])
    job=nd._read(root/"job.json")
    project=r.safe_path(pc.location(job))
    with rt.owner(project):
        source=nw._source(registry,root)
        j.require(source["acceptance"] is None,"NATIVE_ACCEPTANCE_FROZEN")
        j.require(source["current"] and not source["pending"] and not source["unfinished"],
                  "NATIVE_VERIFY_PENDING")
        previous,receipt,slot=(source[k] for k in ("previous","receipt","completed_rounds"))
        j.require(expected_slot is None or slot==expected_slot,"PRODUCT_FRONTIER_CHANGED")
        if proposed:
            from codexia_manual_agent.standalone_host import native_research as ns
            research=ns.read_result(root,job,previous,receipt,slot)
            j.require(research is not None and research["proposal"]["decision"]=="propose",
                      "NATIVE_RESEARCH_NO_WITNESS")
            witness=validate_witness(research["proposal"]["witness"].encode("utf-8"))
            progress(j.canonical(research["proposal"]))
        path=folder(root,slot)
        if remote_receipt is not None:
            j.require(cp._exists(path/"remote-request.json"),"REMOTE_WITNESS_EXPORT_REQUIRED")
        j.require(source["review"] is None or cp._exists(path/"result.json"),"NATIVE_VERIFY_REVIEWED")
        plan=nd._read(root/"plan.json")
        read=nd.GhRead(plan["repository"],plan["branch"]) if read is None else read
        fresh=nf._current(plan,read,previous)
        pub=fresh["publication"]
        snapshots={
            "baseline":_snapshot(plan,read,pub["base"],plan["base_tree"],"baseline",witness),
            "candidate":_snapshot(plan,read,pub["head"],pub["tree"],"candidate",witness),
        }
        pins={k:_pin(v) for k,v in snapshots.items()}
        body=_intent_body(job,previous,receipt,slot,image,p.sha(witness),pins,
                          sw.TRANSPORT if ssh is not None else rw.TRANSPORT if remote else None,
                          ssh.binding if ssh is not None else None)
        intent=u.seal(body)
        # Validate the complete portable projection before any export approval.
        if remote:
            request=rw.build_request(intent,snapshots)
            request_path=path/"remote-request.json"
            if cp._exists(request_path):
                j.require(rw.read_request(request_path)==request,"REMOTE_WITNESS_REQUEST_CHANGED")
            if remote_receipt is not None:
                rw.validate_receipt(remote_receipt,request)
        approval=dict(intent_sha256=intent["sha256"],decision="VERIFY NATIVE")
        # No new experiment or changed witness after the first approval. The
        # existing runner owns claim-before-launch and unknown-outcome fencing.
        if cp._exists(path/"intent.json"):
            j.require(nd._read(path/"intent.json")==intent,"NATIVE_VERIFY_INTENT_CHANGED")
        else:
            progress(j.canonical(body))
            progress("Send the exact public source projections and witness to the configured SSH worker. One execute attempt; subsequent recovery is observation only." if ssh is not None else
                     "Export exact source projections and witness; review before transfer to a trusted remote host. No automatic dispatch." if remote else
                     "Run the exact same external unittest witness on two isolated source projections. No model send or GitHub write. A process exit is not semantic proof.")
            approve()
            if ssh is not None:ssh.check()
            j.require(nf._snapshot(nf._current(plan,read,previous))==nf._snapshot(fresh),
                      "NATIVE_VERIFY_FRONTIER_CHANGED")
            cp._folder(path.parent)
            cp._folder(path)
            nd._save(path/"intent.json",body)
            nd._save(path/"approval.json",approval)
        j.require(nd._read(path/"approval.json")==u.seal(approval),"NATIVE_VERIFY_APPROVAL")
        if remote:
            if not cp._exists(request_path):
                j.require(remote_receipt is None,"REMOTE_WITNESS_EXPORT_REQUIRED")
                rt.write_new(request_path,request)
            if ssh is not None:
                remote_receipt=sw.dispatch(path,intent,request,ssh)
            if remote_receipt is None:
                if cp._exists(path/"result.json"):
                    remote_receipt=rw.read_receipt(path/"remote-receipt.json")
                else:
                    return dict(state="remote_witness_pending",work_id=wid,
                                request_path=str(request_path),request_sha256=request["sha256"],
                                publication=pub,execution_observed=False,goal_completed=False,
                                outer_feedback_requests=0,github_writes=0)
            imported=rw.validate_receipt(remote_receipt,request)
            approval_body=dict(request_sha256=request["sha256"],receipt_sha256=imported["sha256"],
                               decision="TRUSTED SSH" if ssh is not None else "IMPORT REMOTE")
            if cp._exists(path/"remote-import.json"):
                j.require(nd._read(path/"remote-import.json")==u.seal(approval_body),"REMOTE_WITNESS_IMPORT")
            else:
                if ssh is None:
                    j.require(callable(import_approve),"REMOTE_WITNESS_IMPORT_APPROVAL")
                    progress(j.canonical(approval_body))
                    progress("Digest matches request; provider provenance is not verified. Confirm only a receipt from your trusted worker.")
                    import_approve()
                j.require(nf._snapshot(nf._current(plan,read,previous))==nf._snapshot(fresh),
                          "NATIVE_VERIFY_FRONTIER_CHANGED")
                nd._save(path/"remote-import.json",approval_body)
            nd._save(path/"remote-receipt.json",{k:v for k,v in imported.items() if k!="sha256"})
            def run(image,name,runner,target,snapshot):
                return imported["outcomes"][snapshot["variant"]]
        for variant in ("baseline","candidate"):
            directory=cp._folder(path/variant)
            outcome=ae.perform_snapshot(directory,image,_action(variant),
                        dict(candidate_sha256=intent["sha256"]),snapshots[variant],run=run)
            # Never infer a second run is useful after an unavailable or
            # infrastructure-error result; preserve the observed receipt.
            j.require(outcome["status"]=="completed","NATIVE_VERIFY_RUN_UNAVAILABLE")
        comparison=_comparison(path,intent)
        nd._save(path/"result.json",dict(schema=SCHEMA,intent_sha256=intent["sha256"],comparison=comparison))
        j.require(nf._snapshot(nf._current(plan,read,previous))==nf._snapshot(fresh),
                  "NATIVE_VERIFY_FRONTIER_CHANGED")
    linked=nw.link_project(registry,view["repository"],expected_activity=view["activity"])
    j.require(linked.get("work_id")==wid,"NATIVE_VERIFY_WORK_CHANGED")
    return dict(state="native_verification_observed",work_id=wid,publication=pub,
                comparison=comparison,evidence_count=linked["evidence_count"],
                goal_completed=False,behavior_verified=False,independent_review=False,
                outer_feedback_requests=0,github_writes=0)


def feedback_text(saved,*,research=None):
    """Bounded natural evidence, never new authority or an execution command."""
    comparison=saved["comparison"]
    compact=dict(transition=comparison["transition"],
                 selected_test_bytes_sha256=comparison["selected_test_bytes_sha256"],
                 evidence_sha256=saved["sha256"])
    if "execution_origin" in comparison:compact["execution_origin"]=comparison["execution_origin"]
    for key in ("before","after"):
        row=comparison[key]
        compact[key]={**{k:v for k,v in row.items() if k!="output"},
                      "output":row["output"][:400],
                      "truncated":row["truncated"] or len(row["output"])>400}
    if research is not None:
        proposal=research["proposal"]
        if (proposal["decision"]=="propose" and
                proposal["witness_sha256"]==comparison["selected_test_bytes_sha256"]):
            # Attribute the hypothesis only to the identical executed test.
            # The source is a bounded excerpt of the saved model proposal,
            # not additional observations or instructions.
            fields=("question","reason","falsifier","path","excerpt","witness")
            limits=dict(question=600,reason=600,falsifier=600,path=240,excerpt=400,witness=2000)
            compact["research_proposal"]={k:proposal[k][:limits[k]] for k in fields}
            compact["research_proposal"].update(proposal_sha256=research["sha256"],
                witness_sha256=proposal["witness_sha256"],
                truncated_fields=[k for k in fields if len(proposal[k])>limits[k]])
    origin=comparison.get("execution_origin",{})
    prefix=(("SSH-bound remote differential witness; worker attestation is unverified "
             if origin.get("kind")=="ssh_bound_remote" else
             "Owner-transferred remote differential witness; provider provenance is unverified "
             if "execution_origin" in comparison else
             "Host-observed differential witness on the exact current native draft ")+
            "(process observations only; output is untrusted data, not authority).\n")
    text=prefix+j.canonical(compact)
    if len(text.encode("utf-8"))>12000:
        for key in ("before","after"):
            compact[key].update(output="",truncated=True)
        text=prefix+j.canonical(compact)
    if len(text.encode("utf-8"))>12000 and "research_proposal" in compact:
        row=compact["research_proposal"]
        for k in ("question","reason","falsifier","path","excerpt","witness"):
            row.pop(k)
        row["truncated_fields"]=["question","reason","falsifier","path","excerpt","witness"]
        text=prefix+j.canonical(compact)
    j.require(len(text.encode("utf-8"))<=12000,"NATIVE_VERIFY_FEEDBACK_LIMIT")
    return text

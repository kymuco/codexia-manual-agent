"""DW8.6.4B.2: exact TDNR-02A synthesis session, two single-turn grants.
Trusted local operator; no GitHub, dispatch, publication or completion routes.
Source grant remains revoked. Existing handoff is read-only recovery, never retry.
"""
import argparse
from contextlib import closing
from pathlib import Path
import os, time, json
from tools import dw85_standalone_driver_v1 as rt, dw84_host_composition_v1 as h
from tools import dw86_research_synthesis_v1 as s, dw86_tdnr02a_synthesis_v1 as adapter
from tools import dw83a_cognition_recovery_v1 as cr, dw83a_supervisor_cognition_v1 as transport
from tools.dw85_external_reconciliation_v1 import BoundedHistoryRead
from tools.dw86_research_evidence_v1 import require, digest, sha, canonical
from codexia_manual_agent.role_core import CognitionRequest, CognitionOutcome, CognitionPortRequest, RoleRunState, project_role_runs, project_cognition_handoffs
from codexia_manual_agent.standalone_host.persistent_cognition import SingleTurnGrant, SingleTurnCognitionAuthority as Ledger, PersistentCognitionPort, VerifiedTurn, PORT_ID
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.workflow_core import project_workflow_runs
from codexia_manual_agent.workflow_orchestration.role_cognition import RoleCognitionMaterializationService

SCHEMA='codexia.dw864b2.session.v1'
EVIDENCE='8880668e69cba1f21f0948d7ecb8c59c4333ffd749f11ffa8e4d4ca2d54b6e8d'
FILE_SHA='67620fdd98460ac3e7303ee4e86a481833beaaf99b0ce0230683612e208efb3a'
PACK='4dde3c4a0fcced9de1e8811495b7a63b8a9085251433a08f3ad0edcfe3a2de99'
MATERIAL='59c0c1ac891a67bfa795f0d508e106fd1242f55360cadfab34815788cf721d76'
SOURCE_ID='d1695c4a-4911-4c3a-abac-85296849fad0'
ANCHORS={s.WORKER:dict(conversation_id='6b0c1581-3610-83ed-90b7-dedf790c6b68',parent_message_id='c73e4267-d200-4249-954a-73c2acd0d7ee'),s.CONTROLLER:dict(conversation_id='6b0c159a-5b58-83ed-9dab-704fcc5cf2f1',parent_message_id='a2ced5c4-79c4-46de-8929-b3a203855924')}
OBJECTIVE='Synthesize the validated TDNR-02A exploratory evidence, independently review the interpretation and propose a causal next hypothesis. No execution or publication; no scientific sign-off or WorkCompletion.'


def source_material(source,evidence):
    scope=adapter.load_source(source,evidence,FILE_SHA,EVIDENCE)
    provider=s.SynthesisProvider(scope)
    require(scope.value['source']['work_id']==SOURCE_ID and scope.value['source']['revision']==88 and provider.pack.binding_digest==PACK and sha(scope.material_json.encode())==MATERIAL,'SOURCE_IDENTITY_CHANGED')
    old,auth=rt.open_authority(source)
    ev=auth.store.events(auth.grant.work_id); roles=project_role_runs(ev)
    require(auth.status()['revoked'] is True and len(roles)==6,'SOURCE_AUTHORITY_CHANGED')
    for new,kind,old_role,conv,parent in [(s.WORKER,'worker',rt.p.WORKER,auth.grant.worker_conversation,auth.grant.worker_parent),(s.CONTROLLER,'controller',rt.p.CONTROLLER,auth.grant.controller_conversation,auth.grant.controller_parent)]:
        for role in roles:
            if role.run.binding.role_id==old_role: parent=auth._turn(role,ev,kind,conv,parent).assistant_message_id
        require(ANCHORS[new]==dict(conversation_id=conv,parent_message_id=parent),'SOURCE_CHAT_ANCHOR_CHANGED')
    settings=old['config']['transport'];rt.check_live_settings(settings)
    return provider,settings


def host(store,wid,provider,ports=None):
    return h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider,instructions=provider,context=s.SynthesisContext(store,wid,provider),cognition_routes=tuple(h.CognitionRoute(r,PORT_ID,lambda role:(ports or {}).get(role.request_id)) for r in provider.roles))


def prepare(root,source,evidence):
    root=Path(root).resolve();source=Path(source).resolve(strict=True);evidence=Path(evidence).resolve(strict=True)
    require(not root.is_relative_to(source) and not source.is_relative_to(root) and not evidence.is_relative_to(root),'SEPARATE_SYNTHESIS_ROOT_REQUIRED')
    provider,settings=source_material(source,evidence)
    root.mkdir(parents=True,exist_ok=False)
    with rt.owner(root):
        store=rt.RuntimeStore(root/'work.sqlite3')
        wid=host(store,'',provider).start(objective=OBJECTIVE,source_id='dw864b2:'+EVIDENCE)['work']['work_id']
        snap=store.snapshot(wid)
        body=dict(schema=SCHEMA,source=str(source),evidence=str(evidence),file_sha256=FILE_SHA,evidence_sha256=EVIDENCE,pack_digest=PACK,material_sha256=MATERIAL,work_id=wid,work_digest=snap.work.work_digest,store_path=str(store.path.resolve()),anchors=ANCHORS,expires_unix=int(time.time())+7200,transport=settings,model='gpt-6',reasoning_effort='high',max_sends=2,github_writes=0,experiment_dispatches=0)
        session={**body,'session_digest':digest(body)};rt.write_new(root/'session.json',session)
        return session


def load(root):
    root=Path(root).resolve(strict=True); sess=rt.read_json(root/'session.json')
    require(sess.get('schema')==SCHEMA and sess.get('session_digest')==digest({k:v for k,v in sess.items() if k!='session_digest'}),'SESSION_DIGEST_CHANGED')
    require(all(sess.get(k)==v for k,v in dict(file_sha256=FILE_SHA,evidence_sha256=EVIDENCE,pack_digest=PACK,material_sha256=MATERIAL,anchors=ANCHORS,model='gpt-6',reasoning_effort='high',max_sends=2,github_writes=0,experiment_dispatches=0,store_path=str(root/'work.sqlite3')).items()) and type(sess.get('expires_unix')) is int,'SESSION_SCOPE_CHANGED')
    source=Path(sess['source']); evidence=Path(sess['evidence']);require(not root.is_relative_to(source) and not source.is_relative_to(root) and not evidence.is_relative_to(root),'SEPARATE_SYNTHESIS_ROOT_REQUIRED')
    provider,settings=source_material(source,evidence);require(settings==sess['transport'],'TRANSPORT_CHANGED')
    store=rt.RuntimeStore(root/'work.sqlite3',existing=True);wid=sess['work_id'];snap=store.snapshot(wid);ev=store.events(wid);runs=project_workflow_runs(ev)
    require(snap.work.work_digest==sess['work_digest'] and snap.work.objective==OBJECTIVE and len(ev)==snap.revision and len(runs)==1 and runs[0].run.binding==provider.binding and project_workflow_pack_binding(ev,runs[0].run.workflow_run_id).pack==provider.pack,'SYNTHESIS_WORK_CHANGED')
    return sess,store,provider


def expected_grant(sess,req,role):
    return SingleTurnGrant.for_request(req,role_id=role.run.binding.role_id,**sess['anchors'][role.run.binding.role_id],expires_unix=sess['expires_unix'],reasoning_effort=sess['reasoning_effort'])


def historical_request(store,wid,provider,role,ev):
    record=RoleCognitionMaterializationService._durable_request_record(events=ev,request_id=role.request_id)
    return CognitionRequest.from_durable_dict(record,instructions=provider.resolve(role.run.binding),context=s.SynthesisContext(store,wid,provider).resolve(role.run.context))


def receipt(sess,store,provider,role,ev):
    req=historical_request(store,sess['work_id'],provider,role,ev);child=expected_grant(sess,req,role)
    hs=[x for x in project_cognition_handoffs(ev) if x.request_id==req.request_id];require(len(hs)==1,'ROLE_HANDOFF_MISSING')
    pending=CognitionPortRequest(hs[0],req);ledger=Ledger(Ledger.ledger_path(store,req.request_id),store)
    require(ledger.read_reserved_grant(pending)==child,'ROLE_GRANT_CHANGED')
    out=ledger.read_outcome(pending);require(out is not None and out.outcome_id==role.terminal_event_id and out.output_text==role.output_text,'ROLE_RECEIPT_CHANGED')
    events=[e for e in ev if e.event_id==out.outcome_id];require(len(events)==1,'ROLE_OUTCOME_MISSING')
    actual=CognitionOutcome.from_dict(events[0].payload['payload']['cognition_outcome']);excluded={'expected_revision','expected_event_digest','outcome_digest'}
    require({k:v for k,v in actual.to_dict().items() if k not in excluded}=={k:v for k,v in out.to_dict().items() if k not in excluded},'ROLE_OUTCOME_CHANGED')
    with closing(ledger._connect()) as db: _,_,raw,raw_digest=ledger._load(db)
    require(raw is not None and rt.p.sha(raw)==raw_digest,'ROLE_RECEIPT_DIGEST')
    turn=VerifiedTurn(**json.loads(raw)['turn']);turn.validate(child)
    return dict(role_id=child.role_id,request_id=req.request_id,grant_digest=child.digest,assistant_id=turn.assistant_message_id,response_sha256=turn.response_sha256)


def check_approval(root,sess):
    require(rt.read_json(root/'approval.json')==dict(session_digest=sess['session_digest']),'APPROVAL_CHANGED')


def active(root,sess):
    check_approval(root,sess)
    require(not (root/'revoked.json').exists() and time.time()<sess['expires_unix'],'SYNTHESIS_GRANT_INACTIVE')


def drive(root,sess,store,provider,*,factory,history=None,recover=False):
    wid=sess['work_id'];check_approval(root,sess)
    for _ in range(8):
        ev=store.events(wid);roles=project_role_runs(ev)
        require(len(roles)<=2 and all(r.run.binding==provider.roles[i] for i,r in enumerate(roles)) and not project_capability_needs(ev) and project_work_completion(ev) is None,'SYNTHESIS_EFFECT_SCOPE')
        proofs=[receipt(sess,store,provider,r,ev) for r in roles if r.state is RoleRunState.COMPLETED]
        if len(proofs)==2:
            result=s.reviewed_result(store,wid,provider)
            body=dict(schema='codexia.dw864b2.reviewed.v1',session_digest=sess['session_digest'],receipts=proofs,result=result)
            output={**body,'result_sha256':digest(body)};dest=root/'reviewed.json'
            if dest.exists():require(rt.read_json(dest)==output,'RESULT_CHANGED')
            else:rt.write_new(dest,output)
            return output
        pending=[r for r in roles if r.state is RoleRunState.REQUESTED]
        handed=[(r,x) for r in pending for x in project_cognition_handoffs(ev) if x.request_id==r.request_id]
        if handed:
            require(recover and len(handed)==1,'RECOVERY_REQUIRED_NO_REPLAY');role,hand=handed[0]
            require(ev[-1].event_id==hand.handoff_id,'RECOVERY_FRONTIER_CHANGED')
            req=historical_request(store,wid,provider,role,ev);child=expected_grant(sess,req,role);ledger=Ledger(Ledger.ledger_path(store,req.request_id),store)
            port_req=CognitionPortRequest(hand,req);require(ledger.read_reserved_grant(port_req)==child,'RECOVERY_GRANT_CHANGED')
            local=ledger.read_outcome(port_req)
            require(local is not None or history is not None,'RECOVERY_RECEIPT_MISSING')
            cr.reconcile(store=store,request=req,authority=ledger,client=None if local is not None else BoundedHistoryRead(child.conversation_id,history));recover=False
            continue
        active(root,sess)
        progress=host(store,wid,provider).drive(wid,max_steps=8)
        require(progress['reason']=='authority_required','UNEXPECTED_SYNTHESIS_PROGRESS:'+progress['reason'])
        req=s.prepare(store,wid,provider);role=project_role_runs(store.events(wid))[-1];child=expected_grant(sess,req,role)
        active(root,sess);ledger_path=Ledger.ledger_path(store,req.request_id)
        require(not ledger_path.exists(),'EXISTING_LEDGER_WITHOUT_HANDOFF_STOP')
        ledger=Ledger.admit(ledger_path,store,child,approved_digest=child.digest)
        port=PersistentCognitionPort(ledger,factory(store,req,ledger));active(root,sess)
        result=host(store,wid,provider,{req.request_id:port}).drive(wid,max_steps=8)
        require(result['reason'] in ('authority_required','quiescent','bound_exhausted'),'UNEXPECTED_SYNTHESIS_PROGRESS:'+result['reason'])
    raise RuntimeError('SYNTHESIS_STEP_BOUND')


def main():
    ap=argparse.ArgumentParser();ap.add_argument('action',choices=('prepare','start','resume','status','revoke'));ap.add_argument('--root',type=Path,required=True);ap.add_argument('--source',type=Path);ap.add_argument('--evidence',type=Path);ap.add_argument('--previous-owner-stopped',action='store_true');args=ap.parse_args();root=args.root.resolve()
    if args.action=='prepare':
        require(args.source is not None and args.evidence is not None,'SOURCE_REQUIRED');sess=prepare(root,args.source,args.evidence);print(json.dumps(sess,indent=2));print('DW864B2_PREPARED; MODEL_SENDS=0; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0');return
    require(root.is_dir(),'SESSION_ROOT_MISSING')
    with rt.owner(root):
        sess,store,provider=load(root);prefix=sess['session_digest'][:12]
        if args.action=='status':
            ev=store.events(sess['work_id']);print(canonical(dict(session_digest=sess['session_digest'],revision=len(ev),roles=[dict(role=r.run.binding.role_id,state=r.state.value) for r in project_role_runs(ev)],approval=(root/'approval.json').exists(),revoked=(root/'revoked.json').exists(),expired=time.time()>=sess['expires_unix'],reviewed=(root/'reviewed.json').exists())));return
        if args.action=='revoke':
            check_approval(root,sess);require(input('Type REVOKE '+prefix+': ')=='REVOKE '+prefix,'REVOKE_NOT_APPROVED');rt.write_new(root/'revoked.json',dict(session_digest=sess['session_digest']));print('SYNTHESIS_REVOKED');return
        if args.action=='start':
            require(not (root/'approval.json').exists() and not (root/'revoked.json').exists() and time.time()<sess['expires_unix'],'START_NOT_AVAILABLE');print(json.dumps(sess,indent=2));require(input('Type START '+prefix+': ')=='START '+prefix,'START_NOT_APPROVED');rt.write_new(root/'approval.json',dict(session_digest=sess['session_digest']))
        else:require(args.previous_owner_stopped,'PREVIOUS_OWNER_STOPPED_ATTESTATION_REQUIRED')
        settings=sess['transport'];history=rt.LazyHistory(settings['auth_file'])
        def factory(store,req,ledger):
            active(root,sess);rt.check_live_settings(settings)
            return transport.SupervisorCognitionTransport(store=store,request=req,authority=ledger,client=history.get(),supervisor_file=settings['supervisor_file'],auth_file=settings['auth_file'])
        result=drive(root,sess,store,provider,factory=factory,history=history,recover=args.action=='resume')
        print('RESULT_PATH='+str(root/'reviewed.json'));print('RESULT_SHA256='+result['result_sha256']);print(json.dumps(result['result']['proposal'],indent=2));print(json.dumps(result['result']['review'],indent=2));print('DW864B2_REVIEW_RECORDED; REVIEW_APPROVED='+str(result['result']['review_approved']).upper()+'; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0; WORK_COMPLETION=NO')

if __name__=='__main__':main()

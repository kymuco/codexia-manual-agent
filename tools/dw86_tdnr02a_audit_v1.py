"""Read-only bridge from a revoked, completed TDNR-02A execution to domain evidence.
Only the accepted no-repair Pack 1.2.0 execution shape is supported here.
No source Work mutation, grant resurrection, downloads, or model calls.
"""
import argparse
from contextlib import closing
from dataclasses import asdict
import hashlib
import io
from pathlib import Path
import sqlite3
import zipfile

from tools import dw85_standalone_driver_v1 as rt
from tools import dw85_receipt_recovery_v1 as rec
from tools import dw86_tdnr02a_evidence_v1 as t
from tools.dw86_research_evidence_v1 import ReportInput, require, sha, digest, strict_json, canonical
from codexia_manual_agent.artifact_core import ArtifactRef, project_artifact_refs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.role_core import project_role_runs, RoleRunState
from codexia_manual_agent.capability_core import project_capability_needs, project_capability_handoff, CapabilityHostRequest, CapabilityNeedState, CapabilityNeedSnapshot

u,p=rt.u,rt.p
REPO='kymuco/adaptive-reservoir'
WORKFLOW_ID=434558705
WORKFLOW_PATH='.github/workflows/tdnr02a-exploratory.yml'
WORKFLOW_SHA='2321debac1dabd2d9384c3f9f69e4635f539134267ccbbeb518a8fe4b02bccd4'
ARTIFACT_NAME='tdnr02a-evidence'


class ReadOnlyStore(rt.RuntimeStore):
    def _connect(self):
        db=sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=30,factory=rt._ClosingConnection)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA query_only = ON')
        db.execute('PRAGMA foreign_keys = ON')
        return db


def read_bounded(path, maximum):
    require(path.is_file() and not path.is_symlink(),'MISSING_OR_REDIRECTED_ARTIFACT')
    with path.open('rb') as f: raw=f.read(maximum+1)
    require(0<len(raw)<=maximum,'ARTIFACT_SIZE')
    return raw


def scope_for(provider):
    require(provider.binding.version=='1.2.0' and provider.scope.repository==REPO and provider.scope.base_sha==t.FRONTIER and provider.scope.paths==(t.CONFIG_PATH,) and provider.probe.artifact_name==ARTIFACT_NAME,'TDNR_SOURCE_PACK_SCOPE')
    modes=[]
    for c in provider.probe.candidates:
        require(c['repository']==REPO and c['workflow_id']==WORKFLOW_ID and c['workflow_path']==WORKFLOW_PATH and c['workflow_sha256']==WORKFLOW_SHA and c['ref']=='main','TDNR_WORKFLOW_SCOPE')
        inp=strict_json(c['inputs_json'].encode(),4096)
        require(set(inp)=={'confirmation','mode','source_sha'} and inp['confirmation']=='APPROVE-TDNR02A-EXPLORATORY' and inp['source_sha']==u.SENTINEL,'TDNR_INPUT_SCOPE')
        modes.append(inp['mode'])
    require(len(modes)==2 and set(modes)==set(t.MODES),'TDNR_CATALOG_SCOPE')


def audit_authority(auth):
    """Uses already committed outcomes only. Caller owns stopped source session."""
    ev=auth._view(active=False); store=auth.store; grant=auth.grant; wid=grant.work_id
    snap=store.snapshot(wid); status=auth.status(); scope_for(auth.provider)
    require(status['revoked'] is True,'SOURCE_GRANT_NOT_REVOKED')
    require(snap.state.value=='active' and project_work_completion(ev) is None,'SOURCE_WORK_STATE')
    roles=project_role_runs(ev); caps=project_capability_needs(ev)
    require(len(roles)==6 and all(x.state is RoleRunState.COMPLETED for x in roles) and all(n.state is CapabilityNeedState.SUCCEEDED and n.outcome is not None for n in caps),'SOURCE_NOT_COMPLETE')
    dr,dc,rr,rc=u.split(roles,caps)
    require(len(dr)==2 and len(rr)==4 and len(dc)>=3 and dc[0].need.binding==u.dev.planmod.BINDING and dc[1].need.binding==rec.pub.BINDING and all(n.need.binding==rec.ci.BINDING for n in dc[2:]) and u.passed(dc),'UNSUPPORTED_DEVELOPMENT_PREFIX')
    bound=auth._verified_prefix(ev,dr,dc)
    # Re-derive the exact approved, published config; do not trust report config_sha256.
    plan=auth._plan(dr,ev); files=plan['files']; require(len(files)==1 and files[0]['path']==t.CONFIG_PATH,'CONFIG_PUBLICATION_SCOPE')
    raw=files[0]['content'].encode('utf-8'); config_hash=sha(raw)
    pub=dc[1].outcome.observation; head=dc[-1].outcome.observation['scope']['head_sha']
    blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
    require(files[0]['sha256']==config_hash and pub['head_sha']==head and [dict(x) for x in pub['files']]==[dict(path=t.CONFIG_PATH,blob=blob)],'CONFIG_PUBLICATION_IDENTITY')
    scope=t.TDNRScope(head,raw)
    reservations={r['request_id']:r for r in status['reservations']}
    require(len(reservations)==len(status['reservations']) and set(reservations)=={r.request_id for r in roles}|{n.need.need_id for n in caps},'RESERVATION_COVERAGE')
    for kind,role_id,conv,parent in [('worker',p.WORKER,grant.worker_conversation,grant.worker_parent),('controller',p.CONTROLLER,grant.controller_conversation,grant.controller_parent)]:
        for role in roles:
            if role.run.binding.role_id==role_id:
                turn=auth._turn(role,ev,kind,conv,parent); parent=turn.assistant_message_id
                # Recompute the historical role context from the exact preceding prefix.
                auth.provider.role_text(role.output_text)
                u.UnifiedContext(store,wid,auth.provider).resolve(role.run.context)
    require(all(p.decision(auth.provider.role_text(roles[i+1].output_text),roles[i].output_text) for i in (0,2,4)),'CONTROLLER_REVIEW_CHANGED')
    recovery=rec.ReceiptRecovery(auth)
    require(dict(dc[0].need.parameters)==u.dev.plan_params(dr) and dc[0].outcome.observation['plan_sha256']==plan['plan_sha256'] and dict(dc[0].outcome.observation['source'])==u.dev.plan_params(dr),'PLAN_LINEAGE_CHANGED')
    recovery.reservation('plan',dc[0].need.need_id,dc[0].need.need_digest,plan['plan_sha256'])
    # Existing receipt verifiers cannot dispatch; all these Needs already have canonical Outcomes.
    for n in caps:
        if n.need.binding in (rec.pub.BINDING,rec.ci.BINDING,rec.d.BINDING,rec.o.BINDING,rec.a.BINDING):
            hand=project_capability_handoff(ev,n.need.need_id)
            require(hand is not None,'MISSING_CAPABILITY_HANDOFF')
            recovery.capability(ev,CapabilityNeedSnapshot(n.need,CapabilityNeedState.PENDING,None),hand)
    refs=project_artifact_refs(ev); require(len(refs)==2,'ARTIFACT_REF_COUNT')
    reports=[]; lineage=[]; used=[]; covered=[]
    for i in (0,2):
        worker,controller=rr[i:i+2]; choice=p.worker_choice(auth.provider.role_text(worker.output_text),bound)
        require(choice is not None and choice not in used,'RESEARCH_CHOICE_REUSED'); used.append(choice)
        segment=[n for n in rc if n.need.start_revision>controller.run.start_revision and (i==2 or n.need.start_revision<rr[2].run.start_revision)]
        covered.extend(segment)
        require(len(segment)>=4 and segment[0].need.binding==rec.d.BINDING and all(n.need.binding==rec.o.BINDING for n in segment[1:-2]) and segment[-2].need.binding==rec.a.BINDING and segment[-1].need.binding==u.research.report.BINDING,'RESEARCH_SEGMENT_SHAPE')
        dispatch,terminal,art,report=segment[0],segment[-3],segment[-2],segment[-1]
        dob=dispatch.outcome.observation; tob=terminal.outcome.observation; aob=art.outcome.observation; rob=report.outcome.observation
        require(dict(dispatch.need.parameters)==bound.candidates[choice] and dict(dob['scope'])==bound.candidates[choice] and dob['run_identity_verified'] is True,'DISPATCH_SCOPE_CHANGED')
        inputs=strict_json(dob['scope']['inputs_json'].encode(),4096); mode=inputs['mode']
        require(inputs['source_sha']==head and tob['terminal'] is True and dict(tob['run'])=={'status':'completed','conclusion':'success'} and tob['jobs_observed'] is True and len(tob['jobs'])==1 and tob['jobs'][0]['name']=='evaluate' and tob['jobs'][0]['status']=='completed' and tob['jobs'][0]['conclusion']=='success','RUN_NOT_SUCCESSFUL')
        expected_obs=dict(dispatch_need_id=dispatch.need.need_id,dispatch_outcome_id=dispatch.outcome.outcome_id,dispatch_outcome_digest=dispatch.outcome.outcome_digest,repository=REPO,run_id=dob['run_id'],run_attempt=dob['run_attempt'])
        require(all(dict(n.outcome.observation['scope'])==expected_obs and dict(n.outcome.observation['dispatch_scope'])==dict(dob['scope']) for n in segment[1:-2]),'OBSERVATION_RUN_LINEAGE')
        require(all(n.outcome.observation['terminal'] is False for n in segment[1:-3]),'EARLY_TERMINAL_OBSERVATION')
        expected_art=dict(observation_need_id=terminal.need.need_id,observation_outcome_id=terminal.outcome.outcome_id,observation_outcome_digest=terminal.outcome.outcome_digest,repository=REPO,run_id=dob['run_id'],run_attempt=dob['run_attempt'],artifact_name=ARTIFACT_NAME,max_archive_bytes=bound.max_archive_bytes,max_uncompressed_bytes=bound.max_uncompressed_bytes,max_members=bound.max_members)
        require(dict(art.need.parameters)==expected_art and dict(aob['scope'])==expected_art and dict(aob['dispatch_scope'])==dict(dob['scope']),'ARTIFACT_RUN_LINEAGE')
        require(dict(report.need.parameters)==u.research.report_params(art) and dict(rob['source'])==dict(report.need.parameters) and rob['kind']=='verified-local-report' and rob['scientific_validity_verified'] is False and rob['completion_authorized'] is False,'REPORT_LINEAGE_CHANGED')
        report_hand=project_capability_handoff(ev,report.need.need_id)
        require(report_hand is not None and report_hand.host_id==u.research.report.HOST_ID and report.outcome.attempt_id=='local-report:'+report_hand.handoff_id and report.outcome.attempt_digest==p.sha(p.canonical(dict(need=report.need.need_digest,handoff=report_hand.handoff_digest))),'REPORT_HANDOFF_CHANGED')
        recovery.reservation('report',report.need.need_id,report.need.need_digest,p.sha(p.canonical(dict(report.need.parameters))))
        artref=ArtifactRef.from_dict(aob['artifact_ref']); require(artref in refs,'ARTIFACT_REF_MISSING')
        require(aob['metadata']['name']==ARTIFACT_NAME and aob['artifact_bytes_verified'] is True and len(aob['members'])==1 and aob['members'][0]['path']=='report.json','ARTIFACT_LAYOUT')
        art_scope=rec.a.ArtifactEvidenceScope(work_id=wid,need_digest=art.need.need_digest,store_path=grant.store_path,**dict(art.need.parameters))
        port=rec.a.GitHubArtifactEvidencePort(store=store,scope=art_scope,api=rec.NoRemote())
        request=CapabilityHostRequest(need=CapabilityNeedSnapshot(art.need,CapabilityNeedState.PENDING,None),handoff=project_capability_handoff(ev,art.need.need_id))
        _,archive,_=port._paths(request); raw_zip=read_bounded(archive,art_scope.max_archive_bytes)
        require(sha(raw_zip)==artref.content_sha256 and len(raw_zip)==artref.size_bytes,'ARTIFACT_BYTES_CHANGED')
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as z:
            info=z.infolist(); require(len(info)==1 and info[0].filename=='report.json' and 0<info[0].file_size<=8192,'REPORT_ZIP_LAYOUT'); data=z.read(info[0])
        require(sha(data)==rob['report_sha256']==aob['members'][0]['sha256'] and len(data)==aob['members'][0]['bytes'] and data==rob['report_json_text'].encode('utf-8'),'REPORT_CANONICAL_BYTES_CHANGED')
        reports.append(ReportInput(mode,dob['run_id'],dob['run_attempt'],rob['report_sha256'],data))
        lineage.append(dict(mode=mode,run_id=dob['run_id'],run_attempt=dob['run_attempt'],dispatch_outcome_id=dispatch.outcome.outcome_id,dispatch_outcome_digest=dispatch.outcome.outcome_digest,terminal_outcome_id=terminal.outcome.outcome_id,terminal_outcome_digest=terminal.outcome.outcome_digest,artifact_outcome_id=art.outcome.outcome_id,artifact_outcome_digest=art.outcome.outcome_digest,artifact_id=artref.artifact_id,artifact_sha256=artref.content_sha256,github_artifact_id=aob['metadata']['id'],report_outcome_id=report.outcome.outcome_id,report_outcome_digest=report.outcome.outcome_digest,report_sha256=sha(data)))
    require(covered==list(rc) and len({x['artifact_id'] for x in lineage})==len({x['github_artifact_id'] for x in lineage})==2,'UNEXPECTED_RESEARCH_EFFECTS')
    result=t.TDNR02AValidator(scope).validate(tuple(reports))
    final=auth.status(); require(store.events(wid)==ev and store.snapshot(wid)==snap and all(final[k]==status[k] for k in ('goal_digest','revoked','reservations')),'AUDIT_SOURCE_CHANGED')
    body=dict(schema='codexia.dw864a.validated-source.v1',source=dict(work_id=wid,work_digest=grant.work_digest,revision=snap.revision,last_event_digest=snap.last_event_digest,pack_digest=grant.pack_digest,goal_digest=grant.digest,grant_revoked=True,pr_number=pub['pr_number'],plan_sha256=plan['plan_sha256'],ci_outcome_id=dc[-1].outcome.outcome_id,ci_outcome_digest=dc[-1].outcome.outcome_digest,required_checks_verified=False),lineage=lineage,validation=result,source_mutated=False,completion_authorized=False)
    return {**body,'evidence_sha256':digest(body)}


def audit_session(root):
    root=Path(root).resolve(strict=True)
    with rt.owner(root):
        session,auth=rt.open_authority(root)
        ro=ReadOnlyStore(auth.store.path,existing=True)
        return audit_authority(u.UnifiedAuthority(ro,auth.provider,auth.grant))


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--root',type=Path,required=True); parser.add_argument('--output',type=Path,required=True); args=parser.parse_args()
    root=args.root.resolve(strict=True); dest=args.output.resolve()
    require(not dest.is_relative_to(root) and dest.parent.is_dir() and not dest.exists() and not args.output.is_symlink(),'OUTPUT_MUST_BE_NEW_OUTSIDE_SOURCE')
    result=audit_session(root)
    rt.write_new(dest,result)
    print('EVIDENCE_SHA256='+result['evidence_sha256'])
    print('OUTPUT_FILE_SHA256='+sha(dest.read_bytes()))
    print('WORK_ID='+result['source']['work_id']+'; REVISION='+str(result['source']['revision']))
    for x in result['validation']['summaries']:
        if x['reference']=='baseline' and x['window']=='all_windows':
            print(canonical(x))
    print('DW864A_SOURCE_EVIDENCE_PASS; REPORTS=2; SOURCE_MUTATIONS=0; MODEL_SENDS=0; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0; SCIENTIFIC_SIGNOFF=NO; WORK_COMPLETION=NO')

if __name__=='__main__': main()

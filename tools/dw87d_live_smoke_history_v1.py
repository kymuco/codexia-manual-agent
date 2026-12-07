"""Readback of the exact revoked DW854 source. No send, admission, or replay.
Historical role text is data, never reparsed as a new proposal.
"""
import argparse, os, json, io, zipfile
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tools import dw85_standalone_driver_v1 as rt
from tools import dw87d_smoke_profile_v1 as smoke
from tools.dw87d_live_smoke_evidence_v1 import request
from tools import dw84_unified_research_v1 as u

require=smoke.require
WID='b11af66e-c583-4898-9aa2-f51b1a13a64d'
GRANT='0006b2de7f57e65d065aa5ba375b452b7229adc5556cd7b7db6d27e65eed5c73'
HEAD='4d070bddf047fa646cc3865e8614496eba099668'
RUNS={'negative':46246989696,'positive':46247102595}
PROPOSAL='8a9f7fdaf6390440938d614ee8ebfc0cce811704f0b01f6c3a1e674ce3070602'

def reconstruct(root):
    root=Path(root).resolve(strict=True)
    with rt.owner(root):
        return _reconstruct(root)

def _reconstruct(root):
    session,auth=rt.open_authority(root); store=auth.store; grant=auth.grant; provider=auth.provider; wid=grant.work_id
    require(wid==WID and grant.digest==GRANT,'HISTORY_IDENTITY_CHANGED')
    native=auth.status(); require(native['revoked'] is True and len(native['reservations'])==20,'HISTORY_GRANT_NOT_REVOKED_OR_CHANGED')
    snap=store.snapshot(wid); ev=auth._view(active=False)
    require(snap.revision==len(ev)==70 and snap.state is u.WorkState.ACTIVE,'HISTORY_FRONTIER_CHANGED')
    roles=u.project_role_runs(ev); caps=u.project_capability_needs(ev)
    require(len(roles)==6 and len(caps)==14 and all(x.state is u.RoleRunState.COMPLETED for x in roles) and all(x.state is u.CapabilityNeedState.SUCCEEDED for x in caps),'HISTORY_INCOMPLETE')
    require(u.p.sha(roles[0].output_text)==PROPOSAL,'HISTORY_PROPOSAL_CHANGED')
    require(provider.scope.repository==smoke.REPO and provider.scope.base_branch=='main' and provider.scope.base_sha==smoke.BASE and tuple(provider.scope.paths)==(smoke.PATH,),'HISTORY_SCOPE_CHANGED')
    dr,dc,rr,rc=u.split(roles,caps)
    require(u.passed(dc) and len(dr)==2 and len(rr)==4 and rc[-1].need.binding==u.research.report.BINDING,'HISTORY_ROUND_SHAPE')
    last=dc[-1]; ob=last.outcome.observation
    require(ob['scope']['head_sha']==HEAD,'HISTORY_CI_HEAD_CHANGED')
    plan_sha=dc[0].outcome.observation['plan_sha256']; plan_path,receipt_path,_=u.r.gate._state_paths(auth.directory,plan_sha)
    require(ob['gate_plan_file_sha256']==sha256(plan_path.read_bytes()).hexdigest() and ob['gate_publication_receipt_sha256']==sha256(receipt_path.read_bytes()).hexdigest(),'HISTORY_CI_SOURCE_BYTES_CHANGED')
    scope=u.ci.ObservationScope(work_id=wid,need_digest=last.need.need_digest,**dict(last.need.parameters))
    auth._reserved('observe',last,u.p.sha(u.p.canonical(asdict(scope))))
    require(u.ci.GitHubCIObservationPort(store=store,scope=scope,gate_directory=auth.directory,api=None).recover(request(ev,last))==last,'HISTORY_CI_RECEIPT_CHANGED')
    for n in dc:
        kind=next((k for mod,k in ((u.dev.planmod,'plan'),(u.r.pub,'publish'),(u.ci,'observe')) if n.need.binding==mod.BINDING),None)
        require(kind is not None,'HISTORY_DEVELOPMENT_SCOPE'); auth._reserved(kind,n)
    bound=provider.bound_probe(dc); turns=[]; anchors={}
    for role_id,kind,conversation,parent in ((u.p.WORKER,'worker',grant.worker_conversation,grant.worker_parent),(u.p.CONTROLLER,'controller',grant.controller_conversation,grant.controller_parent)):
        for role in roles:
            if role.run.binding.role_id==role_id:
                turn=auth._turn(role,ev,kind,conversation,parent)
                turns.append(dict(role_id=role_id,request_id=role.request_id,assistant_message_id=turn.assistant_message_id,response_sha256=turn.response_sha256,conversation_id=conversation))
                parent=turn.assistant_message_id
        anchors[kind]=dict(conversation_id=conversation,parent_message_id=parent)
    reports=[]; consumed=[]
    for i in range(2):
        w,c=rr[2*i:2*i+2]
        end=rr[2*i+2].run.start_revision if 2*i+2<len(rr) else snap.revision+1
        seg=[n for n in rc if c.run.start_revision<n.need.start_revision<end]
        require(len(seg)>=4 and seg[0].need.binding==u.d.BINDING and seg[-2].need.binding==u.a.BINDING and seg[-1].need.binding==u.research.report.BINDING and all(n.need.binding==u.o.BINDING for n in seg[1:-2]),'HISTORY_ROUND_SHAPE')
        consumed.extend(seg); dispatch=seg[0]; dp=dict(dispatch.need.parameters); inp=json.loads(dp['inputs_json']); mode=inp['mode']
        require(mode in smoke.MODES and dp in bound.candidates and inp=={'mode':mode,'source_sha':HEAD},'HISTORY_CANDIDATE_CHANGED')
        choice=smoke.MODES.index(mode); expected=smoke.candidates()[choice]; expected['inputs_json']=u.p.canonical(inp)
        require(dp==expected,'HISTORY_CANDIDATE_SCOPE_CHANGED')
        dg=u.d.DispatchGrant(work_id=wid,need_digest=dispatch.need.need_digest,store_path=grant.store_path,expires_unix=grant.expires_unix,**dp)
        auth._reserved('dispatch',dispatch,dg.digest)
        dport=u.research.DistinctDispatchPort(store=store,grant=dg,approved_digest=dg.digest,api=None); req=request(ev,dispatch)
        require(all(f.is_file() and not f.is_symlink() for f in dport._paths(req)) and dport.recover(req)==dispatch,'HISTORY_DISPATCH_CHANGED')
        for obs in seg[1:-2]:
            scope=u.o.RunObservationScope(work_id=wid,need_digest=obs.need.need_digest,store_path=grant.store_path,**dict(obs.need.parameters))
            require(scope.dispatch_need_id==dispatch.need.need_id,'HISTORY_OBSERVATION_SOURCE')
            auth._reserved('observe',obs,u.p.sha(u.p.canonical(asdict(scope))))
            require(u.o.GitHubRunObservationPort(store=store,scope=scope,api=None).recover(request(ev,obs))==obs,'HISTORY_OBSERVATION_CHANGED')
        art,report=seg[-2:]; scope=u.a.ArtifactEvidenceScope(work_id=wid,need_digest=art.need.need_digest,store_path=grant.store_path,**dict(art.need.parameters))
        require(scope.observation_need_id==seg[-3].need.need_id,'HISTORY_ARTIFACT_SOURCE')
        auth._reserved('artifact',art,u.p.sha(u.p.canonical(asdict(scope))))
        port=u.a.GitHubArtifactEvidencePort(store=store,scope=scope,api=None); req=request(ev,art)
        require(port.recover(req)==art,'HISTORY_ARTIFACT_CHANGED')
        ref=u.ArtifactRef.from_dict(art.outcome.observation['artifact_ref']); require(ref in u.project_artifact_refs(ev),'HISTORY_ARTIFACT_UNREGISTERED')
        _,archive,_=port._paths(req)
        with archive.open('rb') as f: raw=f.read(scope.max_archive_bytes+1)
        ob=art.outcome.observation; meta=ob['metadata']
        require(len(raw)==meta['bytes'] and sha256(raw).hexdigest()==meta['sha256'],'HISTORY_ARCHIVE_CHANGED')
        members=[x for x in ob['members'] if x['path']=='report.json']; require(len(members)==1 and 0<members[0]['bytes']<=8192,'HISTORY_REPORT_SIZE')
        with zipfile.ZipFile(io.BytesIO(raw)) as z: data=z.read('report.json')
        dig=sha256(data).hexdigest(); text=data.decode('utf-8')
        require(len(data)==members[0]['bytes'] and dig==members[0]['sha256'],'HISTORY_REPORT_BYTES')
        params=u.research.report_params(art); rob=report.outcome.to_dict()['observation']
        require(dict(report.need.parameters)==params and rob==dict(kind='verified-local-report',source=params,report_json_text=text,report_sha256=dig,scientific_validity_verified=False,completion_authorized=False),'HISTORY_REPORT_OUTCOME_CHANGED')
        auth._reserved('report',report,u.p.sha(u.p.canonical(params)))
        run=dispatch.outcome.observation; rid=run['run_id']; attempt=run['run_attempt']
        require(rid==RUNS[mode] and attempt==1,'HISTORY_RUN_CHANGED')
        reports.append(dict(choice=choice,source_sha=HEAD,workflow_head_sha=dp['head_sha'],workflow_sha256=dp['workflow_sha256'],run_id=rid,run_attempt=attempt,artifact_sha256=meta['sha256'],report_sha256=dig,report_json_text=text))
    require(consumed==list(rc) and store.snapshot(wid)==snap and store.events(wid)==ev and auth.status()==native,'HISTORY_FRONTIER_CHANGED')
    metrics=smoke.validate_pair(reports)
    require(all(m['exact_match'] for m in metrics.values()),'HISTORY_EXPECTED_ZERO_ERROR_CHANGED')
    rt.check_live_settings(session['config']['transport'])
    body=dict(schema='codexia.dw87d.smoke-history.v1',work_id=wid,revision=snap.revision,grant_digest=grant.digest,session_digest=session['session_digest'],source_head=HEAD,pack_digest=grant.pack_digest,source_grant_revoked=True,roles=turns,anchors=anchors,reports=reports,metrics=metrics,comparison_catalog=smoke.comparison_catalog(metrics),authority='none; historical evidence only',historical_semantic_review_replayed=False,execution_authorized=False,work_completion=False)
    return {**body,'basis_sha256':u.p.sha(u.p.canonical(body))}

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',type=Path,default=Path(os.environ.get('LOCALAPPDATA','.'))/'Codexia/smokes/dw854_live_unified_v1'); a=p.parse_args()
    print(json.dumps(reconstruct(a.root),indent=2)); print('DW87D_SMOKE_HISTORY_PASS; MODEL_SENDS=0; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0; WORK_TRANSITIONS=0')
if __name__=='__main__': main()

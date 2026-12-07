"""DW8.6.4C.2: one separately approved native publication Work; no model or compute routes."""
from dataclasses import asdict
import argparse, base64, time
from pathlib import Path
from tools import dw86_tdnr02a_report_v1 as report, dw85_standalone_driver_v1 as rt
from tools import dw6_github_pr_gate_v1 as gate, dw83b_github_publication_v1 as pub
from tools.dw86_research_evidence_v1 import require, sha, digest, canonical
from codexia_manual_agent.work_core import Work, WorkIngressBinding
from codexia_manual_agent.workflow_core import WorkflowAdmission, WorkflowRun, WorkflowBinding, project_workflow_runs
from codexia_manual_agent.capability_core import (CapabilityAdmission, CapabilityNeed, CapabilityNeedState, CapabilityHostBridge, CapabilityHostRequest, CapabilityNeedSnapshot, project_capability_needs, project_capability_handoffs)
from codexia_manual_agent.completion_core import project_work_completion

REPO='kymuco/adaptive-reservoir'; BASE_BRANCH='codexia/dw84-development-74b172ccf262'; BASE='db28fb39458f1e847915d694b714fcb57141c128'; MAIN='c3b163a51383e222241bc417bf58ab98cd863c5c'
PATH='docs/reports/tdnr02a_exploratory_review.md'; NAME=PATH.split('/')[-1]
REVIEW_FILE='3b943c2a61d0b66df0c3333b52811979a7cffd225afea1a780e95ca8ecd7fd62'; REVIEW_RESULT='1f4530b4f8153c442c480164e2b6778e53a321c984da6cd8c7ea8ab0e46b7666'
REPORT='d9e941cad49b84678f5bb3247fc86214a0ac81ad61ccc3000adc717f69a5350e'; MANIFEST='923e8aa848ef9dec46ccd6647155e8b4bfc6e32a8fa447bdf8fcc559c1ab31b3'
SCHEMA='codexia.dw864c2.publication-session.v1'; OBJECTIVE='Publish exactly the verified TDNR-02A reviewed report as one draft PR; no merge, research dispatch, or scientific sign-off.'
BINDING=WorkflowBinding.create(workflow_id='codexia:tdnr02a-report-publication',version='1.0.0',definition_digest=digest({'operation':pub.OPERATION,'binding':pub.BINDING.binding_digest,'report':REPORT}))

def source(synthesis,export):
    data,m=report.materialize(synthesis,REVIEW_FILE,REVIEW_RESULT)
    require(sha(data)==REPORT and m['manifest_sha256']==MANIFEST and m['manifest_sha256']==digest({k:v for k,v in m.items() if k!='manifest_sha256'}) and m['research_head']==BASE and m['repository_path']==PATH and m['report_bytes']==len(data) and m['report_sha256']==REPORT and m['publication_authorized'] is False and m['completion_authorized'] is False,'PINNED_REPORT_CHANGED')
    f=export/NAME
    require(f.is_file() and not f.is_symlink() and f.stat().st_size==len(data) and f.read_bytes()==data and rt.read_json(export/'manifest.json')==m,'EXPORTED_REPORT_CHANGED')
    # Plan originates from the deterministic host renderer, not a new Worker proposal.
    payload=canonical({'base_sha':BASE,'files':[{'path':PATH,'content':data.decode('utf-8')}],'manifest_sha256':MANIFEST})
    plan=gate._make_plan(proposal_text=payload,proposal_id=m['synthesis_work_id'],proposal_sha256=sha(payload.encode()),correction_text=None,correction_id=None,correction_sha256=None,worker_conversation='6b0c1581-3610-83ed-90b7-dedf790c6b68',project='tdnr02a-report',repo=REPO,base_branch=BASE_BRANCH,title='TDNR-02A: reviewed exploratory regularization report',allowed_prefixes=('docs/reports/',))
    plan['body']='Deterministically rendered host report; not a new Worker proposal. Separate human publication approval required. Reviewed exploratory draft, not scientific sign-off. No merge or dispatch authorized.\n\nManifest SHA-256: '+MANIFEST+'\nReport SHA-256: '+REPORT+'\nReviewed result SHA-256: '+REVIEW_RESULT+'\nSource Work: '+m['source_work_id']+'\nSynthesis Work: '+m['synthesis_work_id']+'\nBase: '+BASE
    unsigned={k:v for k,v in plan.items() if k not in ('plan_sha256','branch')};plan['plan_sha256']=gate._sha256(gate._json(unsigned));plan['branch']='codexia/tdnr02a-report-'+plan['plan_sha256'][:12]
    return plan,m

def separate(root,synthesis,export):
    old=Path(rt.read_json(synthesis/'session.json')['source']).resolve(strict=True)
    require(all(not root.is_relative_to(p) and not p.is_relative_to(root) for p in (synthesis,export,old)),'PUBLICATION_ROOT_MUST_BE_SEPARATE')

def prepare(root,synthesis,export):
    root=Path(root).resolve();synthesis=Path(synthesis).resolve(strict=True);export=Path(export).resolve(strict=True);separate(root,synthesis,export)
    plan,m=source(synthesis,export);root.mkdir(parents=True,exist_ok=False)
    with rt.owner(root):
        store=rt.RuntimeStore(root/'work.sqlite3');snap=store.create(Work.create(objective=OBJECTIVE,ingress=WorkIngressBinding.create(source_namespace='standalone.report-publication',source_id=MANIFEST,payload_digest=plan['plan_sha256'])))
        w=WorkflowAdmission(store).admit_start(WorkflowRun.create(snapshot=snap,binding=BINDING));params=dict(repository=REPO,base_branch=BASE_BRANCH,base_sha=BASE,plan_sha256=plan['plan_sha256'])
        n=CapabilityNeed.create(workflow=w,snapshot=store.snapshot(w.run.work_id),binding=pub.BINDING,operation=pub.OPERATION,parameters=params);CapabilityAdmission(store).admit_need(n)
        gate._write_new(gate._state_paths(root,plan['plan_sha256'])[0],plan)
        grant=pub.PublicationGrant(work_id=w.run.work_id,need_digest=n.need_digest,store_path=str(store.path.resolve()),gate_directory=str(root),expires_unix=int(time.time())+7200,**params)
        body=dict(schema=SCHEMA,synthesis=str(synthesis),export=str(export),manifest_sha256=MANIFEST,report_sha256=REPORT,work_digest=snap.work.work_digest,need_id=n.need_id,grant=asdict(grant),grant_digest=grant.digest,max_writes=3,merge=False,dispatch=False)
        sess={**body,'session_digest':digest(body)};rt.write_new(root/'session.json',sess);return sess

def load(root):
    sess=rt.read_json(root/'session.json');require(sess['schema']==SCHEMA and sess['session_digest']==digest({k:v for k,v in sess.items() if k!='session_digest'}),'SESSION_CHANGED')
    require(sess['manifest_sha256']==MANIFEST and sess['report_sha256']==REPORT and sess['max_writes']==3 and sess['merge'] is False and sess['dispatch'] is False,'SESSION_SCOPE_CHANGED')
    synthesis=Path(sess['synthesis']).resolve(strict=True);export=Path(sess['export']).resolve(strict=True);separate(root,synthesis,export)
    plan,_=source(synthesis,export);g=pub.PublicationGrant(**sess['grant']);require(g.digest==sess['grant_digest'] and g.store_path==str(root/'work.sqlite3') and g.gate_directory==str(root) and g.parameters==dict(repository=REPO,base_branch=BASE_BRANCH,base_sha=BASE,plan_sha256=plan['plan_sha256']) and gate._read_plan(root,g.plan_sha256)==plan,'PUBLICATION_PLAN_CHANGED')
    store=rt.RuntimeStore(root/'work.sqlite3',existing=True);snap=store.snapshot(g.work_id);ev=store.events(g.work_id);runs=project_workflow_runs(ev);needs=project_capability_needs(ev)
    require(snap.work.work_digest==sess['work_digest'] and snap.work.objective==OBJECTIVE and snap.work.ingress.payload_digest==g.plan_sha256 and snap.work.ingress.source_id==MANIFEST and len(runs)==1 and runs[0].run.binding==BINDING and len(needs)==1 and project_work_completion(ev) is None,'PUBLICATION_WORK_CHANGED')
    n=needs[0];require(n.need.need_id==sess['need_id'] and n.need.need_digest==g.need_digest and n.need.binding==pub.BINDING and n.need.operation==pub.OPERATION and dict(n.need.parameters)==g.parameters,'PUBLICATION_NEED_CHANGED')
    return sess,store,g,n,plan

def endpoint(s):return gate._endpoint(REPO,s)

def frontier(api):
    require(gate._get_head(api,REPO,'main')==MAIN and gate._get_head(api,REPO,BASE_BRANCH)==BASE,'RESEARCH_FRONTIER_MOVED')
    p=api.call('GET',endpoint('pulls/71'))
    require(p.get('number')==71 and p.get('state')=='open' and p.get('draft') is True and p.get('merged_at') is None and p['head']['ref']==BASE_BRANCH and p['head']['sha']==BASE and p['base']['ref']=='codexia/adaptive-reservoir-d3d740f961fb' and p['base']['sha']=='bb45fd76fac81fdcacc8f1bbf33301de9a97eed4' and all(p[k]['repo']['full_name']==REPO for k in ('head','base')),'SOURCE_PR_CHANGED')

class GuardedApi:
    def __init__(self,api,root,sess,*,read_only=False):self.api=api;self.root=root;self.sess=sess;self.writes=0;self.read_only=read_only
    def call(self,method,ep,body=None,*,not_found=False):
        require(ep.startswith('repos/'+REPO+'/'),'REPO_SCOPE')
        if method!='GET':
            require(not self.read_only and method in ('POST','PUT') and self.writes<3 and not (self.root/'revoked.json').exists() and time.time()<self.sess['grant']['expires_unix'] and rt.read_json(self.root/'approval.json')=={'session_digest':self.sess['session_digest']},'PUBLICATION_INACTIVE')
            frontier(self.api);require(time.time()<self.sess['grant']['expires_unix'],'PUBLICATION_EXPIRED');self.writes+=1
        return self.api.call(method,ep,body,not_found=not_found)

def verify(api,plan,n):
    require(n.state is CapabilityNeedState.SUCCEEDED,'PUBLICATION_NOT_SUCCEEDED');o=n.outcome.observation;head=o['head_sha'];num=o['pr_number'];frontier(api)
    p=api.call('GET',endpoint('pulls/'+str(num)));require(p['number']==num and p['state']=='open' and p['draft'] is True and p['merged_at'] is None and p['title']==plan['title'] and p['body']==plan['body'] and p['head']['sha']==head and p['head']['ref']==plan['branch'] and p['base']['sha']==BASE and p['base']['ref']==BASE_BRANCH and all(p[k]['repo']['full_name']==REPO for k in ('head','base')),'REPORT_PR_CHANGED')
    c=api.call('GET',endpoint('git/commits/'+head));require(c['sha']==head and [x['sha'] for x in c['parents']]==[BASE],'REPORT_COMMIT_PARENT_CHANGED')
    f=api.call('GET',endpoint('contents/'+PATH+'?ref='+head));require(f['path']==PATH and f['type']=='file' and f['encoding']=='base64' and f['sha']==pub.blob_sha(plan['files'][0]['content']) and base64.b64decode(''.join(f['content'].split()),validate=True)==plan['files'][0]['content'].encode(),'REPORT_BYTES_CHANGED')
    require(gate._get_head(api,REPO,plan['branch'])==head,'REPORT_BRANCH_MOVED');frontier(api)
    return dict(pr_number=num,url=o['url'],branch=plan['branch'],head_sha=head,base_sha=BASE,report_sha256=REPORT,manifest_sha256=MANIFEST,publication_outcome_digest=n.outcome.outcome_digest,ci_verified=False,completion_authorized=False)

def run(root,action,api=None,approve=input):
    root=Path(root).resolve(strict=True)
    with rt.owner(root):
        sess,store,g,n,plan=load(root);ev=store.events(g.work_id);handoff=next((h for h in project_capability_handoffs(ev) if h.need_id==n.need.need_id),None);approval=root/'approval.json';revoked=root/'revoked.json'
        if action=='status':return dict(session=sess,revision=store.snapshot(g.work_id).revision,need_state=n.state.value,handoff=handoff is not None,approved=approval.exists(),revoked=revoked.exists(),verified=rt.read_json(root/'published.json') if (root/'published.json').exists() else None)
        api=api or gate.GhApi();guard=GuardedApi(api,root,sess,read_only=action!='apply')
        port=pub.GitHubDraftPublicationPort(store=store,grant=g,approved_digest=g.digest,api=guard)
        if action=='apply':
            require(not approval.exists() and not revoked.exists() and handoff is None and n.state is CapabilityNeedState.PENDING and time.time()<g.expires_unix,'PUBLICATION_ALREADY_ADMITTED_OR_INACTIVE')
            frontier(api);gate._check_remote_preconditions(api,plan)
            token='PUBLISH '+sess['session_digest'][:12];print(canonical({'session_digest':sess['session_digest'],'plan_sha256':g.plan_sha256,'branch':plan['branch'],'report_sha256':REPORT,'max_writes':3,'merge':False,'dispatch':False}));require(approve('Type '+token+': ').strip()==token,'NOT_APPROVED')
            require(load(root)[0]==sess and time.time()<g.expires_unix,'PUBLICATION_APPROVAL_FRONTIER_CHANGED');frontier(api);gate._check_remote_preconditions(api,plan);rt.write_new(approval,{'session_digest':sess['session_digest']})
            n=CapabilityHostBridge(store).dispatch_once(n,port)
        elif action=='recover':
            require(rt.read_json(approval)=={'session_digest':sess['session_digest']} and handoff is not None,'NO_ADMITTED_PUBLICATION')
            n=port.recover(CapabilityHostRequest(handoff=handoff,need=CapabilityNeedSnapshot(n.need,CapabilityNeedState.PENDING,None)))
        else:raise ValueError(action)
        result=verify(api,plan,n);path=root/'published.json'
        result={**result,'session_digest':sess['session_digest'],'work_id':g.work_id,'revision':store.snapshot(g.work_id).revision,'grant_digest':g.digest}
        if path.exists():require(rt.read_json(path)==result,'PUBLICATION_RECEIPT_CHANGED')
        else:rt.write_new(path,result)
        if not revoked.exists():rt.write_new(revoked,{'session_digest':sess['session_digest']})
        print('DW864C2_PUBLICATION_VERIFIED; GITHUB_WRITES='+str(guard.writes)+'; MODEL_SENDS=0; EXPERIMENT_DISPATCHES=0; MERGES=0; CI_VERIFIED=NO; WORK_COMPLETION=NO');return result

def main():
    a=argparse.ArgumentParser();a.add_argument('action',choices=['prepare','apply','status','recover']);a.add_argument('--root',type=Path,required=True);a.add_argument('--synthesis',type=Path);a.add_argument('--export',type=Path);x=a.parse_args()
    try:
        require(x.root.resolve().name=='dw864c2_tdnr02a_publication_v1','FIXED_PUBLICATION_EPOCH_REQUIRED')
        value=prepare(x.root,x.synthesis,x.export) if x.action=='prepare' else run(x.root,x.action);print(canonical(value))
        if x.action=='prepare':print('DW864C2_PREPARED; MODEL_SENDS=0; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0')
    except Exception:print('DW864C2_STOPPED; NO AUTOMATIC REPLAY; CHECK STATUS',flush=True);raise
if __name__=='__main__':main()

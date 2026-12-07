"""DW89 research execution primitives for canonical Work. Trusted host only.
No Program lifecycle. One dispatch intent per exact campaign; no POST retry.
The new canonical host admits fixture transport only until live acceptance.
"""
import base64
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import stat
import time
from urllib.parse import urlencode
from urllib.request import Request

from tools import dw89_program_v1 as j, dw89_short_protocol_v1 as science, dw89_remote_entry_v1 as entry, dw89_deployment_v1 as deployment, dw88_research_remote_v1 as previous, dw87e_regime_workflow_v1 as workflow, dw87e_regime_campaign_v1 as campaign, dw92b_preparation_ports_v1 as prep

check=j.require
MODEL_STEPS=49152
DEPLOYMENT_FIELDS={'head','workflow_id','workflow_sha256','audit_sha256'}

def deployment_identity(value):
    check(type(value) is dict and DEPLOYMENT_FIELDS<=set(value),'RESEARCH_DEPLOYMENT')
    out={k:value[k] for k in DEPLOYMENT_FIELDS}
    check(prep.hex40(out['head']) and workflow.positive_int(out['workflow_id']) and j.hex64(out['workflow_sha256']) and j.hex64(out['audit_sha256']),'RESEARCH_DEPLOYMENT_IDENTITY')
    return out

def request_identity(params,scope):
    check(type(params) is dict and set(params)=={'work_id','profile_sha256','plan','trace_sha256'} and j.hex64(params['profile_sha256']) and j.hex64(params['trace_sha256']),'RESEARCH_REQUEST_FIELDS')
    from tools.dw92b_execution_ports_v1 import branch_for
    branch_for(params['work_id']);plan=science.check_plan(params['plan']);check(plan['cycle'] in (0,1),'RESEARCH_CYCLE')
    check(deployment_identity(scope)==scope,'RESEARCH_DEPLOYMENT_SCOPE')
    return j.digest(dict(request=params,deployment=scope))

def expected_identity(params,scope,rid):
    check(workflow.positive_int(rid),'RESEARCH_RUN_ID')
    return dict(campaign_id=request_identity(params,scope),head=scope['head'],run_id=rid,attempt=1,audit_sha256=scope['audit_sha256'],workflow_sha256=scope['workflow_sha256'])

def verify_run(row,params,scope,rid,*,complete):
    ident=expected_identity(params,scope,rid)
    check(row['id']==rid and row['workflow_id']==scope['workflow_id'] and row['run_attempt']==1 and row['head_sha']==scope['head'] and row['head_branch']=='main' and row['event']=='workflow_dispatch' and row['path'] in (deployment.WORKFLOW,deployment.WORKFLOW+'@refs/heads/main') and row['display_title']=='DW89 Short '+ident['campaign_id'],'RESEARCH_RUN_BINDING')
    check(row['repository']['id']==row['head_repository']['id']==workflow.REPO_ID and row['actor']['login']==row['triggering_actor']['login']==workflow.ACTOR,'RESEARCH_RUN_ACTOR')
    if complete:check(row['status']=='completed' and row['conclusion']=='success','RESEARCH_RUN_NOT_SUCCESS')
    return dict(identity=ident,workflow_id=scope['workflow_id'],repository_id=workflow.REPO_ID,actor=workflow.ACTOR,event='workflow_dispatch',status=row['status'],conclusion=row['conclusion'])

def verify_jobs(value,rid,head):
    check(value['total_count']==len(value['jobs'])==1,'RESEARCH_JOB_COUNT');row=value['jobs'][0]
    check(row['name']=='short' and row['run_id']==rid and row['head_sha']==head and row['status']=='completed' and row['conclusion']=='success','RESEARCH_JOB_IDENTITY')
    steps=[dict(name=s['name'],status=s['status'],conclusion=s['conclusion']) for s in row['steps']];by_name={x['name']:x for x in steps}
    check(len(steps)==len(by_name)<=100 and all(s in by_name and by_name[s]['status']=='completed' and by_name[s]['conclusion']=='success' for s in deployment.STEPS),'RESEARCH_JOB_STEPS')
    return dict(name='short',run_id=rid,head=head,steps=steps,conclusion='success')

def verify_artifact(value,rid,head):
    check(value['total_count']==len(value['artifacts'])==1,'RESEARCH_ARTIFACT_COUNT');row=value['artifacts'][0];r=row['workflow_run']
    check(row['name']=='dw89-short-evidence' and row['expired'] is False and workflow.positive_int(row['id']) and type(row['size_in_bytes']) is int and 0<row['size_in_bytes']<=workflow.MAX_ZIP and type(row['digest']) is str and row['digest'].startswith('sha256:') and j.hex64(row['digest'][7:]),'RESEARCH_ARTIFACT_META')
    check(r['id']==rid and r['repository_id']==r['head_repository_id']==workflow.REPO_ID and r['head_branch']=='main' and r['head_sha']==head,'RESEARCH_ARTIFACT_SOURCE')
    return dict(id=row['id'],sha256=row['digest'][7:],size=row['size_in_bytes'])

def verify_archive(params,scope,rid,meta,raw):
    ident=expected_identity(params,scope,rid);plan=params['plan']
    check(type(meta) is dict and set(meta)=={'id','sha256','size'} and workflow.positive_int(meta['id']) and j.hex64(meta['sha256']) and type(meta['size']) is int and type(raw) is bytes and 0<len(raw)==meta['size']<=workflow.MAX_ZIP and hashlib.sha256(raw).hexdigest()==meta['sha256'],'RESEARCH_ARCHIVE_HASH')
    files=previous.read_zip(raw);trace=workflow.parse_exact(files['trace.json']);online=workflow.parse_exact(files['online.json']);result=science.score(plan,trace)
    check(files==entry.manifest(plan,trace,online,ident,result),'RESEARCH_EVIDENCE_RECOMPUTATION')
    check(result['assessment'] in ('hypothesis_pass','hypothesis_fail') and len(result['checks'])==16+sum(2*(len(x)-1) for x in plan['schedules']),'RESEARCH_GATE_COUNT')
    verification=workflow.parse_exact(files['manifest.json'])['verification'];check(verification['model_steps']==MODEL_STEPS,'RESEARCH_MODEL_STEPS')
    out=dict(schema='codexia.dw92b.research-verified.v1',identity=ident,artifact=meta,protocol_sha256=plan['protocol_sha256'],result_sha256=result['result_sha256'],assessment=result['assessment'],checks=result['checks'],aggregates=result['aggregates'],replay=verification,model_steps=MODEL_STEPS,scientific_validity_verified=False,execution_authorized=False)
    check(len(j.canonical(out).encode())<=36000,'RESEARCH_SUMMARY_LIMIT');return out

def verify_summary(params,scope,value):
    check(type(value) is dict and set(value)=={'schema','identity','artifact','protocol_sha256','result_sha256','assessment','checks','aggregates','replay','model_steps','scientific_validity_verified','execution_authorized'},'RESEARCH_SUMMARY_FIELDS')
    ident=value['identity'];check(value['schema']=='codexia.dw92b.research-verified.v1' and ident==expected_identity(params,scope,ident['run_id']) and value['protocol_sha256']==params['plan']['protocol_sha256'] and j.hex64(value['result_sha256']) and value['assessment'] in ('hypothesis_pass','hypothesis_fail'),'RESEARCH_SUMMARY_BINDING')
    meta=value['artifact'];check(type(meta) is dict and set(meta)=={'id','sha256','size'} and workflow.positive_int(meta['id']) and j.hex64(meta['sha256']) and type(meta['size']) is int and 0<meta['size']<=workflow.MAX_ZIP,'RESEARCH_SUMMARY_ARTIFACT')
    checks=value['checks'];check(type(checks) is dict and len(checks)==16+sum(2*(len(x)-1) for x in params['plan']['schedules']) and all(type(x) is bool for x in checks.values()) and (value['assessment']=='hypothesis_pass')==all(checks.values()),'RESEARCH_SUMMARY_GATES')
    check(value['model_steps']==MODEL_STEPS and value['replay']['model_steps']==MODEL_STEPS and value['scientific_validity_verified'] is False and value['execution_authorized'] is False and type(value['aggregates']) is list and len(j.canonical(value).encode())<=36000,'RESEARCH_SUMMARY_SCOPE');return value

class Port:
    """Effect adapter uses only trusted typed methods; no model-provided URL or code.
    Archive retention is separate from WorkStore; seal re-reads exact bytes.
    """
    def __init__(self,scope,api,root,*,created,expires,polls=160,sleep=time.sleep):
        check(deployment_identity(scope)==scope and type(polls) is int and 1<=polls<=160,'RESEARCH_PORT_SCOPE');self.scope=scope;self.api=api;self.root=Path(root).resolve(strict=True);check(self.root.is_dir(),'RESEARCH_ARCHIVE_ROOT');self.created=created;self.expires=expires;self.polls=polls;self.sleep=sleep
    def path(self,params):return self.root/('dw92b-research-'+request_identity(params,self.scope)+'.zip')
    def read(self,params,value):
        path=self.path(params);info=path.lstat();check(stat.S_ISREG(info.st_mode) and not (getattr(info,'st_file_attributes',0)&0x400) and info.st_size<=workflow.MAX_ZIP,'RESEARCH_ARCHIVE_PATH')
        raw=path.read_bytes();expected=verify_archive(params,self.scope,value['identity']['run_id'],value['artifact'],raw);check(j.canonical(expected)==j.canonical(value),'RESEARCH_ARCHIVE_CHANGED');return expected
    def execute(self,params,*,guard,checkpoint):
        scope=self.scope;cid=request_identity(params,scope);path=self.path(params)
        check(not path.exists() and not path.is_symlink(),'RESEARCH_ARCHIVE_EXISTS')
        def get(fn,*args):
            for i in range(2):
                guard()
                try:return fn(*args)
                except (TimeoutError,InterruptedError):
                    if i:raise j.Blocked('RESEARCH_GET_TRANSIENT_EXHAUSTED') from None
        check(get(self.api.preflight)==scope,'RESEARCH_DEPLOYMENT_CHANGED')
        check(get(self.api.matching,cid,self.created)==[],'RESEARCH_CAMPAIGN_EXISTS')
        check(self.expires-time.time()>=2100,'RESEARCH_TIME_BUDGET')
        intent=dict(campaign_id=cid,request_sha256=j.digest(params),deployment=scope,expires=self.expires)
        checkpoint('dispatch/intent',intent);guard();rid=self.api.dispatch_once(cid,params['plan'],self.expires);check(rid is None or workflow.positive_int(rid),'RESEARCH_DISPATCH_ACK');checkpoint('dispatch/receipt',dict(campaign_id=cid,run_id=rid))
        bound=None
        for i in range(self.polls):
            rows=get(self.api.matching,cid,self.created);check(type(rows) is list and len(rows)<=1,'RESEARCH_RUN_AMBIGUOUS')
            if rows:
                row=rows[0];observed=row['id'];check(rid in (None,observed) and bound in (None,observed),'RESEARCH_RUN_CHANGED');bound=observed
                verify_run(row,params,scope,observed,complete=False)
                if row['status']=='completed':
                    run=verify_run(get(self.api.run,observed),params,scope,observed,complete=True)
                    jobs=verify_jobs(get(self.api.jobs,observed),observed,scope['head']);meta=verify_artifact(get(self.api.artifacts,observed),observed,scope['head']);raw=get(self.api.archive,meta['id'])
                    value=verify_archive(params,scope,observed,meta,raw)
                    check(verify_run(get(self.api.run,observed),params,scope,observed,complete=True)==run and verify_artifact(get(self.api.artifacts,observed),observed,scope['head'])==meta and get(self.api.preflight)==scope,'RESEARCH_READBACK_CHANGED')
                    guard();checkpoint('readback/run',run);checkpoint('readback/jobs',jobs);checkpoint('readback/artifact',meta);guard()
                    with path.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
                    guard();return self.read(params,value)
            elif bound is not None:raise j.Blocked('RESEARCH_RUN_DISAPPEARED')
            if i+1<self.polls:guard();self.sleep(15)
        raise j.Blocked('RESEARCH_POLL_LIMIT_NO_REDISPATCH')
    def verify_checkpoints(self,params,value,events,need_id):
        rows=[x['data'] for x in events if x['kind']=='checkpoint' and x['data']['key'].startswith(need_id+'/')]
        expected_keys=['dispatch/intent','dispatch/receipt','readback/run','readback/jobs','readback/artifact'];check([x['key'] for x in rows]==[need_id+'/'+k for k in expected_keys] and all(x['value_sha256']==j.digest(x['value']) for x in rows),'RESEARCH_CHECKPOINTS')
        intent,ack,run,jobs,meta=[x['value'] for x in rows];cid=request_identity(params,self.scope);rid=value['identity']['run_id']
        check(intent==dict(campaign_id=cid,request_sha256=j.digest(params),deployment=self.scope,expires=self.expires) and ack==dict(campaign_id=cid,run_id=ack['run_id']) and ack['run_id'] in (None,rid),'RESEARCH_DISPATCH_CHECKPOINT')
        check(run==dict(identity=value['identity'],workflow_id=self.scope['workflow_id'],repository_id=workflow.REPO_ID,actor=workflow.ACTOR,event='workflow_dispatch',status='completed',conclusion='success') and meta==value['artifact'],'RESEARCH_READBACK_CHECKPOINT')
        check(jobs==verify_jobs(dict(total_count=1,jobs=[dict(jobs,status='completed',head_sha=jobs['head'])]),rid,self.scope['head']),'RESEARCH_JOB_CHECKPOINT')
        return self.read(params,value)

class Dw89Transport:
    """Existing audited deployment/API, new typed dispatch boundary. Not enabled in
    the fixture-only canonical Host. Operator must use a new approved live path.
    """
    def __init__(self,api,publication,full_deployment):
        check(type(api) is deployment.API,'RESEARCH_LIVE_API');self.api=api;self.publication=publication;self.full_deployment=full_deployment;self.scope=deployment_identity(full_deployment)
    def preflight(self):
        actual=deployment.deployed(self.api,self.publication);check(actual==self.full_deployment,'RESEARCH_LIVE_DEPLOYMENT_CHANGED');return self.scope
    def matching(self,cid,created):
        check(j.hex64(cid) and type(created) is int,'RESEARCH_MATCH_SCOPE');q=urlencode(dict(event='workflow_dispatch',branch='main',head_sha=self.scope['head'],created='>='+datetime.fromtimestamp(created-5,timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),per_page=100));data=self.api.get('/actions/workflows/'+str(self.scope['workflow_id'])+'/runs?'+q);check(data['total_count']==len(data['workflow_runs'])<=100,'RESEARCH_RUN_LIST');return [x for x in data['workflow_runs'] if x['display_title']=='DW89 Short '+cid]
    def dispatch_once(self,cid,plan,expires):
        check(j.hex64(cid) and type(expires) is int and plan['cycle'] in (0,1),'RESEARCH_LIVE_DISPATCH_SCOPE');science.check_plan(plan);p=self.scope
        inp=dict(campaign_id=cid,expected_head=p['head'],expires=str(expires),plan_b64=base64.b64encode(campaign.canonical(plan)).decode('ascii'),audit_sha256=p['audit_sha256'],confirmation=entry.confirmation(cid,p['head'],expires,plan,p['audit_sha256']))
        req=Request('https://api.github.com/repos/'+workflow.REPO+'/actions/workflows/'+str(p['workflow_id'])+'/dispatches',data=campaign.canonical(dict(ref='main',inputs=inp)),headers={'Authorization':'Bearer '+self.api.token,'Accept':'application/vnd.github+json','Content-Type':'application/json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'codexia-dw92b'},method='POST')
        with self.api.opener.open(req,timeout=45) as response:status=response.status;raw=response.read(100001)
        check(status in (200,201,204) and len(raw)<=100000,'RESEARCH_DISPATCH_RESPONSE')
        if status==204:check(not raw,'RESEARCH_DISPATCH_BODY');return None
        value=campaign.strict_json(raw);rid=value.get('workflow_run_id',value.get('id'));check(workflow.positive_int(rid),'RESEARCH_DISPATCH_RUN_ID');return rid
    def run(self,rid):return self.api.run(rid)
    def jobs(self,rid):return self.api.get('/actions/runs/'+str(rid)+'/jobs?per_page=100')
    def artifacts(self,rid):return self.api.artifacts(rid)
    def archive(self,aid):return self.api.archive(aid)


class PinnedDw89Transport(Dw89Transport):
    """Explicit canonical live adapter for PR76; old generic adapter unchanged."""
    def __init__(self,api,full_deployment):
        from tools import dw92d_research_deployment_v1 as pinned
        super().__init__(api,pinned.publication(),pinned.validate(full_deployment))
    def preflight(self):
        from tools import dw92d_research_deployment_v1 as pinned
        actual=pinned.verified(self.api)
        check(actual==self.full_deployment,'RESEARCH_LIVE_DEPLOYMENT_CHANGED');return self.scope

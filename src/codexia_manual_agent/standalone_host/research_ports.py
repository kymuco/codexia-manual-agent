"""Bounded research effects over an explicitly trusted typed transport.

The Host supplies authority checks and durable checkpoints. The transport
must enforce the approved remote deployment. Constructing a Port is not a grant.
"""
import hashlib
import os
from pathlib import Path
import stat
import time

from codexia_manual_agent.standalone_host import program_authority as j
from codexia_manual_agent.standalone_host import research_protocol as science
from codexia_manual_agent.standalone_host import research_evidence as evidence
from codexia_manual_agent.standalone_host import research_remote_contract as remote
from codexia_manual_agent.standalone_host.research_identity import (
    check, MODEL_STEPS, MAX_ZIP, positive_int, deployment_identity,
    request_identity, expected_identity, verify_summary,
)

def verify_run(row,params,scope,rid,*,complete):
    ident=expected_identity(params,scope,rid)
    check(row['id']==rid and row['workflow_id']==scope['workflow_id'] and row['run_attempt']==1 and row['head_sha']==scope['head'] and row['head_branch']=='main' and row['event']=='workflow_dispatch' and row['path'] in (remote.WORKFLOW,remote.WORKFLOW+'@refs/heads/main') and row['display_title']=='DW89 Short '+ident['campaign_id'],'RESEARCH_RUN_BINDING')
    check(row['repository']['id']==row['head_repository']['id']==remote.REPO_ID and row['actor']['login']==row['triggering_actor']['login']==remote.ACTOR,'RESEARCH_RUN_ACTOR')
    if complete:check(row['status']=='completed' and row['conclusion']=='success','RESEARCH_RUN_NOT_SUCCESS')
    return dict(identity=ident,workflow_id=scope['workflow_id'],repository_id=remote.REPO_ID,actor=remote.ACTOR,event='workflow_dispatch',status=row['status'],conclusion=row['conclusion'])

def verify_jobs(value,rid,head):
    check(value['total_count']==len(value['jobs'])==1,'RESEARCH_JOB_COUNT');row=value['jobs'][0]
    check(row['name']=='short' and row['run_id']==rid and row['head_sha']==head and row['status']=='completed' and row['conclusion']=='success','RESEARCH_JOB_IDENTITY')
    steps=[dict(name=s['name'],status=s['status'],conclusion=s['conclusion']) for s in row['steps']];by_name={x['name']:x for x in steps}
    check(len(steps)==len(by_name)<=100 and all(s in by_name and by_name[s]['status']=='completed' and by_name[s]['conclusion']=='success' for s in remote.STEPS),'RESEARCH_JOB_STEPS')
    return dict(name='short',run_id=rid,head=head,steps=steps,conclusion='success')

def verify_artifact(value,rid,head):
    check(value['total_count']==len(value['artifacts'])==1,'RESEARCH_ARTIFACT_COUNT');row=value['artifacts'][0];r=row['workflow_run']
    check(row['name']=='dw89-short-evidence' and row['expired'] is False and positive_int(row['id']) and type(row['size_in_bytes']) is int and 0<row['size_in_bytes']<=MAX_ZIP and type(row['digest']) is str and row['digest'].startswith('sha256:') and j.hex64(row['digest'][7:]),'RESEARCH_ARTIFACT_META')
    check(r['id']==rid and r['repository_id']==r['head_repository_id']==remote.REPO_ID and r['head_branch']=='main' and r['head_sha']==head,'RESEARCH_ARTIFACT_SOURCE')
    return dict(id=row['id'],sha256=row['digest'][7:],size=row['size_in_bytes'])

def verify_archive(params,scope,rid,meta,raw):
    ident=expected_identity(params,scope,rid);plan=params['plan']
    check(type(meta) is dict and set(meta)=={'id','sha256','size'} and positive_int(meta['id']) and j.hex64(meta['sha256']) and type(meta['size']) is int and type(raw) is bytes and 0<len(raw)==meta['size']<=MAX_ZIP and hashlib.sha256(raw).hexdigest()==meta['sha256'],'RESEARCH_ARCHIVE_HASH')
    files=evidence.read_zip(raw);trace=evidence.parse_exact(files['trace.json']);online=evidence.parse_exact(files['online.json']);result=science.score(plan,trace)
    check(files==evidence.manifest(plan,trace,online,ident,result),'RESEARCH_EVIDENCE_RECOMPUTATION')
    check(result['assessment'] in ('hypothesis_pass','hypothesis_fail') and len(result['checks'])==16+sum(2*(len(x)-1) for x in plan['schedules']),'RESEARCH_GATE_COUNT')
    verification=evidence.parse_exact(files['manifest.json'])['verification'];check(verification['model_steps']==MODEL_STEPS,'RESEARCH_MODEL_STEPS')
    out=dict(schema='codexia.dw92b.research-verified.v1',identity=ident,artifact=meta,protocol_sha256=plan['protocol_sha256'],result_sha256=result['result_sha256'],assessment=result['assessment'],checks=result['checks'],aggregates=result['aggregates'],replay=verification,model_steps=MODEL_STEPS,scientific_validity_verified=False,execution_authorized=False)
    check(len(j.canonical(out).encode())<=36000,'RESEARCH_SUMMARY_LIMIT');return out

class Port:
    """Effect adapter uses only trusted typed methods; no model-provided URL or code.
    Archive retention is separate from WorkStore; seal re-reads exact bytes.
    """
    def __init__(self,scope,api,root,*,created,expires,polls=160,sleep=time.sleep):
        check(deployment_identity(scope)==scope and type(polls) is int and 1<=polls<=160,'RESEARCH_PORT_SCOPE');self.scope=scope;self.api=api;self.root=Path(root).resolve(strict=True);check(self.root.is_dir(),'RESEARCH_ARCHIVE_ROOT');self.created=created;self.expires=expires;self.polls=polls;self.sleep=sleep
    def path(self,params):return self.root/('dw92b-research-'+request_identity(params,self.scope)+'.zip')
    def read(self,params,value):
        path=self.path(params);info=path.lstat();check(stat.S_ISREG(info.st_mode) and not (getattr(info,'st_file_attributes',0)&0x400) and info.st_size<=MAX_ZIP,'RESEARCH_ARCHIVE_PATH')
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
        checkpoint('dispatch/intent',intent);guard();rid=self.api.dispatch_once(cid,params['plan'],self.expires);check(rid is None or positive_int(rid),'RESEARCH_DISPATCH_ACK');checkpoint('dispatch/receipt',dict(campaign_id=cid,run_id=rid))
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
        check(run==dict(identity=value['identity'],workflow_id=self.scope['workflow_id'],repository_id=remote.REPO_ID,actor=remote.ACTOR,event='workflow_dispatch',status='completed',conclusion='success') and meta==value['artifact'],'RESEARCH_READBACK_CHECKPOINT')
        check(jobs==verify_jobs(dict(total_count=1,jobs=[dict(jobs,status='completed',head_sha=jobs['head'])]),rid,self.scope['head']),'RESEARCH_JOB_CHECKPOINT')
        return self.read(params,value)


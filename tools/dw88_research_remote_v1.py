"""Exact DW88 deployment and evidence port. Only trusted host admits effects."""
from dataclasses import asdict
from pathlib import Path
from hashlib import sha256, sha1
from urllib.parse import urlencode
from urllib.request import Request
from datetime import datetime, timezone
import base64
import io
import json
import os
import stat
import subprocess
import time
import zipfile
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87e_regime_workflow_v1 as w
from tools import dw88_mixed_science_v1 as s
from tools import dw88_mixed_runner_v1 as r
from tools import dw88_experiment_compiler_v1 as e
from tools import dw85_standalone_driver_v1 as rt
from tools.dw88_research_contract_v1 import Capability

require=c.require
BASE='d40c20e89a6941f7546f62ff2a478bff308d886c'
BASE_TREE='7c5c1cc2ff7aff56a6e8612221178dfc9fd47a84'
WORKFLOW='.github/workflows/dw88-mixed-campaign.yml'
WF_SHA='d2014144171253c511cee3fc6bb181d3d7bdf3aa6415f1d4ebc80d9208273277'
AUDIT='74e87e9d74c54c64a270db130e1aefa54e63381df7477d772614b37b7a7c727d'
SOURCE_TREE='7c9ff9b612393ac3d4c2cee751bae01d7bb296f140d86179c2bc2601c8707faa'
BRANCH='codexia/dw88-mixed-campaign-v1'
PINS={
'.github/ar-diag-01/tools/dw87e_regime_campaign_v1.py':'4646414ee87ff413a47f38e2be2d7bfc41a8472f36f2d3586baacc264c7184b6',
'.github/ar-diag-01/tools/dw87e_regime_trace_runner_v1.py':'9abfe3df9c180ef05fbb9307b897d29c94fe7c29ea55ac041bce337d18a71d39',
'.github/dw88-mixed/plan.json':'7e18819165e24b6fc20ebfa6ac1687ca29c50f6ba3c03e88572567179a8d5bdd',
'.github/dw88-mixed/tools/dw88_mixed_runner_v1.py':'ad67e8b6609b9245e4d7aca35a9f3cec0a17c56c2184a9f10646029feb7eb477',
'.github/dw88-mixed/tools/dw88_mixed_science_v1.py':'c702715dbc6d8ce8d221989df32b569986488557b413cc2f1143eb8aa01a4436',
'.github/workflows/dw88-mixed-audit.yml':'34a04204b678678f70d7eacccc43122cc70e6fd96169f6f8e7564c98fb6af798',
WORKFLOW:WF_SHA}
ARTIFACT='dw88-mixed-evidence'
LIMITS={'trace.json':16_000_000,'online.json':128_000,'result.json':256_000,'manifest.json':16_000}

def sha(b):return sha256(b).hexdigest()
def blob(b):return sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def encode(v):return c.canonical(v)+b'\n'

def workflow_bytes():
    data=(Path(__file__).parent/'fixtures/dw88-mixed-campaign.yml').read_bytes()
    require(sha(data)==WF_SHA,'WORKFLOW_BYTES');return data

class API(w.ReadAPI):
    def get(self,p):return c.strict_json(self._read(self._request(p),4_000_000))
    def actor(self):
        x=self._open('https://api.github.com/user',{'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json','User-Agent':'codexia-dw88'})
        return c.strict_json(self._read(x,100_000))['login']
    def head(self):return self.get('/git/ref/heads/main')['object']['sha']
    def tree(self,ref):
        t=self.get('/git/trees/'+ref+'?recursive=1');require(t['truncated'] is False,'TREE_TRUNCATED')
        return {x['path']:(x['mode'],x['type'],x['sha']) for x in t['tree'] if x['type']!='tree'}
    def file(self,path,ref):
        require(path in PINS,'FILE_PATH');x=self.get('/contents/'+path+'?ref='+ref)
        require(x['path']==path and x['type']=='file' and x['encoding']=='base64','FILE_META')
        raw=base64.b64decode(''.join(x['content'].split()),validate=True)
        require(len(raw)==x['size'] and blob(raw)==x['sha'] and sha(raw)==PINS[path],'FILE_HASH:'+path);return raw
    def dispatch(self,profile,admission):
        admission.alive();head=profile['head'];wf=profile['workflow_id'];cid=admission.digest;expires=str(admission.expires)
        inp=dict(campaign_id=cid,expected_head=head,expires=expires,confirmation='RUN-DW88:'+cid+':'+head+':'+expires+':'+s.PROTOCOL)
        req=Request('https://api.github.com/repos/'+w.REPO+'/actions/workflows/'+str(wf)+'/dispatches',data=c.canonical(dict(ref='main',inputs=inp)),headers={'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json','Content-Type':'application/json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'codexia-dw88'},method='POST')
        with self.opener.open(req,timeout=45) as resp:
            code=resp.status;raw=resp.read(100001)
        require(code in (200,201,204) and len(raw)<=100000,'DISPATCH_RESPONSE')
        if code==204:require(not raw,'DISPATCH_BODY');return None
        obj=c.strict_json(raw);rid=obj.get('workflow_run_id',obj.get('id'));require(w.positive_int(rid),'DISPATCH_RUN_ID');return rid
    def matching(self,profile,admission):
        query=urlencode(dict(event='workflow_dispatch',branch='main',head_sha=profile['head'],created='>='+datetime.fromtimestamp(admission.created-5,timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),per_page=100))
        obj=self.get('/actions/workflows/'+str(profile['workflow_id'])+'/runs?'+query)
        require(type(obj['total_count']) is int and obj['total_count']==len(obj['workflow_runs'])<=100,'RUN_LIST_INCOMPLETE')
        matches=[v for v in obj['workflow_runs'] if v.get('display_title')=='DW88 Mixed '+admission.digest]
        require(len(matches)<=1,'RUN_AMBIGUITY');return matches

def prepublish(api):
    require(api.actor()==w.ACTOR and api.head()==BASE,'ACTOR_OR_BASE')
    info=api.get('/git/commits/'+BASE);require(info['tree']['sha']==BASE_TREE,'BASE_TREE')
    for path in PINS:
        if path!=WORKFLOW:api.file(path,BASE)
    require(WORKFLOW not in api.tree(BASE) and api.head()==BASE,'BASE_CHANGED')

def git(repo,*args):return subprocess.check_output(['git','-C',str(repo),*args],timeout=120).decode().strip()
def cmd(args,cwd):subprocess.run([str(x) for x in args],cwd=cwd,timeout=240,check=True)

def publish(api,root,confirm=input):
    prepublish(api);root=Path(root).resolve();root.mkdir(parents=True,exist_ok=False);repo=root/'checkout'
    cmd(['git','clone','--branch','main','--single-branch','--depth','1','https://github.com/'+w.REPO+'.git',repo],root)
    require(git(repo,'rev-parse','HEAD')==BASE and git(repo,'status','--porcelain')=='','CHECKOUT')
    data=workflow_bytes();dest=repo/WORKFLOW
    with dest.open('xb') as f:f.write(data)
    git(repo,'add','--',WORKFLOW);require(git(repo,'diff','--cached','--name-status')=='A\t'+WORKFLOW and git(repo,'rev-parse',':'+WORKFLOW)==blob(data),'STAGED_SCOPE')
    tree=git(repo,'write-tree');plan=dict(schema='codexia.dw88.campaign-deployment.v1',base=BASE,branch=BRANCH,tree=tree,workflow_sha256=WF_SHA,git_blob=blob(data),dispatch=False,merge=False)
    pd=c.digest(plan);rt.write_new(root/'publication-plan.json',dict(plan=plan,plan_sha256=pd));print(json.dumps(dict(plan=plan,plan_sha256=pd),indent=2))
    token='PUBLISH DW88 CAMPAIGN '+pd;require(confirm('Type '+token+': ')==token,'PUBLICATION_NOT_APPROVED')
    prepublish(api); require(git(repo,'write-tree')==tree and git(repo,'diff','--name-only')=='' and git(repo,'status','--porcelain')=='A  '+WORKFLOW,'CHECKOUT_CHANGED')
    require(git(repo,'ls-remote','--heads','origin',BRANCH)=='','REMOTE_BRANCH_EXISTS')
    rt.write_new(root/'publication-approval.json',dict(plan_sha256=pd));git(repo,'checkout','-b',BRANCH);git(repo,'commit','-m','Add bounded DW88 mixed campaign workflow');head=git(repo,'rev-parse','HEAD')
    require(git(repo,'rev-parse','HEAD^{tree}')==tree and git(repo,'rev-parse','HEAD^')==BASE,'COMMIT_SCOPE')
    cmd(['git','push','origin',head+':refs/heads/'+BRANCH],repo)
    url=subprocess.check_output(['gh','pr','create','--repo',w.REPO,'--base','main','--head',BRANCH,'--title','DW88 bounded mixed campaign workflow','--body','Add one dispatch-only workflow using the already audited immutable scientific runner. No campaign dispatch or merge authorized by this PR.'],cwd=repo,timeout=120).decode().strip()
    import re
    match=re.fullmatch('https://github.com/kymuco/adaptive-reservoir/pull/([1-9][0-9]*)',url);require(match is not None,'PR_URL')
    result=dict(pr=int(match[1]),head=head,base=BASE,tree=tree,workflow_sha256=WF_SHA,plan_sha256=pd,merge=False,dispatch=False)
    rt.write_new(root/'publication.json',result);return result

def deployed(api,pub):
    require(api.actor()==w.ACTOR,'ACTOR')
    require(type(pub) is dict and pub['base']==BASE and pub['workflow_sha256']==WF_SHA and w.positive_int(pub['pr']) and w.hexstr(pub['head'],40) and w.hexstr(pub['tree'],40),'PUBLICATION_SCOPE')
    pr=api.get('/pulls/'+str(pub['pr']));head=api.head();require(pr['merged'] is True and pr['state']=='closed' and pr['merge_commit_sha']==head and pr['head']['sha']==pub['head'] and pr['head']['ref']==BRANCH and pr['head']['repo']['id']==pr['base']['repo']['id']==w.REPO_ID and pr['base']['ref']=='main' and pr['changed_files']==1 and pr['commits']==1,'MERGE_NOT_EXACT')
    commit=api.get('/git/commits/'+head);require([x['sha'] for x in commit['parents']]==[BASE,pub['head']] and commit['tree']['sha']==pub['tree'],'MERGE_TREE')
    old=api.tree(BASE);new=api.tree(head);require(WORKFLOW not in old and new=={**old,WORKFLOW:('100644','blob',blob(workflow_bytes()))},'DEPLOYMENT_DIFF')
    for path in PINS:api.file(path,head)
    wf=api.get('/actions/workflows/dw88-mixed-campaign.yml');require(wf['path']==WORKFLOW and wf['state']=='active' and w.positive_int(wf['id']),'WORKFLOW_INACTIVE')
    # Exact PR-head standard CI must be successful, no reruns admitted.
    runs=api.get('/actions/runs?'+urlencode(dict(head_sha=pub['head'],event='pull_request',per_page=100)))
    require(runs['total_count']==len(runs['workflow_runs'])<=100,'CI_LIST');ci=[x for x in runs['workflow_runs'] if x['name']=='CI'];require(len(ci)==1 and ci[0]['head_sha']==pub['head'] and ci[0]['status']=='completed' and ci[0]['conclusion']=='success' and ci[0]['run_attempt']==1,'CI_NOT_VERIFIED')
    jobs=api.get('/actions/runs/'+str(ci[0]['id'])+'/jobs?per_page=100');require(jobs['total_count']==len(jobs['jobs'])==3 and {j['name'] for j in jobs['jobs']}=={'Python 3.10','Python 3.11','Python 3.12'} and all(j['conclusion']=='success' and j['status']=='completed' and all(any(x['name']==name and x['status']=='completed' and x['conclusion']=='success' for x in j['steps']) for name in ('Run Ruff','Run tests')) for j in jobs['jobs']),'CI_JOBS')
    require(api.head()==head,'MAIN_MOVED');return dict(head=head,workflow_id=wf['id'],workflow_sha256=WF_SHA,tree=pub['tree'],pr=pub['pr'],ci_run=ci[0]['id'],pins=PINS,audit_sha256=AUDIT)

def capability(profile,plan):
    s.check_plan(plan);return Capability('adaptive-reservoir/mixed-v1',s.PROTOCOL,c.digest(profile),AUDIT,e.STOP,49152)

def verify_run(v,profile,admission,rid,complete=False):
    require(v['id']==rid and v['workflow_id']==profile['workflow_id'] and v['run_attempt']==1 and v['event']=='workflow_dispatch' and v['head_branch']=='main' and v['head_sha']==profile['head'] and v['path'] in (WORKFLOW,WORKFLOW+'@refs/heads/main') and v['display_title']=='DW88 Mixed '+admission.digest,'RUN_IDENTITY')
    require(v['repository']['id']==v['head_repository']['id']==w.REPO_ID and v['actor']['login']==v['triggering_actor']['login']==w.ACTOR,'RUN_ACTOR')
    if complete:require(v['status']=='completed' and v['conclusion']=='success','RUN_FAILED')

def verify_jobs(api,rid):
    jobs=api.get('/actions/runs/'+str(rid)+'/jobs?per_page=100')
    require(jobs['total_count']==len(jobs['jobs'])==1,'CAMPAIGN_JOB_SET');job=jobs['jobs'][0]
    require(job['name']=='campaign' and job['status']=='completed' and job['conclusion']=='success','CAMPAIGN_JOB_FAILED')
    steps={x['name']:x for x in job['steps']}
    required=('Checkout exact dispatched head','Checkout frozen scientific source','Set up pinned Python','Install pinned NumPy','Verify audited bytes','Execute exact reviewed protocol','Upload complete evidence')
    require(all(x in steps and steps[x]['status']=='completed' and steps[x]['conclusion']=='success' for x in required),'CAMPAIGN_STEP_FAILED')


def artifact(api,profile,rid):
    a=api.artifacts(rid);require(a['total_count']==len(a['artifacts'])==1,'ARTIFACT_COUNT');x=a['artifacts'][0];z=x['workflow_run']
    require(x['name']==ARTIFACT and not x['expired'] and w.positive_int(x['id']) and type(x['size_in_bytes']) is int and 0<x['size_in_bytes']<=w.MAX_ZIP and x['digest'].startswith('sha256:') and w.hexstr(x['digest'][7:],64),'ARTIFACT_META')
    require(z['id']==rid and z['repository_id']==z['head_repository_id']==w.REPO_ID and z['head_branch']=='main' and z['head_sha']==profile['head'],'ARTIFACT_SOURCE');return x['id'],x['digest'][7:],x['size_in_bytes']

def read_zip(raw):
    require(type(raw) is bytes and 0<len(raw)<=w.MAX_ZIP,'ARCHIVE_SIZE');out={}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=z.infolist();require(len(entries)==len(LIMITS) and {x.filename for x in entries}==set(LIMITS),'ZIP_MEMBERS')
        for x in entries:
            require(not x.is_dir() and stat.S_IFMT(x.external_attr>>16) in (0,stat.S_IFREG) and not x.flag_bits&1 and x.compress_type in (0,8) and 0<x.file_size<=LIMITS[x.filename],'ZIP_ENTRY')
            with z.open(x) as f:b=f.read(LIMITS[x.filename]+1)
            require(len(b)==x.file_size,'ZIP_LENGTH');out[x.filename]=b
    return out

def verify_archive(raw,expected_sha,profile,admission,rid,plan):
    require(sha(raw)==expected_sha,'ARCHIVE_DIGEST');files=read_zip(raw);trace=w.parse_exact(files['trace.json']);online=w.parse_exact(files['online.json'])
    verification=r.verify_online(plan,trace,online);result=s.score(plan,trace);require(len(result['checks'])==34 and verification['model_steps']==admission.capability.max_steps,'EVIDENCE_BUDGET')
    require(files['result.json']==encode(result),'RESULT_RECOMPUTATION')
    expected=dict(schema='codexia.dw88.mixed-evidence.v1',campaign_id=admission.digest,head_sha=profile['head'],run_id=rid,attempt=1,protocol_sha256=s.PROTOCOL,frozen_source=c.FROZEN,source_tree_sha256=SOURCE_TREE,audit_sha256=AUDIT,workflow_sha256=WF_SHA,model_steps=49152,verification=verification,python='3.11.9',numpy='1.26.4',files={k:sha(v) for k,v in files.items() if k!='manifest.json'},execution_authorized=False,scientific_validity_verified=False,publication_authorized=False,work_completion=False)
    require(files['manifest.json']==encode(expected),'MANIFEST_RECOMPUTATION');return dict(archive_sha256=expected_sha,manifest=expected,result=result)

def execute(api,profile,admission,plan,journal,pub,*,sleep=time.sleep):
    require(deployed(api,pub)==profile and capability(profile,plan)==admission.capability,'CAPABILITY_CHANGED')
    require(admission.expires-time.time()>=1800,'INSUFFICIENT_EXECUTION_TIME');require(not api.matching(profile,admission),'CAMPAIGN_ALREADY_EXISTS')
    journal.append('dispatch_intent',dict(profile_sha256=c.digest(profile),campaign_id=admission.digest,model_steps=49152))
    rid=api.dispatch(profile,admission);journal.append('dispatch_receipt',dict(returned_run_id=rid));print('DW88_DISPATCH_ACK; run_id='+str(rid),flush=True)
    bound=None
    for poll in range(admission.max_polls):
        admission.alive();matches=api.matching(profile,admission)
        if matches:
            observed=matches[0];oid=observed['id'];require(w.positive_int(oid) and rid in (None,oid) and bound in (None,oid),'RUN_ID_CHANGED');bound=oid;verify_run(observed,profile,admission,oid)
            if poll%4==0 or observed['status']=='completed':print('DW88_POLL',poll+1,oid,observed['status'],flush=True)
            if observed['status']=='completed':
                verify_run(api.run(oid),profile,admission,oid,True);verify_jobs(api,oid);aid,h,size=artifact(api,profile,oid);raw=api.archive(aid);require(len(raw)==size,'ARCHIVE_SIZE_CHANGED');value=verify_archive(raw,h,profile,admission,oid,plan)
                verify_run(api.run(oid),profile,admission,oid,True);verify_jobs(api,oid);require(artifact(api,profile,oid)==(aid,h,size) and deployed(api,pub)==profile,'EVIDENCE_SOURCE_CHANGED')
                with (Path(admission.root)/'scientific-evidence.zip').open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
                require(sha((Path(admission.root)/'scientific-evidence.zip').read_bytes())==h,'EVIDENCE_WRITE')
                journal.append('verified_evidence',dict(run_id=oid,archive_sha256=h,result_sha256=value['result']['result_sha256'],assessment=value['result']['result']));return value
        elif bound is not None:raise c.ContractError('BOUND_RUN_DISAPPEARED')
        sleep(15)
    raise c.ContractError('POLL_BUDGET_EXHAUSTED')

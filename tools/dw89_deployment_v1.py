"""One additive PR for short audit + dispatch workflow. No merge or campaign."""
import ast
import base64
import io
import json
from pathlib import Path
import re
import subprocess
import stat
import tokenize
import zipfile
from urllib.parse import urlencode

from tools import dw89_program_v1 as k
from tools import dw88_research_remote_v1 as previous
from tools import dw89_remote_entry_v1 as entry
from tools import dw87e_regime_workflow_v1 as w
from tools import dw87e_regime_campaign_v1 as c
from tools import dw85_standalone_driver_v1 as rt

BASE='739e501d5b12f2a7041aa3a1aa1072f1e1b54d12'
BASE_TREE='68e6eb025b1c247fedcfeb2e6e5ab85e05580023'
BRANCH='codexia/dw89-short-v1'
WORKFLOW='.github/workflows/dw89-short.yml'
PREFIX='.github/dw89-short/tools/'
NAMES=('dw89_program_v1.py','dw89_short_protocol_v1.py','dw89_short_runner_v1.py','dw89_remote_entry_v1.py')
PRIOR={p:h for p,h in previous.PINS.items() if p.endswith('.py')}
require=k.require
sha=entry.sha
blob=previous.blob

def sources():
    root=Path(__file__).parent
    result={n:(root/n).read_text(encoding='utf8') for n in NAMES}
    # Remote guard projection: exact exception and pure validators, no journal.
    from codexia_manual_agent.standalone_host import program_authority
    raw=Path(program_authority.__file__).read_text(encoding='utf8'); tree=ast.parse(raw)
    result[NAMES[0]]='import re\n\n'+'\n\n'.join(ast.get_source_segment(raw,node) for node in tree.body if getattr(node,'name',None) in ('Blocked','require','hex64'))+'\n'
    raw=result[NAMES[2]];require(raw.count('lambda:ys[t]')==1,'CALLBACK_SITE')
    result[NAMES[2]]=raw.replace('lambda:ys[t]','lambda ys=ys,t=t:ys[t]')
    return {PREFIX+n:v for n,v in result.items()}

def normal(source):
    t=ast.parse(source)
    for node in list(ast.walk(t)):
        for _,body in ast.iter_fields(node):
            if not isinstance(body,list):continue
            i=0
            while i<len(body):
                if not isinstance(body[i],(ast.Import,ast.ImportFrom)):i+=1;continue
                j=i+1
                while j<len(body) and isinstance(body[j],(ast.Import,ast.ImportFrom)):j+=1
                atoms=[]
                for stmt in body[i:j]:
                    for a in stmt.names:
                        atoms.append(ast.Import(names=[a]) if isinstance(stmt,ast.Import) else ast.ImportFrom(module=stmt.module,level=stmt.level,names=[a]))
                body[i:j]=sorted(atoms,key=ast.dump);i+=len(atoms)
    return ast.dump(t,include_attributes=False)

def split_literals(source):
    # Only split long single-line string tokens; no semantic change.
    source=ast.unparse(ast.parse(source))+"\n"
    starts=[0]
    for line in source.splitlines(keepends=True):starts.append(starts[-1]+len(line))
    edits=[]
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type!=tokenize.STRING or tok.start[0]!=tok.end[0] or len(tok.string)<=60:continue
        try:v=ast.literal_eval(tok.string)
        except (ValueError,SyntaxError):continue
        if type(v) is str and len(v)>48:
            edits.append((starts[tok.start[0]-1]+tok.start[1],starts[tok.end[0]-1]+tok.end[1],'(\n'+'\n'.join(repr(v[i:i+42]) for i in range(0,len(v),42))+'\n)'))
    for a,b,v in reversed(edits):source=source[:a]+v+source[b:]
    return source

def workflow(pins):
    template=(Path(__file__).parent/'fixtures/dw89-short.yml').read_text(encoding='utf8')
    require(template.count('@@PINS@@')==1 and template.count('@@CHECKSUMS@@')==1,'WORKFLOW_TEMPLATE')
    return template.replace('@@PINS@@',json.dumps(pins,sort_keys=True,separators=(',',':'))).replace('@@CHECKSUMS@@','\n'.join('          '+h+'  infra/'+p for p,h in sorted(pins.items()))).encode('utf8')

class API(previous.API):
    def file(self,path,ref):
        require(path in previous.PINS or path==WORKFLOW or path in sources(),'FILE_PATH')
        x=self.get('/contents/'+path+'?ref='+ref)
        require(x['path']==path and x['type']=='file' and x['encoding']=='base64','FILE_META')
        data=base64.b64decode(''.join(x['content'].split()),validate=True)
        require(len(data)==x['size'] and blob(data)==x['sha'],'FILE_BLOB')
        return data

def check_identity(api):
    repo=api.get('');require(api.actor()==w.ACTOR and repo['id']==w.REPO_ID and repo['full_name']==w.REPO and repo['default_branch']=='main','REPOSITORY_IDENTITY')

def prepublish(api):
    check_identity(api);require(api.head()==BASE and api.get('/git/commits/'+BASE)['tree']['sha']==BASE_TREE,'BASE_CHANGED')
    for path,h in previous.PINS.items():require(sha(api.file(path,BASE))==h,'PRIOR_PIN')
    require(not set(api.tree(BASE))&({WORKFLOW}|set(sources())),'PATH_COLLISION')

def verify_payload(files):
    require(set(files)=={WORKFLOW}|set(sources()),'PAYLOAD_PATHS')
    for path,source in sources().items():require(normal(files[path].decode('utf8'))==normal(source),'PAYLOAD_AST:'+path)
    pins={**PRIOR,**{p:sha(files[p]) for p in sources()}}
    require(files[WORKFLOW]==workflow(pins),'WORKFLOW_CHANGED')
    return pins

def git(repo,*args,raw=False):
    result=subprocess.check_output(['git','-C',str(repo),'-c','core.autocrlf=false',*args],timeout=120)
    return result if raw else result.decode('utf8').strip()

def execute(args,cwd):subprocess.run([str(x) for x in args],cwd=cwd,timeout=240,check=True)

def publish(api,root,ruff,confirm=input):
    prepublish(api);root=Path(root).resolve();root.mkdir(parents=True,exist_ok=False);repo=root/'checkout'
    ruff=Path(ruff).resolve(strict=True);version=subprocess.check_output([str(ruff),'--version'],timeout=30).decode().strip();print('RUFF_VERSION='+version)
    execute(['git','-c','core.autocrlf=false','clone','--depth','1','--branch','main','--single-branch','--no-tags','https://github.com/'+w.REPO+'.git',repo],root)
    require(git(repo,'rev-parse','HEAD')==BASE and not git(repo,'status','--porcelain','--untracked-files=all'),'CHECKOUT_BASE')
    for path,h in previous.PINS.items():require(sha(git(repo,'show',BASE+':'+path,raw=True))==h and sha((repo/path).read_bytes())==h,'CHECKOUT_PIN')
    for path,source in sources().items():
        f=repo/path;f.parent.mkdir(parents=True,exist_ok=True);text=split_literals(source);require(normal(text)==normal(source),'LITERAL_AST');f.write_bytes(text.encode('utf8'))
    paths=list(sources())
    execute([ruff,'check','--select','I','--fix',*paths],repo);execute([ruff,'format',*paths],repo);execute([ruff,'check','--select','UP034','--fix',*paths],repo)
    files={p:(repo/p).read_bytes() for p in paths};pins={**PRIOR,**{p:sha(v) for p,v in files.items()}}
    files[WORKFLOW]=workflow(pins);(repo/WORKFLOW).write_bytes(files[WORKFLOW]);verify_payload(files)
    execute([ruff,'check','.'],repo)
    git(repo,'add','--',*files);require(set(git(repo,'diff','--cached','--name-status').splitlines())=={'A\t'+p for p in files},'STAGE_SCOPE')
    require(all(git(repo,'rev-parse',':'+p)==blob(v) for p,v in files.items()),'STAGE_BLOB')
    tree=git(repo,'write-tree');plan=dict(schema='codexia.dw89.deployment.v1',base=BASE,branch=BRANCH,tree=tree,files={p:dict(sha256=sha(v),blob=blob(v),size=len(v)) for p,v in files.items()},ruff=version,merge=False,dispatch=False)
    pd=k.digest(plan);rt.write_new(root/'publication-plan.json',dict(plan=plan,plan_sha256=pd));print(json.dumps(dict(plan=plan,plan_sha256=pd),indent=2));token='PUBLISH DW89 '+pd
    require(confirm('Type '+token+': ')==token,'PUBLICATION_NOT_APPROVED');prepublish(api)
    require(git(repo,'write-tree')==tree and not git(repo,'diff','--name-only') and not git(repo,'ls-files','--others','--exclude-standard') and not git(repo,'ls-remote','--heads','origin',BRANCH),'STAGED_OR_REMOTE_CHANGED')
    rt.write_new(root/'publication-approval.json',dict(plan_sha256=pd));git(repo,'checkout','-b',BRANCH);git(repo,'commit','-m','Add bounded DW89 short episode capability and audit');head=git(repo,'rev-parse','HEAD')
    require(git(repo,'rev-parse','HEAD^')==BASE and git(repo,'rev-parse','HEAD^{tree}')==tree,'COMMIT_SCOPE')
    execute(['git','push','--force-with-lease=refs/heads/'+BRANCH+':','origin',head+':refs/heads/'+BRANCH],repo)
    url=subprocess.check_output(['gh','pr','create','--repo',w.REPO,'--base','main','--head',BRANCH,'--title','DW89 short episode capability and audit','--body','PR audit fixtures only. Campaign requires a separate bounded Host grant. No merge or dispatch authorized.'],cwd=repo,timeout=120).decode().strip();match=re.fullmatch('https://github.com/kymuco/adaptive-reservoir/pull/([1-9][0-9]*)',url);require(match is not None,'PR_URL')
    pub=dict(plan=plan,plan_sha256=pd,head=head,pr=int(match[1]));rt.write_new(root/'publication.json',pub);return pub

def runs(api,head,event):
    q=api.get('/actions/runs?'+urlencode(dict(head_sha=head,event=event,per_page=100)))
    require(q['total_count']==len(q['workflow_runs'])<=100,'RUN_LIST');return q['workflow_runs']

def check_jobs(api,rid,expected):
    j=api.get('/actions/runs/'+str(rid)+'/jobs?per_page=100');require(j['total_count']==len(j['jobs'])==len(expected),'JOB_COUNT');require({x['name'] for x in j['jobs']}==set(expected),'JOB_NAMES')
    for job in j['jobs']:
        require(job['status']=='completed' and job['conclusion']=='success','JOB_FAILED')
        steps={s['name']:s for s in job['steps']};require(all(name in steps and steps[name]['status']=='completed' and steps[name]['conclusion']=='success' for name in expected[job['name']]),'STEP_FAILED')

STEPS=('Checkout exact infrastructure','Checkout frozen source','Set up pinned Python','Install pinned NumPy','Verify and run bounded entry','Upload evidence')
def check_run(run,head,event):
    require(run['head_sha']==head and run['event']==event and run['run_attempt']==1 and run['status']=='completed' and run['conclusion']=='success' and run['repository']['id']==run['head_repository']['id']==w.REPO_ID and run['actor']['login']==run['triggering_actor']['login']==w.ACTOR,'RUN_IDENTITY')

def artifact(api,rid,name,head,branch):
    a=api.artifacts(rid);require(a['total_count']==len(a['artifacts'])==1,'ARTIFACT_COUNT');x=a['artifacts'][0];z=x['workflow_run']
    require(x['name']==name and x['expired'] is False and w.positive_int(x['id']) and type(x['size_in_bytes']) is int and 0<x['size_in_bytes']<=w.MAX_ZIP and x['digest'].startswith('sha256:') and k.hex64(x['digest'][7:]),'ARTIFACT_META')
    require(z['id']==rid and z['repository_id']==z['head_repository_id']==w.REPO_ID and z['head_branch']==branch and z['head_sha']==head,'ARTIFACT_SOURCE');return dict(id=x['id'],sha256=x['digest'][7:],size=x['size_in_bytes'])

def fetch_archive(api,meta):
    raw=api.archive(meta['id']);require(len(raw)==meta['size'] and sha(raw)==meta['sha256'],'ARCHIVE_HASH');return raw

def audit_value(raw,pins,wf_sha):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        require(len(raw)<=w.MAX_ZIP and len(z.infolist())==1 and z.namelist()==['audit.json'],'AUDIT_ZIP');item=z.infolist()[0];require(0<item.file_size<=16000 and not item.flag_bits&1 and stat.S_IFMT(item.external_attr>>16) in (0,stat.S_IFREG) and item.compress_type in (0,8),'AUDIT_ZIP_ENTRY')
        value=w.parse_exact(z.read('audit.json'))
    expected=dict(schema='codexia.dw89.implementation-audit.v1',frozen_source=c.FROZEN,source_tree_sha256=entry.SOURCE_TREE,pins=pins,workflow_sha256=wf_sha,generator=dict(seed=880001,streams=3,samples=4096,model_steps=0),mask=dict(schedules=2,samples=8192,seed=469,model_steps=0),scorer=entry.scoring_fixture(),facade=dict(seed=880001,model_steps=640,samples_per_trajectory=160,alphas=[.001,.1]),python='3.11.9',numpy='1.26.4',campaign_model_steps=0,execution_authorized=False,scientific_validity_verified=False)
    require(value==dict(expected,audit_sha256=c.digest(expected)),'AUDIT_RECOMPUTATION');return value

def publication_files(api,pub,ref):
    plan=pub['plan'];require(pub['plan_sha256']==k.digest(plan) and plan['base']==BASE and plan['branch']==BRANCH and plan['dispatch'] is False and plan['merge'] is False and w.positive_int(pub['pr']),'PUBLICATION_CHANGED')
    files={p:api.file(p,ref) for p in plan['files']};pins=verify_payload(files);require(plan['files']=={p:dict(sha256=sha(v),blob=blob(v),size=len(v)) for p,v in files.items()},'PUBLICATION_FILE_HASH')
    before=api.tree(BASE);require(not set(before)&set(files) and api.tree(ref)=={**before,**{p:('100644','blob',blob(v)) for p,v in files.items()}},'DEPLOYMENT_TREE')
    for p,h in previous.PINS.items():require(sha(api.file(p,ref))==h,'OLD_PIN')
    return files,pins


def pr_shape(pr,pub):
    require(pr['head']['sha']==pub['head'] and pr['head']['ref']==BRANCH and pr['head']['repo']['id']==pr['base']['repo']['id']==w.REPO_ID and pr['base']['ref']=='main' and pr['commits']==1 and pr['changed_files']==len(pub['plan']['files']),'PR_SCOPE')


def ci_evidence(api,pub,files,pins,workflow_id=None):
    rr=runs(api,pub['head'],'pull_request');audit=[v for v in rr if v['path'] in (WORKFLOW,WORKFLOW+'@refs/pull/'+str(pub['pr'])+'/merge') and v['name']=='DW89 short episode capability'];ci=[v for v in rr if v['name']=='CI' and v['path'].split('@')[0]=='.github/workflows/ci.yml'];require(len(audit)==len(ci)==1,'AUDIT_OR_CI_MISSING')
    require(workflow_id is None or audit[0]['workflow_id']==workflow_id,'AUDIT_WORKFLOW_ID')
    for x in (audit[0],ci[0]):check_run(x,pub['head'],'pull_request')
    check_jobs(api,ci[0]['id'],{f'Python {x}':('Run Ruff','Run tests') for x in ('3.10','3.11','3.12')});rid=audit[0]['id'];check_jobs(api,rid,{'short':STEPS})
    meta=artifact(api,rid,'dw89-short-audit',pub['head'],BRANCH);raw=fetch_archive(api,meta);value=audit_value(raw,pins,sha(files[WORKFLOW]));require(artifact(api,rid,'dw89-short-audit',pub['head'],BRANCH)==meta,'AUDIT_CHANGED')
    check_run(api.run(rid),pub['head'],'pull_request');check_run(api.run(ci[0]['id']),pub['head'],'pull_request')
    return dict(audit_run=rid,ci_run=ci[0]['id'],audit_archive=meta,audit_sha256=value['audit_sha256'])


def review_pr(api,pub):
    check_identity(api);pr=api.get('/pulls/'+str(pub['pr']));pr_shape(pr,pub);require(pr['state']=='open' and pr['merged'] is False and pr['base']['sha']==BASE and api.head()==BASE,'PR_NOT_OPEN_EXACT')
    commit=api.get('/git/commits/'+pub['head']);require([x['sha'] for x in commit['parents']]==[BASE] and commit['tree']['sha']==pub['plan']['tree'],'PR_TREE')
    files,pins=publication_files(api,pub,pub['head']);evidence=ci_evidence(api,pub,files,pins);require(api.head()==BASE and api.get('/pulls/'+str(pub['pr']))['head']['sha']==pub['head'],'PR_CHANGED')
    return dict(pr=pub['pr'],head=pub['head'],tree=pub['plan']['tree'],workflow_sha256=sha(files[WORKFLOW]),**evidence,execution_authorized=False)


def deployed(api,pub):
    check_identity(api);pr=api.get('/pulls/'+str(pub['pr']));pr_shape(pr,pub);head=api.head();require(pr['merged'] is True and pr['state']=='closed' and pr['merge_commit_sha']==head,'MERGE_NOT_EXACT')
    commit=api.get('/git/commits/'+head);require([x['sha'] for x in commit['parents']]==[BASE,pub['head']] and commit['tree']['sha']==pub['plan']['tree'],'MERGE_TREE')
    files,pins=publication_files(api,pub,head);wf=api.get('/actions/workflows/dw89-short.yml');require(wf['path']==WORKFLOW and wf['state']=='active' and w.positive_int(wf['id']),'WORKFLOW_INACTIVE')
    evidence=ci_evidence(api,pub,files,pins,wf['id']);require(api.head()==head,'DEPLOYMENT_CHANGED')
    return dict(head=head,workflow_id=wf['id'],workflow_sha256=sha(files[WORKFLOW]),tree=pub['plan']['tree'],pins=pins,pr=pub['pr'],**evidence)

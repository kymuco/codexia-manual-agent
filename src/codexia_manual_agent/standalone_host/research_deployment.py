"""Read-only verification of the exact admitted DW89 PR76 deployment.

No publication or generic deployment admission. Exact content pins bind the
previously audited remote files; historical AST review remains historical.
"""
import base64
import io
import json
import stat
import subprocess
import zipfile
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError

from codexia_manual_agent.standalone_host import program_authority as j
from codexia_manual_agent.standalone_host import research_science as c
from codexia_manual_agent.standalone_host import research_protocol as s
from codexia_manual_agent.standalone_host import research_evidence as evidence
from codexia_manual_agent.standalone_host import research_remote_contract as w
from codexia_manual_agent.standalone_host.research_identity import MAX_ZIP, positive_int
from codexia_manual_agent.standalone_host.git_preparation import oid as blob
from codexia_manual_agent.standalone_host.research_deployment_assets import PUBLICATION_JSON, WORKFLOW_TEMPLATE

k=j
require=j.require
sha=evidence.sha
REPO=w.REPO
WORKFLOW=w.WORKFLOW
STEPS=w.STEPS
BASE='739e501d5b12f2a7041aa3a1aa1072f1e1b54d12'
BASE_TREE='68e6eb025b1c247fedcfeb2e6e5ab85e05580023'
BRANCH='codexia/dw89-short-v1'
PINS={
'.github/ar-diag-01/tools/dw87e_regime_campaign_v1.py':'4646414ee87ff413a47f38e2be2d7bfc41a8472f36f2d3586baacc264c7184b6',
'.github/ar-diag-01/tools/dw87e_regime_trace_runner_v1.py':'9abfe3df9c180ef05fbb9307b897d29c94fe7c29ea55ac041bce337d18a71d39',
'.github/dw88-mixed/plan.json':'7e18819165e24b6fc20ebfa6ac1687ca29c50f6ba3c03e88572567179a8d5bdd',
'.github/dw88-mixed/tools/dw88_mixed_runner_v1.py':'ad67e8b6609b9245e4d7aca35a9f3cec0a17c56c2184a9f10646029feb7eb477',
'.github/dw88-mixed/tools/dw88_mixed_science_v1.py':'c702715dbc6d8ce8d221989df32b569986488557b413cc2f1143eb8aa01a4436',
'.github/workflows/dw88-mixed-audit.yml':'34a04204b678678f70d7eacccc43122cc70e6fd96169f6f8e7564c98fb6af798',
'.github/workflows/dw88-mixed-campaign.yml':'d2014144171253c511cee3fc6bb181d3d7bdf3aa6415f1d4ebc80d9208273277'}

PRIOR={p:h for p,h in PINS.items() if p.endswith('.py')}
HEAD='0576d99d74c064a03628054de45316b6d7427718'
MERGE='3704c48c57a2fa9335719a899173cf77a9407838'
PLAN='d6bc6eef06779fcc55cc98069af788ce0d3e1b35bb47480f37364bfaaf5b52e2'
TEMPLATE_SHA='d249eb36d65d1b778bf638e8320c42dba7e7cbf26cdd626e705281267f00d7ee'
AUDIT_ID=440807650
CI_ID=289112897
AUDIT_RUN=47324679862
CI_RUN=47324679622
AUDIT_META=dict(id=15835327471,sha256='e8660e530c51e7527a3943210bd5536880908a2f4da44c604b9d3f89bfb36634',size=1079)

def workflow(pins):
    template=WORKFLOW_TEMPLATE
    require(template.count('@@PINS@@')==1 and template.count('@@CHECKSUMS@@')==1,'WORKFLOW_TEMPLATE')
    return template.replace('@@PINS@@',json.dumps(pins,sort_keys=True,separators=(',',':'))).replace('@@CHECKSUMS@@','\n'.join('          '+h+'  infra/'+p for p,h in sorted(pins.items()))).encode('utf8')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

class ReadAPI:
    """Bounded GET only; never forward token to the signed storage URL."""
    def __init__(self,token):
        c.require(type(token) is str and bool(token.strip()) and '\n' not in token and '\r' not in token,'GITHUB_READ_TOKEN_REQUIRED')
        self.token=token; self.opener=build_opener(NoRedirect())
    def _open(self,url,headers): return self.opener.open(Request(url,headers=headers,method='GET'),timeout=45)
    def _read(self,response,limit):
        with response as r:
            b=r.read(limit+1); c.require(len(b)<=limit,'HTTP_RESPONSE_SIZE'); return b
    def _request(self,suffix):
        return self._open('https://api.github.com/repos/'+REPO+suffix,{'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'codexia-ar-diag-01'})
    def run(self,run_id):
        c.require(positive_int(run_id),'RUN_IDENTITY')
        return evidence.strict_json(self._read(self._request('/actions/runs/'+str(run_id)),1_000_000))
    def artifacts(self,run_id):
        c.require(positive_int(run_id),'RUN_IDENTITY')
        return evidence.strict_json(self._read(self._request('/actions/runs/'+str(run_id)+'/artifacts?per_page=100'),1_000_000))
    def archive(self,artifact_id):
        c.require(positive_int(artifact_id),'ARTIFACT_ID')
        try: response=self._request('/actions/artifacts/'+str(artifact_id)+'/zip')
        except HTTPError as e:
            try:
                c.require(e.code in (302,303,307,308),'ARTIFACT_DOWNLOAD_FAILED')
                url=e.headers.get('Location',''); p=urlsplit(url); host=p.hostname or ''
                c.require(p.scheme=='https' and p.username is None and p.password is None and p.port in (None,443) and any(host.endswith(s) and len(host)>len(s) for s in ('.blob.core.windows.net','.actions.githubusercontent.com','.githubusercontent.com')),'ARTIFACT_REDIRECT_HOST')
            finally: e.close()
            try: response=self._open(url,{'User-Agent':'codexia-ar-diag-01'})
            except (OSError,ValueError) as exc: raise c.ContractError('ARTIFACT_STORAGE_READ_FAILED') from None
        return self._read(response,MAX_ZIP)



class API(ReadAPI):
    def get(self,p):return evidence.strict_json(self._read(self._request(p),4_000_000))
    def actor(self):
        x=self._open('https://api.github.com/user',{'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json','User-Agent':'codexia-dw88'})
        return evidence.strict_json(self._read(x,100_000))['login']
    def head(self):return self.get('/git/ref/heads/main')['object']['sha']
    def tree(self,ref):
        t=self.get('/git/trees/'+ref+'?recursive=1');require(t['truncated'] is False,'TREE_TRUNCATED')
        return {x['path']:(x['mode'],x['type'],x['sha']) for x in t['tree'] if x['type']!='tree'}
    def file(self,path,ref):
        require(path in PINS or path in publication()['plan']['files'],'FILE_PATH')
        x=self.get('/contents/'+path+'?ref='+ref)
        require(x['path']==path and x['type']=='file' and x['encoding']=='base64','FILE_META')
        data=base64.b64decode(''.join(x['content'].split()),validate=True)
        require(len(data)==x['size'] and blob(data)==x['sha'],'FILE_BLOB')
        return data


def check_identity(api):
    repo=api.get('');require(api.actor()==w.ACTOR and repo['id']==w.REPO_ID and repo['full_name']==w.REPO and repo['default_branch']=='main','REPOSITORY_IDENTITY')


def verify_payload(files):
    # The already approved publication manifest is itself pinned by PLAN.
    # Exact bytes, blob OIDs and sizes bind the source to that prior AST review;
    # this is not a validator for newly proposed deployments.
    expected=publication()['plan']['files']
    require(set(files)==set(expected),'PAYLOAD_PATHS')
    for path,raw in files.items():
        require(type(raw) is bytes and dict(sha256=sha(raw),blob=blob(raw),size=len(raw))==expected[path],'PUBLICATION_FILE_HASH:'+path)
    pins=pins_for(publication())
    require(files[WORKFLOW]==workflow(pins),'WORKFLOW_CHANGED')
    return pins


def runs(api,head,event):
    q=api.get('/actions/runs?'+urlencode(dict(head_sha=head,event=event,per_page=100)))
    require(q['total_count']==len(q['workflow_runs'])<=100,'RUN_LIST');return q['workflow_runs']

def check_jobs(api,rid,expected):
    j=api.get('/actions/runs/'+str(rid)+'/jobs?per_page=100');require(j['total_count']==len(j['jobs'])==len(expected),'JOB_COUNT');require({x['name'] for x in j['jobs']}==set(expected),'JOB_NAMES')
    for job in j['jobs']:
        require(job['status']=='completed' and job['conclusion']=='success','JOB_FAILED')
        steps={s['name']:s for s in job['steps']};require(all(name in steps and steps[name]['status']=='completed' and steps[name]['conclusion']=='success' for name in expected[job['name']]),'STEP_FAILED')


def check_run(run,head,event):
    require(run['head_sha']==head and run['event']==event and run['run_attempt']==1 and run['status']=='completed' and run['conclusion']=='success' and run['repository']['id']==run['head_repository']['id']==w.REPO_ID and run['actor']['login']==run['triggering_actor']['login']==w.ACTOR,'RUN_IDENTITY')

def artifact(api,rid,name,head,branch):
    a=api.artifacts(rid);require(a['total_count']==len(a['artifacts'])==1,'ARTIFACT_COUNT');x=a['artifacts'][0];z=x['workflow_run']
    require(x['name']==name and x['expired'] is False and positive_int(x['id']) and type(x['size_in_bytes']) is int and 0<x['size_in_bytes']<=MAX_ZIP and x['digest'].startswith('sha256:') and k.hex64(x['digest'][7:]),'ARTIFACT_META')
    require(z['id']==rid and z['repository_id']==z['head_repository_id']==w.REPO_ID and z['head_branch']==branch and z['head_sha']==head,'ARTIFACT_SOURCE');return dict(id=x['id'],sha256=x['digest'][7:],size=x['size_in_bytes'])

def fetch_archive(api,meta):
    raw=api.archive(meta['id']);require(len(raw)==meta['size'] and sha(raw)==meta['sha256'],'ARCHIVE_HASH');return raw


def fixture_plan():
    def rows(a, b):
        return [
            dict(mode='clean', samples=768),
            dict(mode=s.TARGET, samples=a),
            dict(mode='input-0.8', samples=1024),
            dict(mode=s.TARGET, samples=b),
            dict(mode='clean', samples=1664),
        ]
    return s.compile_proposal(
        dict(hypothesis='Implementation fixture only.', schedules=[rows(256, 384), rows(384, 256)]),
        predecessor='0' * 64,
        cycle=19,
    )


def scoring_fixture():
    """Independent known-output oracle, never actual selector performance."""
    plan = fixture_plan()
    data = []
    for i in range(2):
        for seed in plan['seeds']:
            samples = [[0., 0., 1., .5, 0.] for _ in range(4096)]
            samples[0][0] = float(i)
            data.append(dict(schedule=i, seed=seed, samples=samples))
    trace = dict(schema='codexia.dw89.short-trace.v1',
                 protocol_sha256=plan['protocol_sha256'], rows=data)

    def select(samples, _):
        schedule = plan['schedules'][int(samples[0][0])]
        result = [False] * 4096
        for seg in schedule:
            if seg['mode'] == s.TARGET:
                result[seg['start'] + 192:seg['end']] = [True] * (
                    seg['end'] - seg['start'] - 192
                )
        return result

    result = s._score(plan, trace, select)
    targets = {a['key']: a['mae']['adaptive'] for a in result['aggregates']
               if '/target/' in a['key']}
    require(len(targets) == 4, 'FIXTURE_TARGET_GROUPS')
    for key, value in targets.items():
        duration = int(key.split('/')[-1])
        require(value == (192 + .5 * (duration - 192)) / duration, 'FIXTURE_FULL_MAE')
        require(result['checks'][key + '/low'] == (duration == 384), 'FIXTURE_TARGET_GATE')
    require(result['assessment'] == 'hypothesis_fail', 'FIXTURE_ASSESSMENT')
    require(len(result['checks']) == 32, 'FIXTURE_GATE_COUNT')
    return dict(target_groups=4, full_mae_256=.875, full_mae_384=.75,
                gates=32, model_steps=0, assessment='hypothesis_fail')



def audit_value(raw,pins,wf_sha):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        require(len(raw)<=MAX_ZIP and len(z.infolist())==1 and z.namelist()==['audit.json'],'AUDIT_ZIP');item=z.infolist()[0];require(0<item.file_size<=16000 and not item.flag_bits&1 and stat.S_IFMT(item.external_attr>>16) in (0,stat.S_IFREG) and item.compress_type in (0,8),'AUDIT_ZIP_ENTRY')
        value=evidence.parse_exact(z.read('audit.json'))
    expected=dict(schema='codexia.dw89.implementation-audit.v1',frozen_source=c.FROZEN,source_tree_sha256=evidence.SOURCE_TREE,pins=pins,workflow_sha256=wf_sha,generator=dict(seed=880001,streams=3,samples=4096,model_steps=0),mask=dict(schedules=2,samples=8192,seed=469,model_steps=0),scorer=scoring_fixture(),facade=dict(seed=880001,model_steps=640,samples_per_trajectory=160,alphas=[.001,.1]),python='3.11.9',numpy='1.26.4',campaign_model_steps=0,execution_authorized=False,scientific_validity_verified=False)
    require(value==dict(expected,audit_sha256=c.digest(expected)),'AUDIT_RECOMPUTATION');return value


def publication_files(api,pub,ref):
    plan=pub['plan'];require(pub['plan_sha256']==k.digest(plan) and plan['base']==BASE and plan['branch']==BRANCH and plan['dispatch'] is False and plan['merge'] is False and positive_int(pub['pr']),'PUBLICATION_CHANGED')
    files={p:api.file(p,ref) for p in plan['files']};pins=verify_payload(files);require(plan['files']=={p:dict(sha256=sha(v),blob=blob(v),size=len(v)) for p,v in files.items()},'PUBLICATION_FILE_HASH')
    before=api.tree(BASE);require(not set(before)&set(files) and api.tree(ref)=={**before,**{p:('100644','blob',blob(v)) for p,v in files.items()}},'DEPLOYMENT_TREE')
    for p,h in PINS.items():require(sha(api.file(p,ref))==h,'OLD_PIN')
    return files,pins


def pr_shape(pr,pub):
    require(pr['head']['sha']==pub['head'] and pr['head']['ref']==BRANCH and pr['head']['repo']['id']==pr['base']['repo']['id']==w.REPO_ID and pr['base']['ref']=='main' and pr['commits']==1 and pr['changed_files']==len(pub['plan']['files']),'PR_SCOPE')



def token_from_gh():
    p=subprocess.run(['gh','auth','token','--hostname','github.com'],capture_output=True,timeout=30,check=False)
    c.require(p.returncode==0 and 0<len(p.stdout)<=4096,'GH_AUTH_REQUIRED')
    return p.stdout.decode().strip()



def publication():
    p=evidence.parse_exact(PUBLICATION_JSON.encode('utf8'))
    require(set(p)=={'plan','plan_sha256','head','pr'} and p['pr']==76 and p['head']==HEAD and p['plan_sha256']==PLAN==j.digest(p['plan']),'RESEARCH_PUBLICATION_PIN')
    require(sha(WORKFLOW_TEMPLATE.encode('utf8'))==TEMPLATE_SHA,'RESEARCH_TEMPLATE_PIN')
    return p


def pins_for(pub):
    return {**PRIOR,**{path:row['sha256'] for path,row in pub['plan']['files'].items() if path!=WORKFLOW}}


def validate(value):
    pub=publication();pins=pins_for(pub);wf=workflow(pins)
    require(sha(wf)==pub['plan']['files'][WORKFLOW]['sha256'] and blob(wf)==pub['plan']['files'][WORKFLOW]['blob'],'RESEARCH_WORKFLOW_PIN')
    expected=dict(head=MERGE,workflow_id=AUDIT_ID,workflow_sha256=sha(wf),tree=pub['plan']['tree'],pins=pins,pr=76,audit_run=AUDIT_RUN,ci_run=CI_RUN,audit_archive=AUDIT_META)
    require(type(value) is dict and set(value)==set(expected)|{'audit_sha256'} and {k:value[k] for k in expected}==expected and j.hex64(value['audit_sha256']),'RESEARCH_DEPLOYMENT_PIN')
    return value


def check_definition(api,path,wid,name):
    wf=api.get('/actions/workflows/'+str(wid));require(wf['id']==wid and wf['path']==path and wf['name']==name and wf['state']=='active','WORKFLOW_DEFINITION_CHANGED')


def check_exact_run(row,path,wid,rid,title,name):
    require(row['id']==rid and row['workflow_id']==wid and row['path'] in (path,path+'@refs/pull/76/merge') and row['display_title']==title and row['name']==name,'RUN_METADATA_CHANGED')
    check_run(row,HEAD,'pull_request')


def audit_evidence(api,pub,files,pins):
    require(pub==publication(),'RESEARCH_PUBLICATION_PIN')
    ci_path='.github/workflows/ci.yml'
    check_definition(api,WORKFLOW,AUDIT_ID,'DW89 short episode capability');check_definition(api,ci_path,CI_ID,'CI')
    rows=runs(api,HEAD,'pull_request')
    audit=[r for r in rows if r['workflow_id']==AUDIT_ID or r['path'].split('@')[0]==WORKFLOW]
    ci=[r for r in rows if r['workflow_id']==CI_ID or r['path'].split('@')[0]==ci_path]
    require(len(audit)==len(ci)==1,'AUDIT_OR_CI_MISSING')
    audit_title='DW89 Short '+HEAD;ci_title='DW89 short episode capability and audit'
    check_exact_run(audit[0],WORKFLOW,AUDIT_ID,AUDIT_RUN,audit_title,audit_title)
    check_exact_run(ci[0],ci_path,CI_ID,CI_RUN,ci_title,'CI')
    check_jobs(api,CI_RUN,{f'Python {x}':('Run Ruff','Run tests') for x in ('3.10','3.11','3.12')});check_jobs(api,AUDIT_RUN,{'short':STEPS})
    meta=artifact(api,AUDIT_RUN,'dw89-short-audit',HEAD,BRANCH);require(meta==AUDIT_META,'AUDIT_ARTIFACT_CHANGED')
    raw=fetch_archive(api,meta);value=audit_value(raw,pins,sha(files[WORKFLOW]))
    require(artifact(api,AUDIT_RUN,'dw89-short-audit',HEAD,BRANCH)==meta,'AUDIT_CHANGED')
    check_exact_run(api.run(AUDIT_RUN),WORKFLOW,AUDIT_ID,AUDIT_RUN,audit_title,audit_title)
    check_exact_run(api.run(CI_RUN),ci_path,CI_ID,CI_RUN,ci_title,'CI')
    return dict(audit_run=AUDIT_RUN,ci_run=CI_RUN,audit_archive=meta,audit_sha256=value['audit_sha256'])


def verified(api):
    require(type(api) is API,'RESEARCH_LIVE_API');pub=publication()
    check_identity(api);repo=api.get('');require(repo.get('private') is False and repo.get('archived') is False,'RESEARCH_PUBLIC_MAIN_REQUIRED');pr=api.get('/pulls/76');pr_shape(pr,pub);head=api.head()
    require(head==MERGE and pr['merged'] is True and pr['state']=='closed' and pr['merge_commit_sha']==head,'MERGE_NOT_EXACT')
    commit=api.get('/git/commits/'+head);require(commit['sha']==head and [x['sha'] for x in commit['parents']]==[BASE,HEAD] and commit['tree']['sha']==pub['plan']['tree'],'MERGE_TREE')
    files,pins=publication_files(api,pub,head);require(pins==pins_for(pub),'RESEARCH_PINS_CHANGED')
    evidence=audit_evidence(api,pub,files,pins);require(api.head()==head,'DEPLOYMENT_CHANGED')
    return validate(dict(head=head,workflow_id=AUDIT_ID,workflow_sha256=sha(files[WORKFLOW]),tree=pub['plan']['tree'],pins=pins,pr=76,**evidence))


def api_for(*,offline=False):
    if offline:
        class Denied:
            def open(self,*args,**kwargs):raise j.Blocked('HOST_RECOVERY_EXTERNAL_EFFECT_DENIED')
        api=API('offline-not-a-credential');api.opener=Denied();return api
    return API(token_from_gh())




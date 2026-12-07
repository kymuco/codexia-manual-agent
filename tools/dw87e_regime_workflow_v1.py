"""AR-DIAG-01 trusted workflow and independent trace archive verifier.
Read-only GitHub API. No dispatch, publication, merge or authority admission.
Expected identities must come from the trusted Host, not a model or archive.
"""
from dataclasses import dataclass, asdict
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from zipfile import ZipFile, ZIP_STORED, ZIP_DEFLATED, BadZipFile
from io import BytesIO
import argparse
import json
import os
import re
import stat
import subprocess
import sys
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87e_regime_trace_runner_v1 as runner

REPO = c.REPO
REPO_ID = 1255721057
ACTOR = 'kymuco'
WORKFLOW = '.github/workflows/ar-diag-01.yml'
HELPER_ROOT = '.github/ar-diag-01/tools'
HELPERS = ('dw87e_regime_campaign_v1.py','dw87e_regime_trace_runner_v1.py','dw87e_regime_workflow_v1.py')
PROTOCOL = '91cf6697bae982d6b12ce2490052be4558c0cf8a50c2f5a99511c4ff0976cccd'
SCHEMA = 'codexia.ar-diag-01.workflow-evidence.v1'
MAX_ZIP = 17_000_000
LIMITS = {'trace.json': c.MAX_TRACE_BYTES, 'result.json': 256_000, 'manifest.json': 16_000}
PHASES = ('diagnostic','policy')
TIMEOUT_MINUTES = 30


def sha(raw): return sha256(raw).hexdigest()
def hexstr(s,n): return type(s) is str and re.fullmatch('[0-9a-f]{'+str(n)+'}',s) is not None

def positive_int(v): return type(v) is int and 0 < v < 10**20

def artifact_name(phase):
    c.require(phase in PHASES,'WORKFLOW_PHASE')
    return 'ar-diag-01-'+phase

def raw_json(value): return c.canonical(value)+b'\n'

def parse_exact(raw):
    value=c.strict_json(raw)
    c.require(raw==raw_json(value),'NONCANONICAL_EVIDENCE')
    return value

@dataclass(frozen=True)
class Identity:
    campaign_id: str
    phase: str
    candidate: str
    head_sha: str
    workflow_sha256: str
    workflow_id: int
    run_id: int
    attempt: int = 1
    def __post_init__(self):
        c.require(hexstr(self.campaign_id,64) and self.phase in PHASES and self.candidate in c.CANDIDATES and hexstr(self.head_sha,40) and hexstr(self.workflow_sha256,64) and positive_int(self.workflow_id) and positive_int(self.run_id) and type(self.attempt) is int and self.attempt==1,'WORKFLOW_IDENTITY')


def verify_run(run, identity, *, complete=True):
    """Check API metadata, not scientific semantics or dispatch ownership."""
    i=identity
    c.require(type(run) is dict and run.get('id')==i.run_id and run.get('workflow_id')==i.workflow_id and run.get('run_attempt')==1,'RUN_IDENTITY')
    c.require(run.get('event')=='workflow_dispatch' and run.get('head_branch')=='main' and run.get('head_sha')==i.head_sha and run.get('path') in (WORKFLOW,WORKFLOW+'@refs/heads/main'),'RUN_SOURCE')
    c.require(run.get('repository',{}).get('id')==REPO_ID and run.get('head_repository',{}).get('id')==REPO_ID and run.get('actor',{}).get('login')==ACTOR and run.get('triggering_actor',{}).get('login')==ACTOR,'RUN_REPOSITORY_OR_ACTOR')
    c.require(run.get('display_title')=='AR-DIAG-01 '+i.campaign_id+' '+i.phase,'RUN_CAMPAIGN')
    if complete: c.require(run.get('status')=='completed' and run.get('conclusion')=='success','RUN_NOT_SUCCESSFUL')


def verify_artifact_list(data,identity,expected_zip_sha=None):
    c.require(type(data) is dict and data.get('total_count')==1 and type(data.get('artifacts')) is list and len(data['artifacts'])==1,'ARTIFACT_COUNT')
    a=data['artifacts'][0]; w=a.get('workflow_run',{})
    c.require(a.get('name')==artifact_name(identity.phase) and a.get('expired') is False and positive_int(a.get('id')) and type(a.get('size_in_bytes')) is int and 0<a['size_in_bytes']<=MAX_ZIP,'ARTIFACT_METADATA')
    c.require(w.get('id')==identity.run_id and w.get('repository_id')==REPO_ID and w.get('head_repository_id')==REPO_ID and w.get('head_branch')=='main' and w.get('head_sha')==identity.head_sha,'ARTIFACT_SOURCE')
    d=a.get('digest','')
    c.require(type(d) is str and d.startswith('sha256:') and hexstr(d[7:],64),'ARTIFACT_DIGEST_MISSING')
    if expected_zip_sha is not None: c.require(d[7:]==expected_zip_sha,'ARTIFACT_DIGEST_CHANGED')
    return a['id'],d[7:]


def read_zip(raw):
    c.require(type(raw) is bytes and 0<len(raw)<=MAX_ZIP,'ZIP_SIZE')
    try:
        with ZipFile(BytesIO(raw)) as z:
            entries=z.infolist()
            c.require(len(entries)==len(LIMITS) and {x.filename for x in entries}==set(LIMITS),'ZIP_MEMBERS')
            out={}
            for f in entries:
                kind=stat.S_IFMT(f.external_attr>>16)
                c.require(not f.is_dir() and kind in (0,stat.S_IFREG) and not f.flag_bits&1 and f.compress_type in (ZIP_STORED,ZIP_DEFLATED),'ZIP_MEMBER_TYPE')
                c.require(0<f.file_size<=LIMITS[f.filename] and 0<=f.compress_size<=MAX_ZIP,'ZIP_MEMBER_SIZE')
                with z.open(f) as h: b=h.read(LIMITS[f.filename]+1)
                c.require(len(b)==f.file_size,'ZIP_MEMBER_LENGTH'); out[f.filename]=b
            return out
    except (BadZipFile,OSError,RuntimeError,NotImplementedError) as exc:
        raise c.ContractError('INVALID_ZIP') from exc


def _prior_link(identity,prior_identity,prior_zip_sha,prior_result_sha):
    c.require(identity.phase=='policy' and prior_identity.phase=='diagnostic' and prior_identity.campaign_id==identity.campaign_id and prior_identity.candidate==identity.candidate and prior_identity.head_sha==identity.head_sha and prior_identity.workflow_id==identity.workflow_id and prior_identity.workflow_sha256==identity.workflow_sha256 and prior_identity.run_id!=identity.run_id and hexstr(prior_zip_sha,64) and hexstr(prior_result_sha,64),'PRIOR_IDENTITY')
    return dict(run_id=prior_identity.run_id,artifact_sha256=prior_zip_sha,result_sha256=prior_result_sha)


def bundle(trace,identity,*,prior_trace=None,prior=None):
    c.require(c.protocol_sha()==PROTOCOL,'PROTOCOL_CHANGED')
    if identity.phase=='diagnostic':
        c.require(prior_trace is None and prior is None,'UNEXPECTED_PRIOR')
        result=c.diagnostic(trace,identity.candidate)
    else:
        c.require(type(prior) is dict and set(prior)=={'run_id','artifact_sha256','result_sha256'} and positive_int(prior['run_id']) and prior['run_id']!=identity.run_id and hexstr(prior['artifact_sha256'],64) and hexstr(prior['result_sha256'],64),'PRIOR_REQUIRED')
        result=c.policy(prior_trace,trace,identity.candidate)
        c.require(result['diagnostic_result_sha256']==prior['result_sha256'],'PRIOR_RESULT_CHANGED')
    tr,rs=raw_json(trace),raw_json(result)
    c.require(len(tr)<=LIMITS['trace.json'] and len(rs)<=LIMITS['result.json'],'EVIDENCE_SIZE')
    manifest=dict(schema=SCHEMA,protocol_sha256=PROTOCOL,scientific_sha=c.FROZEN,repository=REPO,repository_id=REPO_ID,workflow_path=WORKFLOW,identity=asdict(identity),prior=prior,trace_file_sha256=sha(tr),result_file_sha256=sha(rs),result_sha256=result['result_sha256'],model_steps=c.contract()['max_model_steps'][identity.phase],python='3.11.9',numpy='1.26.4',execution_authorized=False,work_completion=False,scientific_validity_verified=False)
    return {'trace.json':tr,'result.json':rs,'manifest.json':raw_json(manifest)}


def verify_archive(raw,identity,expected_zip_sha,*,prior_raw=None,prior_identity=None,prior_zip_sha=None,prior_result_sha=None):
    """Recompute all metrics and verify exact archive/lineage against Host receipts."""
    c.require(type(identity) is Identity and hexstr(expected_zip_sha,64) and sha(raw)==expected_zip_sha,'ZIP_DIGEST')
    data=read_zip(raw); trace=parse_exact(data['trace.json']); prior_trace=None; prior=None
    if identity.phase=='policy':
        c.require(type(prior_identity) is Identity,'PRIOR_REQUIRED')
        prior=_prior_link(identity,prior_identity,prior_zip_sha,prior_result_sha)
        verified=verify_archive(prior_raw,prior_identity,prior_zip_sha)
        c.require(verified['result']['result']=='diagnostic_pass' and verified['result']['result_sha256']==prior_result_sha,'DIAGNOSTIC_GATE_CLOSED')
        prior_trace=verified['trace']
    else: c.require(all(x is None for x in (prior_raw,prior_identity,prior_zip_sha,prior_result_sha)),'UNEXPECTED_PRIOR')
    expected=bundle(trace,identity,prior_trace=prior_trace,prior=prior)
    c.require(data==expected,'EVIDENCE_RECOMPUTATION_MISMATCH')
    return dict(identity=asdict(identity),archive_sha256=expected_zip_sha,manifest=parse_exact(data['manifest.json']),trace=trace,result=parse_exact(data['result.json']))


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
        return c.strict_json(self._read(self._request('/actions/runs/'+str(run_id)),1_000_000))
    def artifacts(self,run_id):
        c.require(positive_int(run_id),'RUN_IDENTITY')
        return c.strict_json(self._read(self._request('/actions/runs/'+str(run_id)+'/artifacts?per_page=100'),1_000_000))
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


def fetch_verified(api,identity,*,prior_raw=None,prior_identity=None,prior_zip_sha=None,prior_result_sha=None,expected_zip_sha=None):
    verify_run(api.run(identity.run_id),identity)
    aid,sha_=verify_artifact_list(api.artifacts(identity.run_id),identity,expected_zip_sha)
    raw=api.archive(aid)
    value=verify_archive(raw,identity,sha_,prior_raw=prior_raw,prior_identity=prior_identity,prior_zip_sha=prior_zip_sha,prior_result_sha=prior_result_sha)
    verify_run(api.run(identity.run_id),identity)
    c.require(verify_artifact_list(api.artifacts(identity.run_id),identity,sha_)==(aid,sha_),'ARTIFACT_CHANGED_DURING_READ')
    return raw,value


def check_checkout(root,head):
    root=Path(root).resolve(strict=True)
    def git(*args): return subprocess.check_output(['git','-C',str(root),*args],timeout=30)
    c.require(Path(git('rev-parse','--show-toplevel').decode().strip()).resolve()==root and git('rev-parse','HEAD').decode().strip()==head and not git('status','--porcelain','--untracked-files=all'),'INFRA_CHECKOUT')
    for path in (WORKFLOW,*(HELPER_ROOT+'/'+n for n in HELPERS)):
        f=root/path; c.require(f.is_file() and not f.is_symlink() and f.read_bytes()==git('show',head+':'+path),'INFRA_BLOB:'+path)
    c.require(Path(__file__).resolve()==(root/HELPER_ROOT/HELPERS[-1]).resolve() and Path(c.__file__).resolve()==(root/HELPER_ROOT/HELPERS[0]).resolve() and Path(runner.__file__).resolve()==(root/HELPER_ROOT/HELPERS[1]).resolve(),'INFRA_MODULE_ORIGIN')
    return sha((root/WORKFLOW).read_bytes())


def confirmation(campaign,phase,candidate,prior_result):
    return 'RUN-AR-DIAG-01:'+campaign+':'+phase+':'+candidate+':'+PROTOCOL+':'+prior_result


def inputs(env):
    phase,candidate,campaign=env.get('AR_PHASE'),env.get('AR_CANDIDATE'),env.get('AR_CAMPAIGN')
    c.require(phase in PHASES and candidate in c.CANDIDATES and hexstr(campaign,64),'WORKFLOW_INPUTS')
    rid,zip_sha,result_sha=(env.get(k,'') for k in ('AR_PRIOR_RUN','AR_PRIOR_ZIP','AR_PRIOR_RESULT'))
    if phase=='diagnostic': c.require((rid,zip_sha,result_sha)==('none','none','none'),'UNEXPECTED_PRIOR')
    else: c.require(re.fullmatch('[1-9][0-9]{0,19}',rid) is not None and hexstr(zip_sha,64) and hexstr(result_sha,64),'PRIOR_INPUTS')
    c.require(env.get('AR_CONFIRM')==confirmation(campaign,phase,candidate,result_sha),'CONFIRMATION_MISMATCH')
    return campaign,phase,candidate,rid,zip_sha,result_sha


def runner_main(env=None):
    env=os.environ if env is None else env
    c.require(env.get('GITHUB_REPOSITORY')==REPO and env.get('GITHUB_REPOSITORY_ID')==str(REPO_ID) and env.get('GITHUB_ACTOR')==ACTOR and env.get('GITHUB_TRIGGERING_ACTOR')==ACTOR and env.get('GITHUB_REF')=='refs/heads/main' and env.get('GITHUB_EVENT_NAME')=='workflow_dispatch' and env.get('GITHUB_RUN_ATTEMPT')=='1','WORKFLOW_ENVIRONMENT')
    head=env.get('GITHUB_SHA'); c.require(hexstr(head,40) and env.get('GITHUB_WORKFLOW_SHA')==head and env.get('GITHUB_WORKFLOW_REF')==REPO+'/'+WORKFLOW+'@refs/heads/main','WORKFLOW_HEAD')
    campaign,phase,candidate,rid,zip_sha,result_sha=inputs(env)
    workspace=Path(env['GITHUB_WORKSPACE']); infra=workspace/'infra'; frozen=workspace/'frozen'
    digest=check_checkout(infra,head); root=runner.check_source(frozen)
    c.require(c.protocol_sha()==PROTOCOL,'PROTOCOL_CHANGED')
    api=ReadAPI(env.get('GH_TOKEN')); run_id=int(env['GITHUB_RUN_ID']); current=api.run(run_id)
    ident=Identity(campaign,phase,candidate,head,digest,current['workflow_id'],run_id)
    verify_run(current,ident,complete=False)
    prior_trace=None; prior=None
    if phase=='policy':
        pi=Identity(campaign,'diagnostic',candidate,head,digest,ident.workflow_id,int(rid)); prior=_prior_link(ident,pi,zip_sha,result_sha)
        _,v=fetch_verified(api,pi,expected_zip_sha=zip_sha)
        c.require(v['result']['result']=='diagnostic_pass' and v['result']['result_sha256']==result_sha,'DIAGNOSTIC_GATE_CLOSED')
        prior_trace=v['trace']
    # Do not pass the workflow token on to scientific code or its subprocesses.
    os.environ.pop('GH_TOKEN',None); os.environ.pop('GITHUB_TOKEN',None)
    del api
    dest=Path(env['RUNNER_TEMP'])/'ar-diag-01-evidence'; c.require(not dest.exists(),'OUTPUT_EXISTS')
    trace=runner.collect(phase,candidate,*runner.api(root)); runner.check_source(root); c.require(check_checkout(infra,head)==digest,'WORKFLOW_CHANGED')
    files=bundle(trace,ident,prior_trace=prior_trace,prior=prior)
    dest.mkdir(exist_ok=False)
    for name in ('trace.json','result.json','manifest.json'):
        with (dest/name).open('xb') as f: f.write(files[name])
    result=parse_exact(files['result.json']); print('AR_DIAG_01_RESULT='+result['result']); print('AR_DIAG_01_RESULT_SHA256='+result['result_sha256']); print('AR_DIAG_01_TRACE_FILE_SHA256='+sha(files['trace.json']))

if __name__=='__main__': runner_main()

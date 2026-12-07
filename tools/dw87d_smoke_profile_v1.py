"""Exact DW854 smoke deployment profile. Read-only preflight and report checks.
No authority, workflow dispatch, model send, or PR creation in this module.
"""
import argparse, base64, hashlib, json, math, re
from dataclasses import asdict
from pathlib import Path
from uuid import UUID
from tools import dw84_unified_research_v1 as u
from tools.dw87d_program_effect_authority_v1 import ProgramStop, require

REPO='kymuco/codexia-remote-smoke'
REPO_ID=1475634994
ACTOR='kymuco'
BASE='eca9f5ec700681b29d104048bddf25b5f006aa60'
WORKFLOW_ID=434410931
WORKFLOW_PATH='.github/workflows/codexia-unified-smoke.yml'
WORKFLOW_SHA='0bbf541b3f9448c9ace0fa2aed1ebc236243d6823503714768e40228711f2570'
WORKFLOW_BLOB='7ef4b1d6707f1a7fcbcf0ce06b274449bd1e1e82'
PATH='experiments/dw854/predictor.py'
ARTIFACT='codexia-unified-evidence'
MODES=('negative','positive')
SCHEMA='codexia.dw87d.live-smoke-profile.v1'
POLICY='exact pinned main; one predictor file; restricted workflow; two distinct modes; report arithmetic independently checked; no merge, no TDNR-02B'
OBS=30

def profile():
    return dict(schema=SCHEMA,policy=POLICY,repository=REPO,repository_id=REPO_ID,actor=ACTOR,base_sha=BASE,workflow_id=WORKFLOW_ID,workflow_path=WORKFLOW_PATH,workflow_sha256=WORKFLOW_SHA,workflow_blob=WORKFLOW_BLOB,path=PATH,artifact_name=ARTIFACT,modes=list(MODES),max_observations=OBS)

def candidates():
    return [dict(repository=REPO,actor=ACTOR,workflow_id=WORKFLOW_ID,workflow_path=WORKFLOW_PATH,workflow_sha256=WORKFLOW_SHA,ref='main',head_sha=BASE,inputs_json=u.p.canonical(dict(mode=m,source_sha=u.SENTINEL))) for m in MODES]

def provider():
    return u.UnifiedProvider(u.dev.DevelopmentScope(REPO,'main',BASE,(PATH,),OBS),u.p.ProbeScope(u.p.canonical(candidates()),ARTIFACT,max_observations=OBS),role_format=u.decoder.ESCAPE,deployment_mode=u.SAME_REF)

def check_provider(p):
    q=provider()
    require(type(p) is u.UnifiedProvider and (p.scope,p.probe,p.pack,p.binding,p.roles,p.selector,p.role_format,p.deployment_mode,p._instructions)==(q.scope,q.probe,q.pack,q.binding,q.roles,q.selector,q.role_format,q.deployment_mode,q._instructions),'LIVE_SMOKE_PROVIDER_CHANGED')


def remote_preflight(api=None):
    # Inert grant used only to instantiate the existing GET allowlist. No ledger.
    if api is None:
        g=u.d.DispatchGrant(work_id=str(UUID(int=1)),need_digest='0'*64,store_path=str(Path.cwd().resolve()),expires_unix=1,**candidates()[0])
        api=u.d.GitHubDispatchApi(g)
    def get(endpoint):
        return api.call('GET',endpoint)
    root='repos/'+REPO
    def head(): return get(root+'/git/ref/heads/main').get('object',{}).get('sha')
    require(head()==BASE,'LIVE_MAIN_CHANGED')
    require(get('user').get('login')==ACTOR,'LIVE_ACTOR_CHANGED')
    r=get(root)
    require(r.get('id')==REPO_ID and r.get('full_name')==REPO and r.get('archived') is False and r.get('default_branch')=='main','LIVE_REPOSITORY_CHANGED')
    w=get(root+'/actions/workflows/'+str(WORKFLOW_ID))
    require(w.get('id')==WORKFLOW_ID and w.get('path')==WORKFLOW_PATH and w.get('state')=='active','LIVE_WORKFLOW_CHANGED')
    f=get(root+'/contents/'+WORKFLOW_PATH+'?ref='+BASE)
    require(f.get('type')=='file' and f.get('path')==WORKFLOW_PATH and f.get('encoding')=='base64' and f.get('sha')==WORKFLOW_BLOB,'LIVE_WORKFLOW_METADATA_CHANGED')
    data=base64.b64decode(''.join(f['content'].split()),validate=True)
    require(hashlib.sha256(data).hexdigest()==WORKFLOW_SHA and hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()==WORKFLOW_BLOB,'LIVE_WORKFLOW_BYTES_CHANGED')
    require(head()==BASE,'LIVE_MAIN_CHANGED_DURING_PREFLIGHT')
    p=provider(); check_provider(p)
    return dict(profile=profile(),profile_sha256=u.p.sha(u.p.canonical(profile())),pack_digest=p.pack.binding_digest,workflow_digest=p.binding.binding_digest,github_writes=0,model_sends=0,experiment_dispatches=0,authority='none; read-only observation, not a lock')


def validate_report(text,*,source_sha,run_id,run_attempt,mode):
    require(type(text) is str and 0<len(text.encode('utf-8'))<=8192,'LIVE_REPORT_SIZE')
    def pairs(items):
        d={}
        for k,v in items:
            require(k not in d,'LIVE_REPORT_DUPLICATE_KEY'); d[k]=v
        return d
    def invalid(_): raise ProgramStop('LIVE_REPORT_NONFINITE')
    d=json.loads(text,object_pairs_hook=pairs,parse_constant=invalid)
    fields={'schema','source_sha','run_id','run_attempt','mode','inputs','predicted','expected','absolute_errors','mae'}
    require(type(d) is dict and set(d)==fields and d['schema']=='codexia.dw854.predictor.v1','LIVE_REPORT_SCHEMA')
    require(type(source_sha) is str and re.fullmatch('[0-9a-f]{40}',source_sha) and source_sha!=BASE and type(run_id) is int and run_id>0 and type(run_attempt) is int and run_attempt==1 and mode in MODES,'LIVE_REPORT_EXPECTED_IDENTITY')
    require(d['source_sha']==source_sha and type(d['run_id']) is int and d['run_id']==run_id and type(d['run_attempt']) is int and d['run_attempt']==run_attempt and d['mode']==mode,'LIVE_REPORT_IDENTITY')
    xs=list(range(-10,-3)) if mode=='negative' else list(range(4,11))
    for k in ('inputs','predicted','expected','absolute_errors'):
        require(type(d[k]) is list and len(d[k])==7 and all(type(v) is int for v in d[k]),'LIVE_REPORT_ARRAY:'+k)
    require(d['inputs']==xs and all(abs(v)<=10**9 for v in d['predicted']),'LIVE_REPORT_INPUT_OR_BOUND')
    expected=[x*x+x for x in xs]
    errors=[abs(x-y) for x,y in zip(d['predicted'],expected)]
    require(d['expected']==expected and d['absolute_errors']==errors,'LIVE_REPORT_ARITHMETIC')
    mae=sum(errors)/len(xs)
    require(type(d['mae']) in (int,float) and abs(d['mae'])<=2*10**9 and math.isfinite(d['mae']) and d['mae']==mae,'LIVE_REPORT_MAE')
    return dict(mode=mode,source_sha=source_sha,run_id=run_id,run_attempt=run_attempt,inputs=xs,predicted=d['predicted'],expected=expected,absolute_errors=errors,mae=mae,absolute_error_sum=sum(errors),exact_match=not any(errors))


def validate_pair(reports):
    require(type(reports) is list and len(reports)==2,'LIVE_TWO_REPORTS_REQUIRED')
    rows={}
    for r in reports:
        require(type(r) is dict and type(r.get('choice')) is int and r['choice'] in (0,1),'LIVE_REPORT_CHOICE')
        mode=MODES[r['choice']]; require(mode not in rows,'LIVE_DUPLICATE_MODE')
        require(r.get('workflow_head_sha')==BASE and r.get('workflow_sha256')==WORKFLOW_SHA,'LIVE_REPORT_WORKFLOW')
        text=r['report_json_text']; require(u.p.sha(text)==r['report_sha256'],'LIVE_REPORT_HASH')
        rows[mode]=validate_report(text,source_sha=r['source_sha'],run_id=r['run_id'],run_attempt=r['run_attempt'],mode=mode)
    x,y=(rows[m] for m in MODES)
    require(x['source_sha']==y['source_sha'] and x['run_id']!=y['run_id'],'LIVE_REPORT_PAIR_IDENTITY')
    return rows


def comparison_catalog(rows):
    def direction(a,b): return 'higher' if a>b else 'lower' if a<b else 'equal'
    out={}
    for m in MODES:
        r=rows[m]; out[f'smoke/{m}/mae/zero-target']=dict(mean_direction=direction(r['absolute_error_sum'],0),mae=r['mae'],target_mae=0,run_id=r['run_id'],exact_match=r['exact_match'])
    x,y=(rows[m] for m in MODES)
    out['smoke/positive/mae/negative']=dict(mean_direction=direction(y['absolute_error_sum'],x['absolute_error_sum']),positive_mae=y['mae'],negative_mae=x['mae'],positive_run=y['run_id'],negative_run=x['run_id'])
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('action',choices=['preflight']); p.parse_args()
    print(json.dumps(remote_preflight(),indent=2)); print('DW87D_LIVE_SMOKE_PREFLIGHT_PASS; MODEL_SENDS=0; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0; GRANT_ADMITTED=NO')
if __name__=='__main__': main()

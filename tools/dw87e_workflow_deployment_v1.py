"""Operator-only deployment of the exact AR-DIAG-01 workflow bundle.
Read-only preflight/postflight; publish requires a fresh explicit digest approval.
Never merge, dispatch research, change an existing branch, or grant authority.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87e_regime_workflow_v1 as w

ROOT=Path(__file__).resolve().parent.parent
WORKFLOW_SHA='9c980ff58152468c8d0c5bc2ba201c84a51865c7f1f367fc789afc48303614dc'
HELPER_HASHES={
 'dw87e_regime_campaign_v1.py':'f732902cb967355135961ab6be8af53a2e0cd4f6b4174d94668fb65b6a81ba7f',
 'dw87e_regime_trace_runner_v1.py':'e366abbfab648a1bc29fa1dccdb9c3fec956b43a7e59706b79d3f27a2e041c49',
 'dw87e_regime_workflow_v1.py':'9eb05346fb54fea37f27396b4581bc9142328d82d1ee38604b04444c0ce029e1',
}
BRANCH='codexia/infra-ar-diag-01-'+WORKFLOW_SHA[:12]
SCHEMA='codexia.ar-diag-01.operator-deployment.v1'


def blob(data): return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()

def files(root=ROOT):
    result={w.WORKFLOW:(root/'tests/fixtures/dw87e_workflow/workflow.txt').read_bytes()}
    c.require(w.sha(result[w.WORKFLOW])==WORKFLOW_SHA,'WORKFLOW_BYTES_CHANGED')
    for name,h in HELPER_HASHES.items():
        raw=(root/'tools'/name).read_bytes(); c.require(w.sha(raw)==h,'HELPER_BYTES_CHANGED:'+name)
        result[w.HELPER_ROOT+'/'+name]=raw
    c.require(c.protocol_sha()==w.PROTOCOL,'PROTOCOL_CHANGED')
    return result

def plan(root=ROOT):
    data=files(root)
    return dict(schema=SCHEMA,repository=w.REPO,repository_id=w.REPO_ID,base_sha=c.MAIN,branch=BRANCH,protocol_sha256=w.PROTOCOL,workflow_sha256=WORKFLOW_SHA,files=[dict(path=p,sha256=w.sha(b),git_blob=blob(b),size=len(b)) for p,b in sorted(data.items())],max_draft_prs=1,merge=False,experiment_dispatches=0,execution_authorized=False)


def gh_get(path):
    raw=subprocess.check_output(['gh','api','--method','GET',path],timeout=60)
    c.require(len(raw)<=8_000_000,'GITHUB_JSON_SIZE')
    return c.strict_json(raw)

def base_path(): return 'repos/'+w.REPO

def head(get):
    v=get(base_path()+'/git/ref/heads/main'); h=v.get('object',{}).get('sha')
    c.require(v.get('ref')=='refs/heads/main' and v.get('object',{}).get('type')=='commit' and w.hexstr(h,40),'MAIN_HEAD')
    return h

def tree(get,sha):
    d=get(base_path()+'/git/trees/'+sha+'?recursive=1')
    c.require(d.get('truncated') is False and type(d.get('tree')) is list,'TREE_INCOMPLETE')
    out={}
    for e in d['tree']:
        p=e.get('path'); c.require(type(p) is str and p not in out and e.get('type') in ('blob','tree','commit') and w.hexstr(e.get('sha'),40),'TREE_ENTRY')
        out[p]=(e['type'],e.get('mode'),e['sha'])
    return out

def repository(get):
    d=get(base_path()); c.require(d.get('id')==w.REPO_ID and d.get('full_name')==w.REPO and d.get('archived') is False and d.get('default_branch')=='main','REPOSITORY_CHANGED')
    c.require(get('user').get('login')==w.ACTOR,'OPERATOR_CHANGED')

def preflight(get=gh_get,root=ROOT):
    p=plan(root); repository(get); c.require(head(get)==c.MAIN,'PREDEPLOY_MAIN_CHANGED')
    t=tree(get,c.MAIN)
    for f in p['files']:
        path=f['path']; c.require(path not in t and not any(x.startswith(path+'/') for x in t),'DEPLOY_PATH_EXISTS:'+path)
        for parent in Path(path).parents:
            s=parent.as_posix()
            if s!='.' and s in t: c.require(t[s][0]=='tree','DEPLOY_PARENT_NOT_TREE')
    c.require(head(get)==c.MAIN,'MAIN_CHANGED_DURING_PREFLIGHT')
    return dict(plan=p,plan_sha256=c.digest(p),authority='none; operator infrastructure proposal; read-only observation, not a lock',github_writes=0,model_sends=0,experiment_dispatches=0)

def postflight(get=gh_get,root=ROOT):
    p=plan(root); repository(get); h=head(get); c.require(h!=c.MAIN,'WORKFLOW_NOT_DEPLOYED')
    old=tree(get,c.MAIN); new=tree(get,h)
    old={k:v for k,v in old.items() if v[0]!='tree'}; new={k:v for k,v in new.items() if v[0]!='tree'}
    wanted={f['path']:('blob','100644',f['git_blob']) for f in p['files']}
    c.require(not set(old)&set(wanted) and new=={**old,**wanted},'DEPLOYMENT_TREE_DIFF')
    # Verify ancestry as well as exact file identity.
    cmp=get(base_path()+'/compare/'+c.MAIN+'...'+h)
    c.require(cmp.get('status')=='ahead' and cmp.get('merge_base_commit',{}).get('sha')==c.MAIN,'DEPLOYMENT_ANCESTRY')
    wf=get(base_path()+'/actions/workflows/ar-diag-01.yml')
    c.require(wf.get('path')==w.WORKFLOW and wf.get('state')=='active' and w.positive_int(wf.get('id')),'WORKFLOW_NOT_ACTIVE')
    c.require(head(get)==h,'MAIN_CHANGED_DURING_POSTFLIGHT')
    profile=dict(schema='codexia.ar-diag-01.deployed-profile.v1',repository=w.REPO,repository_id=w.REPO_ID,actor=w.ACTOR,head_sha=h,workflow_path=w.WORKFLOW,workflow_sha256=WORKFLOW_SHA,workflow_id=wf['id'],protocol_sha256=w.PROTOCOL,files=p['files'],timeout_minutes=w.TIMEOUT_MINUTES,max_dispatches=2,max_compute_minutes=2*w.TIMEOUT_MINUTES,authority='none; read-only observation, not a lock',execution_authorized=False)
    return dict(profile=profile,profile_sha256=c.digest(profile),github_writes=0,model_sends=0,experiment_dispatches=0)


def write_once(path,value):
    with path.open('xb') as h:
        h.write(w.raw_json(value)); h.flush(); os.fsync(h.fileno())

def publish(destination,approval=None):
    """Explicit human-only path. No automatic retry after push/PR ambiguity."""
    dest=Path(destination).resolve(); c.require(not dest.exists(),'DEPLOYMENT_DIRECTORY_EXISTS')
    observed=preflight(); expected='PUBLISH AR-DIAG-01 '+observed['plan_sha256']
    print(json.dumps(observed,indent=2)); print('This creates only a new isolated branch and draft infrastructure PR. Existing PR checks may run. No merge or research dispatch.')
    if approval is None: approval=input('Type '+expected+': ')
    c.require(approval==expected,'DEPLOYMENT_CONFIRMATION_REQUIRED')
    # Recheck after the human approval, before staging or publishing.
    c.require(preflight()==observed,'DEPLOYMENT_PREFLIGHT_CHANGED')
    dest.mkdir(parents=True,exist_ok=False); write_once(dest/'plan.json',observed)
    repo=dest/'checkout'; hooks=dest/'empty-hooks'; hooks.mkdir()
    url='https://github.com/'+w.REPO+'.git'
    def run(args,timeout=120): return subprocess.check_output(args,stderr=None,timeout=timeout).decode('utf-8').strip()
    def git(*args): return run(['git','-C',str(repo),'-c','core.hooksPath='+str(hooks),'-c','core.autocrlf=false','-c','commit.gpgsign=false',*args])
    run(['git','clone','--no-checkout','--depth','1','--single-branch','--branch','main','--config','core.autocrlf=false','--',url,str(repo)])
    git('checkout','--detach',c.MAIN)
    c.require(git('rev-parse','HEAD')==c.MAIN and git('status','--porcelain','--untracked-files=all')=='','DEPLOYMENT_CHECKOUT')
    data=files()
    for name,raw in data.items():
        f=repo/name; c.require(not f.exists() and f.resolve().is_relative_to(repo),'DEPLOYMENT_PATH_CHANGED'); f.parent.mkdir(parents=True,exist_ok=True)
        with f.open('xb') as h: h.write(raw)
    git('add','--',*data)
    changes=git('diff','--cached','--name-status','--no-renames').splitlines()
    c.require(sorted(changes)==sorted('A\t'+p for p in data),'DEPLOYMENT_STAGED_SCOPE')
    git('commit','-m','ci: add reviewed AR-DIAG-01 bounded trace workflow')
    commit=git('rev-parse','HEAD'); c.require(w.hexstr(commit,40) and git('rev-list','--parents','-n','1',commit)==commit+' '+c.MAIN,'DEPLOYMENT_COMMIT_PARENT')
    c.require(sorted(git('diff','--name-status','--no-renames',c.MAIN,commit).splitlines())==sorted('A\t'+p for p in data),'DEPLOYMENT_COMMIT_SCOPE')
    for name,raw in data.items():
        c.require(git('rev-parse',commit+':'+name)==blob(raw),'DEPLOYMENT_COMMIT_BLOB')
    c.require(git('status','--porcelain','--untracked-files=all')=='' and preflight()==observed,'DEPLOYMENT_CHANGED_BEFORE_PUSH')
    ref='refs/heads/'+BRANCH
    c.require(git('ls-remote','--heads',url,ref)=='','DEPLOYMENT_BRANCH_EXISTS')
    write_once(dest/'push-intent.json',dict(commit=commit,ref=ref,plan_sha256=observed['plan_sha256']))
    # Empty expected value means CREATE ONLY: the remote ref must not exist.
    # No existing branch can be force-updated, even if created after ls-remote.
    git('-c','credential.helper=','-c','credential.helper=!gh auth git-credential','push','--force-with-lease='+ref+':',url,commit+':'+ref)
    c.require(git('ls-remote','--heads',url,ref)==commit+'\t'+ref,'DEPLOYMENT_PUSH_UNVERIFIED')
    c.require(head(gh_get)==c.MAIN,'MAIN_CHANGED_AFTER_PUSH')
    write_once(dest/'pr-intent.json',dict(commit=commit,branch=BRANCH,base=c.MAIN))
    pr=run(['gh','pr','create','--repo',w.REPO,'--head',BRANCH,'--base','main','--draft','--title','AR-DIAG-01 trusted workflow infrastructure','--body','Operator-authorized infrastructure only. Exact four new files, pinned protocol '+w.PROTOCOL+'. Review before merge. No research dispatch or execution grant.'],120)
    c.require(re_full_pr(pr),'DEPLOYMENT_PR_URL')
    record=gh_get(base_path()+'/pulls/'+pr.rsplit('/',1)[-1])
    c.require(record.get('draft') is True and record.get('merged') is False and record.get('state')=='open' and record.get('base',{}).get('sha')==c.MAIN and record.get('head',{}).get('sha')==commit and record.get('head',{}).get('repo',{}).get('id')==w.REPO_ID and record.get('changed_files')==len(data),'DEPLOYMENT_PR_UNVERIFIED')
    result=dict(pr=pr,commit=commit,plan_sha256=observed['plan_sha256'],draft=True,merge=False,experiment_dispatches=0,execution_authorized=False)
    write_once(dest/'published.json',result); return result

def re_full_pr(url):
    import re
    return re.fullmatch('https://github.com/'+re.escape(w.REPO)+'/pull/[1-9][0-9]*',url) is not None

def main():
    p=argparse.ArgumentParser(description=__doc__); s=p.add_subparsers(dest='action',required=True)
    s.add_parser('preflight'); s.add_parser('postflight'); a=s.add_parser('publish'); a.add_argument('--root',required=True,type=Path)
    args=p.parse_args(); result=preflight() if args.action=='preflight' else postflight() if args.action=='postflight' else publish(args.root)
    print(json.dumps(result,indent=2)); print({'preflight':'DW87E_WORKFLOW_DEPLOYMENT_PREFLIGHT_PASS','postflight':'DW87E_WORKFLOW_DEPLOYED_PROFILE_PASS','publish':'DW87E_WORKFLOW_DRAFT_PR_RECORDED'}[args.action]+'; MODEL_SENDS=0; EXPERIMENT_DISPATCHES=0; EXECUTION_AUTHORIZED=NO')

if __name__=='__main__': main()

"""Project settings and convenient admission. No second Work owner.
`create`/`new` are local-only (plus GETs). `launch` requires a separate exact
START after registering an ungranted Work, then ticks only that Work.
Private source disclosure and CI execution must be explicitly authorized in the
project specification; the selected exact snapshot remains bound to each Work.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
from uuid import uuid4

from tools import dw92c_admission_v1 as admission, dw92c_registry_v1 as registry
from tools import dw92c_host_v1 as host, dw85_standalone_driver_v1 as rt
from tools import dw89_program_v1 as j

SPEC='codexia.dw92d.project-spec.v1'
SCHEMA='codexia.dw92d.project.v1'
FIELDS={'schema','project','repository','repository_private','allow_model_source','allow_candidate_ci','source_paths','edit_paths','default_paths','default_edit_paths','execution','repair_steps','auth_file','max_rounds'}


def name(value):
    j.require(type(value) is str and re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}',value),'PROJECT_NAME')
    return value


def repo_name(value):
    j.require(type(value) is str and re.fullmatch(r'[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+',value) and '..' not in value,'PROJECT_REPOSITORY')
    return value


def path_list(value):
    j.require(type(value) is list and value and all(type(x) is str and admission.prep.repo.allowed_path(x)==x for x in value) and len({x.casefold() for x in value})==len(value),'PROJECT_PATHS')
    return list(value)


def validate_spec(spec):
    j.require(type(spec) is dict and set(spec)==FIELDS and spec['schema']==SPEC,'PROJECT_SPEC_FIELDS')
    name(spec['project']);repo_name(spec['repository'])
    j.require(type(spec['repository_private']) is bool and spec['allow_model_source'] is True and spec['allow_candidate_ci'] is True,'PROJECT_EXPLICIT_SOURCE_AND_CI_APPROVAL')
    paths=path_list(spec['source_paths']);edits=path_list(spec['edit_paths']);default=path_list(spec['default_paths']);de=path_list(spec['default_edit_paths'])
    j.require(set(edits)<=set(paths) and set(default)<=set(paths) and set(de)<=set(default)&set(edits),'PROJECT_SCOPE')
    # Selected context is bounded by actual serialized snapshot capacity at
    # admission, not a separate arbitrary count of file paths.
    execution=admission.ex.Profile.restore(spec['execution'])
    steps=spec['repair_steps'];allowed={(n,s) for n,ss in execution.jobs for s in ss}
    j.require(type(steps) is list and steps and all(type(x) is list and len(x)==2 and all(type(y) is str for y in x) and tuple(x) in allowed for x in steps) and len({tuple(x) for x in steps})==len(steps),'PROJECT_REPAIR_STEPS')
    j.require(type(spec['max_rounds']) is int and 1<=spec['max_rounds']<=2,'PROJECT_ROUNDS')
    auth=spec['auth_file'];j.require(type(auth) is str and Path(auth).is_absolute(),'PROJECT_AUTH_PATH')
    auth=registry.safe_path(auth);j.require(auth.is_file(),'PROJECT_AUTH_FILE')
    j.require(len(j.canonical(spec).encode())<180000,'PROJECT_SPEC_SIZE')
    return dict(spec,auth_file=str(auth))


def project_dir(reg,*,create=False):
    reg,_=registry.base(reg);p=reg/'projects-v1'
    if create:p.mkdir(exist_ok=True)
    return registry.safe_path(p)


def read_project(reg,project):
    p=rt.read_json(registry.safe_path(project_dir(reg)/(name(project)+'.json')))
    j.require(type(p) is dict and set(p)=={'schema','spec','repository_id','project_sha256'} and p['schema']==SCHEMA and p['project_sha256']==j.digest({k:v for k,v in p.items() if k!='project_sha256'}),'PROJECT_RECORD_CHANGED')
    j.require(validate_spec(p['spec'])==p['spec'] and p['spec']['project']==project and type(p['repository_id']) is int and p['repository_id']>0,'PROJECT_RECORD_SCOPE')
    return p


def create_project(reg,spec,*,api):
    spec=validate_spec(spec);prefix='repos/'+spec['repository'];row=api('GET',prefix,None)
    j.require(type(row) is dict and row.get('full_name')==spec['repository'] and type(row.get('id')) is int and row['id']>0 and row.get('private') is spec['repository_private'] and row.get('archived') is False and row.get('default_branch')=='main','PROJECT_REPOSITORY_CHANGED')
    body=dict(schema=SCHEMA,spec=spec,repository_id=row['id']);p=dict(body,project_sha256=j.digest(body))
    reg,_=registry.base(reg)
    with rt.owner(reg):
        folder=project_dir(reg,create=True);target=folder/(spec['project']+'.json')
        j.require(not target.exists() and not target.is_symlink(),'PROJECT_ALREADY_EXISTS')
        rt.write_new(target,p)
    return p


def request_for(project,purpose,worker,controller,*,paths=None,edits=None,criteria=None):
    s=project['spec'];paths=s['default_paths'] if paths is None else path_list(paths);edits=s['default_edit_paths'] if edits is None else path_list(edits)
    j.require(set(paths)<=set(s['source_paths']) and set(edits)<=set(s['edit_paths'])&set(paths),'PROJECT_WORK_OUTSIDE_SCOPE')
    execution=dict(s['execution']);execution['criteria']=execution['criteria'] if criteria is None else list(criteria)
    request=dict(schema=admission.PROJECT_REQUEST,pack='adaptive-development',purpose=purpose,repository=s['repository'],repository_id=project['repository_id'],repository_private=s['repository_private'],project_sha256=project['project_sha256'],paths=paths,edit_paths=edits,execution=execution,max_rounds=s['max_rounds'],repair_steps=s['repair_steps'],chats=dict(worker=worker,controller=controller),transport=dict(auth_file=s['auth_file']))
    return admission.normalize(request)


def prepare(reg,project,request,*,api,latest):
    # Reconstruct exact Work request from the immutable local project. No
    # model-provided project policy, arbitrary endpoints or inferred authority.
    p=read_project(reg,project);expected=request_for(p,request['purpose'],request['chats']['worker'],request['chats']['controller'],paths=request['paths'],edits=request['edit_paths'],criteria=request['execution']['criteria'])
    j.require(request==expected,'PROJECT_REQUEST_CHANGED')
    plan=admission.make_plan(reg,expected,api=api,latest=latest)
    folder=project_dir(reg)/'plans';folder.mkdir(exist_ok=True);registry.safe_path(folder)
    path=folder/(plan['plan_id']+'.json');rt.write_new(path,plan)
    # This action explicitly requests creation of an ungranted Work. The only
    # external permission is the later exact START; submit remains GET-only.
    result=admission.submit(reg,plan,plan['plan_sha256'],api=api,latest=latest)
    return dict(result,project=project,project_sha256=p['project_sha256'],plan_path=str(path))


def project_status(reg,project):
    p=read_project(reg,project);s=p['spec'];works=[]
    for wid in registry.ids(reg):
        entry=registry.entry(reg,wid);session,*_=registry.load_session(entry['root'])
        profile=session.get('profile',{}).get('basis',{}).get('profile',{})
        if profile.get('repository')==s['repository'] and profile.get('repository_id')==p['repository_id']:
            view=registry.status(reg,wid);works.append({k:view[k] for k in ('work_id','kind','observed_phase','revision','completion_id','attention_id','publication','ci','revoked')})
    return dict(project=project,repository=s['repository'],repository_private=s['repository_private'],project_sha256=p['project_sha256'],works=works)


def discover(repository,*,run=subprocess.run):
    """Metadata only, no source blobs, no model sends. Uses local gh credentials."""
    prefix='repos/'+repo_name(repository)
    def get(suffix):
        try:r=run(['gh','api',prefix+suffix,'--hostname','github.com','--method','GET'],capture_output=True,encoding='utf-8',timeout=60,check=False)
        except (OSError,UnicodeError,subprocess.TimeoutExpired):raise j.Blocked('PROJECT_DISCOVERY_GET_FAILED') from None
        j.require(r.returncode==0 and len(r.stdout.encode())<=8_000_000,'PROJECT_DISCOVERY_GET_FAILED')
        return json.loads(r.stdout)
    row=get('');j.require(row.get('full_name')==repository and type(row.get('id')) is int and type(row.get('private')) is bool and row.get('archived') is False,'PROJECT_DISCOVERY_REPOSITORY')
    j.require(row.get('default_branch')=='main','PROJECT_DISCOVERY_MAIN_REQUIRED')
    ref=get('/git/ref/heads/main');head=ref['object']['sha'];j.require(ref['ref']=='refs/heads/main' and ref['object']['type']=='commit' and admission.prep.hex40(head),'PROJECT_DISCOVERY_HEAD')
    commit=get('/git/commits/'+head);tree=commit['tree']['sha'];j.require(commit['sha']==head and admission.prep.hex40(tree),'PROJECT_DISCOVERY_COMMIT')
    data=get('/git/trees/'+tree+'?recursive=1');j.require(data['sha']==tree and data['truncated'] is False and type(data['tree']) is list,'PROJECT_DISCOVERY_TREE')
    w=get('/actions/workflows?per_page=100');j.require(w['total_count']==len(w['workflows']),'PROJECT_DISCOVERY_WORKFLOWS_TRUNCATED')
    files=[];leaves=0
    for item in data['tree']:
        if item['type']!='tree':leaves+=1
        if item.get('type')!='blob' or item.get('mode')!='100644':continue
        try:admission.prep.repo.allowed_path(item['path'])
        except (j.Blocked,ValueError):continue
        size=item.get('size');files.append(dict(path=item['path'],size=size,fits_current_single_file=type(size) is int and 0<=size<=admission.prep.MAX_PROJECT_FILE))
    return dict(repository=repository,repository_id=row['id'],repository_private=row['private'],head=head,tree=tree,tree_leaves=leaves,workflows=[{k:x[k] for k in ('id','name','path','state')} for x in w['workflows']],eligible_source_files=sorted(files,key=lambda x:x['path']),model_sends=0,github_writes=0,source_blobs_read=0)


def execute_new(reg,result,*,steps=8):
    """One explicit start for the whole Work; no auto-retry on unknown effects."""
    rec=registry.entry(reg,result['work_id']);session,*_=registry.load_session(rec['root']);digest=result['session_sha256']
    j.require(digest==rec['session_sha256'] and session['scope']['mode']=='cwa-unified-live','PROJECT_START_SCOPE')
    profile=session['profile'];git=profile['basis']['profile']
    print(json.dumps(dict(work_id=result['work_id'],plan_path=result['plan_path'],session_sha256=digest,objective=profile['objective'],repository=git['repository'],repository_id=git['repository_id'],repository_private=git.get('private',False),base=git['commit'],source_paths=[x[0] for x in git['files']],edit_paths=git['edit_paths'],workflow_path=git['workflow_path'],execution=profile['execution'],scope=session['scope'],budget=session['config']['budget']),ensure_ascii=False,indent=2),flush=True)
    print('START authorizes this whole Work: selected source to the configured model, draft branches and candidate CI, no merge. Other triggered CI may execute candidate code. Inspect private source/CI credentials. No replay on unknown effects.',flush=True)
    challenge='START '+digest;j.require(input('Type '+challenge+': ').strip()==challenge,'PROJECT_START_DECLINED')
    reg,_=registry.base(reg);loop=reg/'host-loop-v1';loop.mkdir(exist_ok=True);registry.safe_path(loop)
    with rt.owner(loop):
        print(json.dumps(host.arm(reg,result['work_id'],digest)),flush=True)
        for _ in range(host.MAX_SLICES):
            out=host.tick(reg,result['work_id'],steps=steps);print(json.dumps(out,ensure_ascii=False),flush=True)
            if out['reason']!='bound_exhausted':break
    return registry.status(reg,result['work_id'])


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('discover','create','status','new','launch'));p.add_argument('--registry',type=Path);p.add_argument('--repository');p.add_argument('--spec',type=Path);p.add_argument('--project');p.add_argument('--purpose');p.add_argument('--worker');p.add_argument('--controller');p.add_argument('--read',action='append');p.add_argument('--edit',action='append');p.add_argument('--criterion',action='append');x=p.parse_args(argv)
    if x.action=='discover':out=discover(x.repository)
    else:
        j.require(x.registry is not None,'PROJECT_REGISTRY_REQUIRED')
        if x.action=='create':
            spec=validate_spec(rt.read_json(x.spec));out=create_project(x.registry,spec,api=admission.ex.GhApi(spec['repository']))
        elif x.action=='status':out=project_status(x.registry,x.project)
        else:
            project=read_project(x.registry,x.project);request=request_for(project,x.purpose,x.worker,x.controller,paths=x.read,edits=x.edit,criteria=x.criterion)
            out=prepare(x.registry,x.project,request,**admission.adapters(request))
            print(json.dumps(out,ensure_ascii=False,indent=2),flush=True)
            if x.action=='launch':out=execute_new(x.registry,out)
            else:return
    print(json.dumps(out,ensure_ascii=False,indent=2),flush=True)


if __name__=='__main__':main()

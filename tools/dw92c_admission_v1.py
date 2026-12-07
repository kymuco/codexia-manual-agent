"""Trusted local operator admission for the proven reviewed-draft v1 Pack.
Plan is GET-only; submit creates/registers an ungranted Work. No model sends,
GitHub writes, execution, grant creation or renewal here. Use registry start.
"""
import argparse
import base64
import json
from pathlib import Path
import re
import time
from uuid import uuid4

from tools import dw92c_registry_v1 as reg
from tools import dw92d_adaptive_session_v1 as adaptive, dw92d_research_session_v1 as research
from tools import dw92b_execution_cli_v1 as dev
from tools import dw92b_execution_ports_v1 as ex
from tools import dw92b_preparation_ports_v1 as prep
from tools import dw89_program_v1 as j
from tools import dw85_standalone_driver_v1 as rt
from tools import dw87d_live_smoke_cli_v1 as live

REQUEST='codexia.dw92c.development-request.v1'
PROJECT_REQUEST='codexia.dw92d.project-development-request.v2'
PLAN='codexia.dw92c.admission-plan.v1'
FIELDS={'schema','pack','purpose','repository','paths','edit_paths','execution','max_rounds','chats','transport'}
TTL=1800


def normalize(request):
    if type(request) is dict and request.get('schema')==research.REQUEST:
        j.require(set(request)=={'schema','pack','purpose','predecessor_sha256','max_rounds','chats','transport'} and request['pack']=='reviewed-research','RESEARCH_REQUEST_FIELDS')
        prep.text(request['purpose'],1600);j.require(j.hex64(request['predecessor_sha256']) and type(request['max_rounds']) is int and 1<=request['max_rounds']<=2,'RESEARCH_REQUEST_SCOPE')
        chats=request['chats'];j.require(type(chats) is dict and set(chats)==set(research.MARKERS),'ADMISSION_CHAT_FIELDS')
        chats={k:live.chat_id(v) for k,v in chats.items()};j.require(len(set(chats.values()))==2,'ADMISSION_CHAT_COLLISION')
        t=request['transport'];j.require(type(t) is dict and set(t)=={'auth_file'} and type(t['auth_file']) is str and Path(t['auth_file']).is_absolute(),'RESEARCH_NATIVE_ONLY')
        return dict(request,chats=chats,transport={'auth_file':str(reg.safe_path(t['auth_file']))})
    j.require(type(request) is dict and request.get('schema') in (REQUEST,PROJECT_REQUEST) and request.get('pack') in ('reviewed-draft','adaptive-development'),'ADMISSION_REQUEST_FIELDS')
    is_adaptive=request['pack']=='adaptive-development'
    project=request['schema']==PROJECT_REQUEST
    fields=FIELDS|({'repair_steps'} if is_adaptive else set())|({'repository_id','repository_private','project_sha256'} if project else set())
    j.require(set(request)==fields,'ADMISSION_REQUEST_FIELDS')
    if project:
        j.require(type(request['repository_id']) is int and request['repository_id']>0 and type(request['repository_private']) is bool and j.hex64(request['project_sha256']),'PROJECT_REPOSITORY_POLICY')
    prep.text(request['purpose'],1600)
    name=request['repository'];j.require(type(name) is str and re.fullmatch(r'[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+',name) and '..' not in name,'ADMISSION_REPO')
    paths=request['paths'];edits=request['edit_paths']
    j.require(type(paths) is list and 1<=len(paths) and (project or len(paths)<=12) and all(type(x) is str and prep.repo.allowed_path(x)==x for x in paths) and len({x.casefold() for x in paths})==len(paths),'ADMISSION_PATHS')
    j.require(type(edits) is list and 1<=len(edits) and (project or len(edits)==1) and all(type(x) is str and x in paths for x in edits) and len(set(edits))==len(edits),'ADMISSION_ONE_EDIT_PATH')
    # Keep independently selected tests and workflow outside editable scope.
    if not project:j.require(edits[0].endswith('.py') and not any(x.startswith('.') for x in edits[0].split('/')),'ADMISSION_EDIT_PYTHON_ONLY')
    execution=ex.Profile.restore(request['execution'])
    if is_adaptive:
        steps=request['repair_steps'];allowed={(name,step) for name,items in execution.jobs for step in items}
        j.require(type(steps) is list and 1<=len(steps)<=10 and all(type(x) is list and len(x)==2 and all(type(y) is str for y in x) and tuple(x) in allowed for x in steps) and len({tuple(x) for x in steps})==len(steps),'ADMISSION_REPAIR_STEPS')
    j.require(type(request['max_rounds']) is int and 1<=request['max_rounds']<=2,'ADMISSION_ROUNDS')
    chats=request['chats'];j.require(type(chats) is dict and set(chats)==set(dev.MARKERS),'ADMISSION_CHAT_FIELDS')
    chats={k:live.chat_id(v) for k,v in chats.items()};j.require(len(set(chats.values()))==2,'ADMISSION_CHAT_COLLISION')
    t=request['transport'];j.require(type(t) is dict and set(t) in ({'supervisor_file','auth_file'},{'auth_file'}) and all(type(v) is str and Path(v).is_absolute() for v in t.values()),'ADMISSION_TRANSPORT')
    j.require(not (is_adaptive or project) or set(t)=={'auth_file'},'ADAPTIVE_NATIVE_ONLY')
    return dict(request,chats=chats,transport={k:str(reg.safe_path(v)) for k,v in t.items()})


def catalog():
    return {'admission':[{'pack':'reviewed-draft','version':'1.0.0','mode':'github-live','cognition_modes':['supervisor-live','cwa-unified-live'],'max_publications':1,'max_rounds':2,'editable_files':1,'effects_require_separate_start':True},{'pack':'adaptive-development','version':'2.0.0','mode':'github-live','cognition_modes':['cwa-unified-live'],'max_publications':2,'max_rounds':2,'editable_files':1,'effects_require_separate_start':True,'repair_steps_required':True},{'pack':'reviewed-research','version':'1.0.0','mode':'github-live','cognition_modes':['cwa-unified-live'],'repository':research.pinned.REPO,'max_rounds':2,'max_experiments':2,'max_model_steps':98304,'publication':False,'effects_require_separate_start':True}], 'existing_sessions_only':['native-smoke'], 'not_admitted':[], 'project_admission':{'schema':PROJECT_REQUEST,'private_repositories':'explicit operator authorization','max_replacements_per_proposal':8,'snapshot_bytes':prep.MAX_SNAPSHOT,'cognition_mode':'cwa-unified-live','legacy_requests_unchanged':True}, 'local_project_execution':{'pack':'project-execution','mode':'local-project-live','cli':'tools.dw92d_project_execution_v1','developer_v2':{'cli':'tools.dw92e_developer_v1','operations':['create','replace','delete','rename'],'delivery':'verified local tree','publication':False},'dynamic_source':True,'verification':'pinned local Linux Docker image; operator recipe; no network','publication':False,'effects_require_separate_start':True}}


def pin(request,api):
    """No POST even if the underlying API supports it. All paths are derived from validated data."""
    if request['pack']=='reviewed-research':
        full=research.pinned.verified(api)
        return research.p.Profile.create(request['purpose'],request['predecessor_sha256'],research.ports.deployment_identity(full),request['max_rounds']),full
    prefix='repos/'+request['repository'];execution=ex.Profile.restore(request['execution'])
    def get(suffix):return api('GET',prefix+suffix,None)
    repo=get('');j.require(type(repo) is dict and repo.get('full_name')==request['repository'] and type(repo.get('id')) is int and repo['id']>0 and repo.get('private') is request.get('repository_private',False) and repo.get('archived') is False and repo.get('default_branch')=='main','ADMISSION_PUBLIC_MAIN_REQUIRED')
    if request['schema']==PROJECT_REQUEST:j.require(repo['id']==request['repository_id'],'PROJECT_REPOSITORY_ID_CHANGED')
    w=get('/actions/workflows/'+str(execution.workflow_id));path=w.get('path')
    j.require(w.get('id')==execution.workflow_id and w.get('state')=='active' and type(path) is str and re.fullmatch(r'\.github/workflows/[A-Za-z0-9_-][A-Za-z0-9_.-]*\.ya?ml',path),'ADMISSION_WORKFLOW')
    refs=get('/git/matching-refs/heads/main');j.require(type(refs) is list and len(refs)<=100,'ADMISSION_REFS')
    main=[x for x in refs if x.get('ref')=='refs/heads/main'];j.require(len(main)==1,'ADMISSION_MAIN')
    obj=main[0]['object'];head=obj.get('sha');j.require(obj.get('type')=='commit' and prep.hex40(head),'ADMISSION_HEAD')
    c=get('/git/commits/'+head);tree=c['tree']['sha'];j.require(c.get('sha')==head and prep.hex40(tree),'ADMISSION_COMMIT')
    t=get('/git/trees/'+tree+'?recursive=1');j.require(t.get('sha')==tree and t.get('truncated') is False and type(t.get('tree')) is list and len(t['tree'])<=10000,'ADMISSION_TREE')
    rows={}
    for x in t['tree']:
        k=x.get('path');j.require(type(k) is str and k not in rows and prep.hex40(x.get('sha')),'ADMISSION_TREE_ROW');rows[k]=x
    def blob(k):
        x=rows.get(k,{});j.require(x.get('mode')=='100644' and x.get('type')=='blob' and prep.hex40(x.get('sha')),'ADMISSION_FILE_MISSING_OR_UNSAFE:'+k);return x['sha']
    git=prep.GitProfile(request['repository'],repo['id'],head,tree,tuple((k,blob(k)) for k in request['paths']),tuple(request['edit_paths']),path,blob(path),private=request.get('repository_private',False),project_sha256=request.get('project_sha256'))
    # Same profile and verification used by the accepted live development CLI.
    profile=dev.read_profile(dict(purpose=request['purpose'],git=git.manifest,execution=execution.manifest,max_rounds=request['max_rounds']),lambda method,endpoint,body: get(endpoint[len(prefix):]) if method=='GET' and body is None and endpoint.startswith(prefix) else j.require(False,'ADMISSION_GET_ONLY'))
    b=get('/git/blobs/'+git.workflow_blob)
    j.require(b.get('sha')==git.workflow_blob and b.get('encoding')=='base64' and type(b.get('size')) is int and 0<b['size']<=prep.MAX_FILE and type(b.get('content')) is str and len(b['content'])<=prep.MAX_FILE*2,'ADMISSION_WORKFLOW_BLOB')
    try:raw=base64.b64decode(''.join(b['content'].split()),validate=True)
    except (ValueError,TypeError):raise j.Blocked('ADMISSION_WORKFLOW_ENCODING') from None
    j.require(len(raw)==b['size'],'ADMISSION_WORKFLOW_SIZE')
    workflow=prep.file_record(path,raw,git.workflow_blob)
    # Check again after reading the exact snapshot and workflow bytes.
    ex.Port(git,execution,lambda method,endpoint,body:get(endpoint[len(prefix):]) if method=='GET' and body is None and endpoint.startswith(prefix) else j.require(False,'ADMISSION_GET_ONLY')).check_base(lambda:None)
    if request['pack']=='adaptive-development':
        profile=adaptive.p.Profile.create(request['purpose'],profile.basis,execution,repair_steps=tuple(tuple(x) for x in request['repair_steps']),max_rounds=request['max_rounds'])
    return profile,workflow


def scope_for(request,latest):
    if 'supervisor_file' in request['transport']:
        settings=dict(request['transport'],supervisor_sha256=live.SUP);rt.check_live_settings(settings);mode='supervisor-live'
    else:
        from tools import dw92d_native_transport_v1 as unified
        settings=unified.settings(request['transport']['auth_file']);unified.check_settings(settings);mode=unified.MODE
    anchors={}
    for lane,cid in request['chats'].items():
        a,text=latest(cid);j.require(type(text) is str and text.strip()==(research.MARKERS if request['pack']=='reviewed-research' else dev.MARKERS)[lane] and a.get('conversation_id')==cid and live.chat_id(a['parent_message_id'])==a['parent_message_id'] and a.get('response_sha256')==dev.old.sha(text),'ADMISSION_READY_ANCHOR:'+lane);anchors[lane]=dict(a)
    scope=dict(mode=mode,anchors=anchors,transport=settings,reasoning_effort='high');dev.host.native.validate_scope(scope);return scope


def free_chats(registry,request):
    for wid in reg.ids(registry):
        record=reg.entry(registry,wid);s,*_=reg.load_session(record['root'])
        j.require(not set(request['chats'].values()).intersection(a['conversation_id'] for a in s['scope']['anchors'].values()),'ADMISSION_CHAT_IN_USE')


def make_plan(registry,request,*,api,latest,now=None):
    registry,pilots=reg.base(registry);request=normalize(request)
    free_chats(registry,request)
    profile,workflow=pin(request,api);scope=scope_for(request,latest)
    now=int(time.time()) if now is None else now
    body=dict(schema=PLAN,plan_id=str(uuid4()),registry=str(registry),pilots=str(pilots),created=now,expires=now+TTL,request=request,profile=profile.manifest,workflow=workflow,scope=scope,authority='none; local admission only; separate START required')
    plan=dict(body,plan_sha256=j.digest(body));j.require(len(j.canonical(plan).encode())<262144,'ADMISSION_PLAN_SIZE');return plan


def submit(registry,plan,approval,*,api,latest,now=None):
    registry,pilots=reg.base(registry);clock=time.time if now is None else lambda:now;now=int(clock())
    j.require(type(plan) is dict and set(plan)=={'schema','plan_id','registry','pilots','created','expires','request','profile','workflow','scope','authority','plan_sha256'} and plan['schema']==PLAN and plan['authority']=='none; local admission only; separate START required','ADMISSION_PLAN_FIELDS')
    j.require(approval==plan['plan_sha256']==j.digest({k:v for k,v in plan.items() if k!='plan_sha256'}),'ADMISSION_EXACT_PLAN_REQUIRED')
    j.require(plan['registry']==str(registry) and plan['pilots']==str(pilots),'ADMISSION_REGISTRY_CHANGED')
    j.require(type(plan['created']) is int and type(plan['expires']) is int and plan['expires']==plan['created']+TTL and plan['created']<=now<plan['expires'],'ADMISSION_PLAN_EXPIRED')
    pid=reg.identity(plan['plan_id']);request=normalize(plan['request']);j.require(request==plan['request'],'ADMISSION_REQUEST_CHANGED')
    root=pilots/('dw92c-admission-'+pid)
    with rt.owner(registry):
        j.require(not root.exists() and not root.is_symlink(),'ADMISSION_ROOT_EXISTS_DO_NOT_RECREATE')
        free_chats(registry,request)
        profile,workflow=pin(request,api);scope=scope_for(request,latest)
        j.require(profile.manifest==plan['profile'] and workflow==plan['workflow'] and scope==plan['scope'],'ADMISSION_BASIS_CHANGED')
        admission_time=int(clock());j.require(plan['created']<=admission_time<plan['expires'],'ADMISSION_PLAN_EXPIRED')
        if request['pack']=='reviewed-research':session=research.create(root,profile,scope,workflow,now=admission_time)
        else:session=(adaptive.create if request['pack']=='adaptive-development' else dev.create)(root,profile,scope,now=admission_time)
    # Existing registry registration obtains its own owner lock. If interrupted,
    # the ungranted root remains; operator may register that exact session once.
    record=reg.register(registry,root,session['session_sha256'])
    view=reg.status(registry,session['work_id'])
    j.require(view['observed_phase']=='approval_required' and view['grant_admitted'] is False,'ADMISSION_UNEXPECTED_GRANT')
    return dict(work_id=record['work_id'],root=str(root),session_sha256=record['session_sha256'],plan_sha256=approval,observed_phase=view['observed_phase'],execution_authorized=False,model_sends=0,github_writes=0)


def adapters(request):
    # Validate before initializing either external read adapter. No auth contents returned.
    request=normalize(request);api=research.pinned.api_for() if request['pack']=='reviewed-research' else ex.GhApi(request['repository'])
    if 'supervisor_file' not in request['transport']:
        from tools import dw92d_native_transport_v1 as unified
        settings=unified.settings(request['transport']['auth_file']);unified.check_settings(settings)
        return dict(api=api,latest=lambda cid:unified.latest(settings,cid))
    history=rt.LazyHistory(request['transport']['auth_file'])
    return dict(api=api,latest=lambda cid:live.latest(history.get(),cid))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('catalog','plan','submit'));p.add_argument('--registry',type=Path);p.add_argument('--request',type=Path);p.add_argument('--plan',type=Path);p.add_argument('--plan-sha256');x=p.parse_args(argv)
    if x.action=='catalog':out=catalog()
    elif x.action=='plan':
        j.require(x.registry and x.request and x.plan and not x.plan.exists() and not x.plan.is_symlink() and x.plan_sha256 is None,'ADMISSION_PLAN_OPTIONS')
        request=rt.read_json(x.request);plan=make_plan(x.registry,request,**adapters(request));rt.write_new(x.plan,plan)
        out=dict(plan=str(x.plan.absolute()),plan_sha256=plan['plan_sha256'],repository=research.pinned.REPO if plan['request']['pack']=='reviewed-research' else plan['request']['repository'],head=plan['workflow']['head'] if plan['request']['pack']=='reviewed-research' else plan['profile']['basis']['profile']['commit'],expires=plan['expires'],execution_authorized=False,model_sends=0,github_writes=0)
    else:
        j.require(x.registry and x.plan and x.plan_sha256 and x.request is None,'ADMISSION_SUBMIT_OPTIONS');plan=rt.read_json(x.plan)
        j.require(x.plan_sha256==plan.get('plan_sha256')==j.digest({k:v for k,v in plan.items() if k!='plan_sha256'}),'ADMISSION_EXACT_PLAN_REQUIRED')
        out=submit(x.registry,plan,x.plan_sha256,**adapters(plan['request']))
    print(json.dumps(out,indent=2,ensure_ascii=False),flush=True)

if __name__=='__main__':main()

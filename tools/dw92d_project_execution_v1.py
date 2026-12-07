"""Persistent local project profile and one-START admission for dynamic Work.
No model calls or candidate execution until common Host admission.
"""
import argparse
import json
from pathlib import Path
import time
from uuid import uuid4
from codexia_manual_agent.work_core import SqliteWorkStore
from tools import dw92d_project_execution_pack_v1 as p,dw92d_project_execution_host_v1 as host,dw92d_project_execution_ports_v1 as ports
from tools import dw89_program_v1 as j,dw85_standalone_driver_v1 as rt,dw84_host_composition_v1 as h

SCHEMA='codexia.dw92d.project-execution-session.v1'
SPEC='codexia.dw92d.local-project-spec.v1'
RECORD='codexia.dw92d.local-project.v1'
FIELDS={'schema','project','repository_path','source_patterns','edit_patterns','allow_model_source','allow_candidate_execution','recipe','auth_file','budget','lifetime_seconds'}


def validate_spec(v):
    from tools import dw92c_registry_v1 as registry,dw92d_project_v1 as project
    j.require(type(v) is dict and set(v)==FIELDS and v['schema']==SPEC and v['allow_model_source'] is True and v['allow_candidate_execution'] is True,'LOCAL_PROJECT_EXPLICIT_APPROVAL')
    project.name(v['project']);ports.patterns(v['source_patterns']);ports.patterns(v['edit_patterns']);ports.validate_recipe(v['recipe'])
    b=j.Budget(**v['budget']);j.require(b.steps==b.dispatches and b.sends>=4 and b.dispatches>=2 and type(v['lifetime_seconds']) is int and v['recipe']['timeout_seconds']+30<v['lifetime_seconds']<=86400,'LOCAL_PROJECT_BUDGET')
    j.require(all(type(v[k]) is str and Path(v[k]).is_absolute() for k in ('repository_path','auth_file')),'LOCAL_PROJECT_ABSOLUTE_PATH')
    repo=registry.safe_path(v['repository_path']);auth=registry.safe_path(v['auth_file']);j.require(repo.is_dir() and auth.is_file() and not auth.is_relative_to(repo),'LOCAL_PROJECT_AUTH_SCOPE')
    return dict(v,repository_path=str(repo),auth_file=str(auth))


def folder(registry,*,create=False):
    from tools import dw92c_registry_v1 as r
    reg,_=r.base(registry);path=reg/'local-projects-v1'
    if create:path.mkdir(exist_ok=True)
    return r.safe_path(path)


def register(registry,spec):
    from tools import dw92c_registry_v1 as r
    spec=validate_spec(spec);pin=ports.pin(spec['repository_path']);j.require(pin['total_bytes']<=spec['recipe']['max_tree_bytes'],'LOCAL_PROJECT_TREE_BUDGET')
    body=dict(schema=RECORD,spec=spec);record=dict(body,project_sha256=j.digest(body));reg,_=r.base(registry)
    with rt.owner(reg):rt.write_new(folder(reg,create=True)/(spec['project']+'.json'),record)
    return dict(project=spec['project'],project_sha256=record['project_sha256'],pin=pin,model_sends=0,github_writes=0,containers_started=0)


def load_project(registry,name):
    from tools import dw92c_registry_v1 as r,dw92d_project_v1 as project
    rec=rt.read_json(r.safe_path(folder(registry)/(project.name(name)+'.json')));j.require(set(rec)=={'schema','spec','project_sha256'} and rec['schema']==RECORD and rec['project_sha256']==j.digest({k:v for k,v in rec.items() if k!='project_sha256'}) and rec['spec']['project']==name and rec['spec']==validate_spec(rec['spec']),'LOCAL_PROJECT_CHANGED');return rec


def profile_for(record,purpose,commit=None):
    spec=record['spec'];pin=ports.pin(spec['repository_path'],commit)
    body={k:spec[k] for k in ('project','repository_path','source_patterns','edit_patterns','recipe','budget','lifetime_seconds')}
    return p.Profile.restore(dict(body,project_sha256=record['project_sha256'],purpose=purpose,pin=pin,max_cycles=spec['budget']['cycles']))


def create(root,profile,scope,*,now=None,effect_mode=host.MODE):
    root=Path(root).absolute();j.require(not root.exists() and not root.is_symlink(),'PROJECT_NEW_ROOT');root.mkdir(exist_ok=False)
    store=SqliteWorkStore(root/'work.sqlite3');v=p.Provider(profile);wid=h.ComposedWorkHost(store=store,selector=v.selector,plugin_service=v).start(objective=profile.objective,source_id='dw92d-project:'+root.name)['work']['work_id']
    now=int(time.time()) if now is None else now;cfg=host.config_for(store,v,wid,scope,effect_mode,budget=j.Budget(**profile.manifest['budget']),created=now,expires=now+profile.manifest['lifetime_seconds'])
    body=dict(schema=SCHEMA,profile=profile.manifest,work_id=wid,scope=scope,effect_mode=effect_mode,config=cfg);s=dict(body,session_sha256=j.digest(body));j.require(len(j.canonical(s).encode())<262144,'PROJECT_SESSION_SIZE');rt.write_new(root/'session.json',s);return s


def validate(s,store):
    j.require(type(s) is dict and set(s)=={'schema','profile','work_id','scope','effect_mode','config','session_sha256'} and s['schema']==SCHEMA and s['session_sha256']==j.digest({k:v for k,v in s.items() if k!='session_sha256'}),'PROJECT_SESSION_CHANGED')
    j.require(s['effect_mode']==host.MODE and s['scope']['mode']=='cwa-unified-live','PROJECT_SESSION_LIVE_ONLY');v=p.Provider(p.Profile.restore(s['profile']));cfg=s['config']
    j.require(cfg==host.config_for(store,v,s['work_id'],s['scope'],s['effect_mode'],budget=j.Budget(**cfg['budget']),created=cfg['created'],expires=cfg['expires']),'PROJECT_SESSION_CONFIG');return v


def load(root):
    from tools import dw92c_registry_v1 as r
    root=r.safe_path(root);s=rt.read_json(r.safe_path(root/'session.json'));store=SqliteWorkStore(r.safe_path(root/'work.sqlite3'));return s,store,validate(s,store)


def runtime(root,*,admit=False,approved=None,recovery_only=False):
    from tools import dw92a_native_smoke_cli_v1 as native
    s,store,v=load(root);scope=s['scope'];wid=s['work_id'];cfg=s['config'];path=host.Host.ledger_path(store,wid)
    if recovery_only:
        j.require(not admit,'PROJECT_RECOVERY_NO_ADMIT')
        def denied(*a,**kw):raise j.Blocked('PROJECT_RECOVERY_EFFECT_DENIED')
        class Offline:send_once=staticmethod(denied)
        transport,latest=Offline(),denied
    else:transport,latest=native.transport_for(store,scope)
    kw=dict(scope=scope,effect_mode=s['effect_mode'],transport=transport,latest=latest,recovery_only=recovery_only)
    if admit:
        j.require(approved==s['session_sha256'] and not path.exists() and cfg['created']<=time.time()<cfg['expires'],'PROJECT_EXACT_START');ports.check_pin(v.profile.manifest);ports.preflight(v.profile.manifest['recipe']);j.require(all(latest(a['conversation_id'])==a for a in scope['anchors'].values()),'PROJECT_INITIAL_ANCHOR_CHANGED')
        return host.Host.admit_native(store,v,wid,cfg,approved_digest=j.digest(cfg),**kw)
    j.require(path.is_file(),'PROJECT_GRANT_REQUIRED');return host.Host(store,v,wid,j.Journal(path,cfg),**kw)


def prepare(registry,name,purpose,worker,controller,*,commit=None,latest=None):
    from tools import dw92c_registry_v1 as r,dw92c_admission_v1 as admission,dw92d_native_transport_v1 as u
    reg,pilots=r.base(registry);record=load_project(reg,name);profile=profile_for(record,purpose,commit);spec=record['spec']
    ports.preflight(spec['recipe']);settings=u.settings(spec['auth_file']);u.check_settings(settings);latest=latest or (lambda cid:u.latest(settings,cid))
    chats={k:admission.live.chat_id(cid) for k,cid in dict(worker=worker,controller=controller).items()};j.require(len(set(chats.values()))==2,'PROJECT_CHAT_COLLISION')
    with rt.owner(reg):
        admission.free_chats(reg,dict(chats=chats));scope=admission.scope_for(dict(pack='adaptive-development',chats=chats,transport=dict(auth_file=spec['auth_file'])),latest)
        root=pilots/('dw92d-project-'+str(uuid4()));s=create(root,profile,scope)
    entry=r.register(reg,root,s['session_sha256']);return dict(work_id=entry['work_id'],root=str(root),session_sha256=entry['session_sha256'],project=name,observed_phase='approval_required',model_sends=0,github_writes=0,containers_started=0)


def launch(registry,result):
    from tools import dw92c_registry_v1 as r,dw92c_host_v1 as common
    s,*_=r.load_session(result['root']);j.require(s['session_sha256']==result['session_sha256'],'PROJECT_EXACT_START')
    print(json.dumps(dict(work_id=s['work_id'],session_sha256=s['session_sha256'],profile=s['profile'],scope=s['scope'],effect_mode=s['effect_mode']),ensure_ascii=False,indent=2),flush=True)
    print('START authorizes selected tracked source and recipe output to the configured model, and candidate execution in the pinned local Linux container. The whole tracked snapshot is available inside the container and recipe output may disclose any committed content to the model. Inspect for committed secrets and approve the full tracked snapshot for execution and its output for model use. No publication or original repository mutation. Docker is not a security proof.',flush=True)
    challenge='START '+s['session_sha256'];j.require(input('Type '+challenge+': ').strip()==challenge,'PROJECT_START_DECLINED')
    reg,_=r.base(registry);loop=reg/'host-loop-v1';loop.mkdir(exist_ok=True);r.safe_path(loop)
    with rt.owner(loop):
        print(json.dumps(common.arm(reg,s['work_id'],s['session_sha256'])),flush=True)
        for _ in range(common.MAX_SLICES):
            out=common.tick(reg,s['work_id'],steps=8);print(json.dumps(out,ensure_ascii=False),flush=True)
            if out['reason']!='bound_exhausted':break
    return r.status(reg,s['work_id'])


def status(registry,name):
    from tools import dw92c_registry_v1 as r
    record=load_project(registry,name);works=[]
    for wid in r.ids(registry):
        entry=r.entry(registry,wid);s,*_=r.load_session(entry['root'])
        if s['schema']==SCHEMA and s['profile']['project_sha256']==record['project_sha256']:works.append(r.status(registry,wid))
    return dict(project=name,project_sha256=record['project_sha256'],works=works)


def main(argv=None):
    from tools import dw92c_registry_v1 as r
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('action',choices=('discover','register','preflight','status','new','launch'));a.add_argument('--registry',type=Path);a.add_argument('--spec',type=Path);a.add_argument('--repository-path',type=Path);a.add_argument('--project');a.add_argument('--purpose');a.add_argument('--worker');a.add_argument('--controller');a.add_argument('--commit');x=a.parse_args(argv)
    if x.action=='discover':
        inv=ports.inventory(x.repository_path,x.commit);out=dict(pin=ports.pin(x.repository_path,inv['commit']),eligible_files=sum(ports.allowed(path,['*']) for path in inv['files']),model_sends=0,github_writes=0,containers_started=0)
    else:
        j.require(x.registry is not None,'PROJECT_REGISTRY_REQUIRED')
        if x.action=='register':out=register(x.registry,rt.read_json(x.spec))
        elif x.action=='status':out=status(x.registry,x.project)
        elif x.action=='preflight':
            rec=load_project(x.registry,x.project);out=dict(pin=ports.pin(rec['spec']['repository_path'],x.commit),docker=ports.preflight(rec['spec']['recipe']),model_sends=0,containers_started=0,github_writes=0)
        else:
            result=prepare(x.registry,x.project,x.purpose,x.worker,x.controller,commit=x.commit);print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
            if x.action=='new':return
            out=launch(x.registry,result)
    print(json.dumps(out,ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__':main()

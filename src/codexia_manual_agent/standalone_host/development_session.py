"""Create and reconstruct reviewed draft sessions without admitting effects."""
from pathlib import Path
import time
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.standalone_host import program_authority as j, local_storage as rt, composition as h
from codexia_manual_agent.standalone_host import development_pack as p, development_ports as e, development_host as host, git_preparation as a

SCHEMA='codexia.dw92b.reviewed-draft-session.v1'
MARKERS={'worker':'CODEXIA_DW92B_DEVELOPMENT_WORKER_READY','controller':'CODEXIA_DW92B_DEVELOPMENT_CONTROLLER_READY'}


def read_profile(spec,api):
    j.require(type(spec) is dict and set(spec)=={'purpose','git','execution','max_rounds'},'EXEC_INPUT_FIELDS')
    git=a.GitProfile.restore(spec['git']);ex=e.Profile.restore(spec['execution']);port=e.Port(git,ex,api)
    port.check_base(lambda:None);basis=a.snapshot(git,lambda endpoint:api('GET',endpoint,None))
    return p.Profile.create(spec['purpose'],basis,ex,spec['max_rounds'])


def create(root,profile,scope,*,effect_mode='github-live',now=None):
    root=Path(root).resolve();j.require(not root.exists(),'EXEC_SESSION_EXISTS');j.require(type(profile) is p.Profile,'EXEC_PROFILE_REQUIRED')
    host.native.validate_scope(scope);j.require(effect_mode in ('github-live','fixture-api') and (effect_mode!='github-live' or scope['mode'] in ('supervisor-live','cwa-unified-live')),'EXEC_MODE')
    now=int(time.time()) if now is None else now;root.mkdir(parents=True,exist_ok=False)
    store=SqliteWorkStore(root/'work.sqlite3');v=p.Provider(profile)
    wid=h.ComposedWorkHost(store=store,selector=v.selector,plugin_service=v).start(objective=profile.objective,source_id='dw92b-exec:'+root.name)['work']['work_id']
    cfg=host.config_for(store,v,wid,scope,effect_mode,budget=j.Budget(12,4,4,profile.max_rounds,4),created=now,expires=now+7200)
    body=dict(schema=SCHEMA,profile=profile.manifest,work_id=wid,scope=scope,effect_mode=effect_mode,config=cfg)
    session=dict(body,session_sha256=j.digest(body));j.require(len(j.canonical(session).encode())<262144,'EXEC_SESSION_SIZE');rt.write_new(root/'session.json',session);return session


def _validate_record(s):
    j.require(type(s) is dict and set(s)=={'schema','profile','work_id','scope','effect_mode','config','session_sha256'} and s['schema']==SCHEMA and s['session_sha256']==j.digest({k:v for k,v in s.items() if k!='session_sha256'}),'EXEC_SESSION_CHANGED')


def validate(s,store):
    _validate_record(s)
    v=p.Provider(p.Profile.restore(s['profile']));cfg=s['config']
    j.require(cfg==host.config_for(store,v,s['work_id'],s['scope'],s['effect_mode'],budget=j.Budget(**cfg['budget']),created=cfg['created'],expires=cfg['expires']),'EXEC_SESSION_SCOPE_CHANGED')
    return v


def load(root):
    root=Path(root).resolve();s=rt.read_json(root/'session.json');_validate_record(s)
    path=root/'work.sqlite3';j.require(path.is_file() and not path.is_symlink(),'EXEC_STORE_MISSING');store=SqliteWorkStore(path)
    return s,store,validate(s,store)

"""Create and reconstruct pinned research sessions without admitting effects."""
from pathlib import Path
import time
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.standalone_host import program_authority as j, local_storage as rt, composition as h
from codexia_manual_agent.standalone_host import research_pack as p, research_host as host, research_ports as ports, research_deployment as pinned

SCHEMA='codexia.dw92d.reviewed-research-session.v1'
REQUEST='codexia.dw92d.research-request.v1'
MARKERS={'worker':'CODEXIA_DW92D_RESEARCH_WORKER_READY','controller':'CODEXIA_DW92D_RESEARCH_CONTROLLER_READY'}
FIELDS={'schema','profile','work_id','scope','effect_mode','config','session_sha256','deployment'}


def validate(s,store):
    j.require(type(s) is dict and set(s)==FIELDS and s['schema']==SCHEMA and s['session_sha256']==j.digest({k:v for k,v in s.items() if k!='session_sha256'}),'RESEARCH_SESSION_CHANGED')
    j.require(s['effect_mode']=='github-live' and s['scope']['mode']=='cwa-unified-live','RESEARCH_LIVE_ONLY')
    full=pinned.validate(s['deployment']);v=p.Provider(p.Profile.restore(s['profile']));cfg=s['config']
    j.require(cfg==host.config_for(store,v,s['work_id'],s['scope'],store.path.parent,budget=j.Budget(**cfg['budget']),created=cfg['created'],expires=cfg['expires'],live_deployment=full),'RESEARCH_SESSION_CONFIG_CHANGED')
    return v


def create(root,profile,scope,deployment,*,now=None):
    root=Path(root).resolve();j.require(not root.exists() and type(profile) is p.Profile,'RESEARCH_CREATE_SCOPE');pinned.validate(deployment)
    host.native.validate_scope(scope);j.require(scope['mode']=='cwa-unified-live' and ports.deployment_identity(deployment)==profile.deployment,'RESEARCH_NATIVE_ONLY')
    now=int(time.time()) if now is None else now;root.mkdir(parents=True,exist_ok=False);store=SqliteWorkStore(root/'work.sqlite3');v=p.Provider(profile)
    wid=h.ComposedWorkHost(store=store,selector=v.selector,plugin_service=v).start(objective=profile.objective,source_id='dw92d-research:'+root.name)['work']['work_id']
    rounds=profile.max_rounds;cfg=host.config_for(store,v,wid,scope,root,budget=j.Budget(16,2*rounds+1,(ports.MODEL_STEPS+1)*rounds+1,rounds,8),created=now,expires=now+7200,live_deployment=deployment)
    body=dict(schema=SCHEMA,profile=profile.manifest,work_id=wid,scope=scope,effect_mode='github-live',config=cfg,deployment=deployment)
    s=dict(body,session_sha256=j.digest(body));j.require(len(j.canonical(s).encode())<262144,'RESEARCH_SESSION_SIZE');rt.write_new(root/'session.json',s);return s


def load(root):
    root=Path(root).resolve();s=rt.read_json(root/'session.json');path=root/'work.sqlite3';j.require(path.is_file() and not path.is_symlink(),'RESEARCH_STORE_MISSING');store=SqliteWorkStore(path)
    return s,store,validate(s,store)

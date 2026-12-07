"""Adaptive Development v2 session binding. Only the accepted CWA native mode.
The existing Work, budget, native ledger and common Persistent Host own progress.
No direct CLI to bypass the common Host arm/slice protocol.
"""
from pathlib import Path
import time
from codexia_manual_agent.work_core import SqliteWorkStore
from tools import dw92b_adaptive_pack_v1 as p, dw92b_adaptive_host_v1 as host
from tools import dw92b_adaptive_ports_v1 as e, dw84_host_composition_v1 as h
from tools import dw89_program_v1 as j, dw85_standalone_driver_v1 as rt

SCHEMA='codexia.dw92d.adaptive-development-session.v1'
FIELDS={'schema','profile','work_id','scope','effect_mode','config','session_sha256'}


def validate(s,store):
    j.require(type(s) is dict and set(s)==FIELDS and s['schema']==SCHEMA and s['session_sha256']==j.digest({k:v for k,v in s.items() if k!='session_sha256'}),'ADAPTIVE_SESSION_CHANGED')
    j.require(s['effect_mode']=='github-live' and s['scope']['mode']=='cwa-unified-live','ADAPTIVE_LIVE_ONLY')
    profile=p.Profile.restore(s['profile']);v=p.Provider(profile);cfg=s['config']
    j.require(bool(profile.git.edit_paths) and (profile.git.project_sha256 is not None or len(profile.git.edit_paths)<=8) and profile.repair_steps,'ADAPTIVE_SESSION_SCOPE')
    j.require(cfg==host.config_for(store,v,s['work_id'],s['scope'],s['effect_mode'],budget=j.Budget(**cfg['budget']),created=cfg['created'],expires=cfg['expires']),'ADAPTIVE_SESSION_CONFIG_CHANGED')
    return v


def create(root,profile,scope,*,now=None):
    root=Path(root).resolve();j.require(not root.exists() and type(profile) is p.Profile and bool(profile.git.edit_paths) and (profile.git.project_sha256 is not None or len(profile.git.edit_paths)<=8) and profile.repair_steps,'ADAPTIVE_CREATE_SCOPE')
    host.native.validate_scope(scope);j.require(scope['mode']=='cwa-unified-live','ADAPTIVE_NATIVE_ONLY')
    now=int(time.time()) if now is None else now;root.mkdir(parents=True,exist_ok=False)
    store=SqliteWorkStore(root/'work.sqlite3');v=p.Provider(profile)
    wid=h.ComposedWorkHost(store=store,selector=v.selector,plugin_service=v).start(objective=profile.objective,source_id='dw92d-adaptive:'+root.name)['work']['work_id']
    cfg=host.config_for(store,v,wid,scope,'github-live',budget=j.Budget(16,7,7,profile.max_rounds,8),created=now,expires=now+7200)
    body=dict(schema=SCHEMA,profile=profile.manifest,work_id=wid,scope=scope,effect_mode='github-live',config=cfg)
    s=dict(body,session_sha256=j.digest(body));j.require(len(j.canonical(s).encode())<262144,'ADAPTIVE_SESSION_SIZE');rt.write_new(root/'session.json',s);return s


def load(root):
    root=Path(root).resolve();s=rt.read_json(root/'session.json');path=root/'work.sqlite3'
    j.require(path.is_file() and not path.is_symlink(),'ADAPTIVE_STORE_MISSING');store=SqliteWorkStore(path)
    return s,store,validate(s,store)

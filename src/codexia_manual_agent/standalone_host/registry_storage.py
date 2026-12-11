"""Durable local Work registry records, without session-specific execution.

The trusted session loader validates Pack-specific scope and returns the
historical session tuple. Registration itself never grants execution authority.
"""
from contextlib import closing
from pathlib import Path
import sqlite3
import stat
from uuid import UUID

from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.standalone_host import program_authority as j
from codexia_manual_agent.standalone_host.local_storage import read_json, write_new, owner


SCHEMA='codexia.dw92c.registry-entry.v1'
REGISTRY='codexia.dw92c.registry.v1'


def safe_path(path):
    p=Path(path).absolute()
    j.require(p==p.resolve(strict=True),'REGISTRY_REDIRECTED_PATH')
    for part in (p,*p.parents):
        s=part.lstat()
        j.require(not stat.S_ISLNK(s.st_mode) and not (getattr(s,'st_file_attributes',0)&0x400),'REGISTRY_REPARSE_PATH')
    return p


class Closing(sqlite3.Connection):
    def __exit__(self,*args):
        try:return super().__exit__(*args)
        finally:self.close()


class ReadStore(SqliteWorkStore):
    def __init__(self,path):
        self.path=safe_path(path)
        j.require(self.path.is_file(),'REGISTRY_STORE_MISSING')
    def _connect(self):
        db=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=5,factory=Closing)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        return db


class ReadJournal(j.Journal):
    def tx(self):
        raise j.Blocked('REGISTRY_READ_ONLY')
    def __init__(self,path,config):
        self.path=safe_path(path);self.config=config;self.id=j.digest(config);self.budget=j.Budget(**config['budget'])
    def events(self):
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN');return self._read(db)


def identity(wid):
    j.require(type(wid) is str and str(UUID(wid))==wid,'REGISTRY_WORK_ID');return wid


def init(registry,pilots):
    pilots=safe_path(pilots);j.require(pilots.is_dir(),'REGISTRY_PILOTS_REQUIRED');registry=Path(registry).absolute()
    j.require(not registry.exists() and not registry.is_symlink() and safe_path(registry.parent)==registry.parent and not registry.is_relative_to(pilots),'REGISTRY_NEW_ROOT_REQUIRED')
    registry.mkdir();write_new(registry/'registry.json',dict(schema=REGISTRY,pilots=str(pilots)));return registry


def base(registry):
    registry=safe_path(registry);m=read_json(safe_path(registry/'registry.json'));j.require(set(m)=={'schema','pilots'} and m['schema']==REGISTRY,'REGISTRY_METADATA');return registry,safe_path(m['pilots'])


def entry(registry,wid,*,load_session):
    registry,pilots=base(registry);wid=identity(wid);r=read_json(safe_path(registry/(wid+'.json')))
    j.require(set(r)=={'schema','work_id','root','session_sha256','kind','entry_sha256'} and r['schema']==SCHEMA and r['work_id']==wid and r['entry_sha256']==j.digest({k:v for k,v in r.items() if k!='entry_sha256'}),'REGISTRY_ENTRY_CHANGED')
    root=safe_path(r['root']);j.require(root.is_relative_to(pilots) and root!=pilots,'REGISTRY_ROOT_SCOPE')
    s,_,_,kind,_=load_session(root);j.require(s['work_id']==wid and s['session_sha256']==r['session_sha256'] and kind==r['kind'],'REGISTRY_BINDING_CHANGED');return r


def ids(registry):
    registry,_=base(registry);return sorted(identity(p.stem) for p in registry.glob('*.json') if p.name!='registry.json')


def register(registry,root,approval,*,load_session):
    registry,pilots=base(registry);root=safe_path(root);j.require(root.is_relative_to(pilots) and root!=pilots,'REGISTRY_ROOT_SCOPE')
    with owner(registry):
        s,_,_,kind,_=load_session(root);wid=s['work_id'];j.require(approval==s['session_sha256'],'REGISTRY_EXACT_SESSION_REQUIRED')
        body=dict(schema=SCHEMA,work_id=wid,root=str(root),session_sha256=approval,kind=kind);record=dict(body,entry_sha256=j.digest(body));path=registry/(wid+'.json')
        if path.exists() or path.is_symlink():j.require(entry(registry,wid,load_session=load_session)==record,'REGISTRY_ID_CONFLICT');return record
        # Permanent distinct chat lanes among enrolled sessions, even terminal ones.
        chats={a['conversation_id'] for a in s['scope']['anchors'].values()}
        for other in ids(registry):
            prior=entry(registry,other,load_session=load_session);old,*_=load_session(prior['root']);j.require(not chats.intersection(a['conversation_id'] for a in old['scope']['anchors'].values()),'REGISTRY_CHAT_COLLISION')
        write_new(path,record);return record


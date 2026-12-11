"""Local durable host storage and advisory ownership locks.

Preserve the historical JSON bytes, exclusive writes and error identities.
An OS lock does not prove an external process has stopped.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3

from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.standalone_host.program_authority import canonical


class DriverStop(RuntimeError): pass

def require(ok,reason):
    if not ok: raise DriverStop(reason)

def read_json(path):
    require(path.is_file() and not path.is_symlink(),'MISSING_OR_REDIRECTED_JSON')
    with path.open('rb') as f: raw=f.read(262145)
    require(len(raw)<=262144,'JSON_TOO_LARGE')
    def pairs(items):
        out={}
        for k,v in items:
            require(k not in out,'DUPLICATE_JSON_KEY'); out[k]=v
        return out
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: (_ for _ in ()).throw(DriverStop('NONFINITE_JSON')))

def write_new(path,value):
    raw=(canonical(value)+'\n').encode('utf-8')
    with path.open('xb') as f: f.write(raw); f.flush(); os.fsync(f.fileno())
    require(path.read_bytes()==raw,'SESSION_READBACK_FAILED')

class _ClosingConnection(sqlite3.Connection):
    def __exit__(self,*args):
        try: return super().__exit__(*args)
        finally: self.close()

class RuntimeStore(SqliteWorkStore):
    """Host-local connection lifetime fix; no core code or schema change."""
    def __init__(self,path,*,existing=False):
        self.existing=existing
        if existing: require(Path(path).is_file() and not Path(path).is_symlink(),'WORK_STORE_MISSING')
        super().__init__(path)
    def _initialize(self):
        if not self.existing: super()._initialize()
    def _connect(self):
        db=sqlite3.connect(self.path,timeout=30,factory=_ClosingConnection)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        return db

@contextmanager
def owner(root):
    """OS advisory lock; crash releases lock, NOT proof child processes stopped."""
    path=root/'owner.lock'
    require(not path.is_symlink(),'OWNER_LOCK_REDIRECTED')
    with path.open('a+b') as f:
        if path.stat().st_size==0: f.write(b'0'); f.flush()
        f.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc: raise DriverStop('WORK_OWNER_BUSY') from exc
        try: yield
        finally:
            f.seek(0)
            if os.name=='nt': msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
            else: fcntl.flock(f.fileno(),fcntl.LOCK_UN)

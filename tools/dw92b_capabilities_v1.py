"""Pinned, read-only capability contracts for the first DW9.2B slice.
Trusted local root/ports; not an OS sandbox or a general execution facility.
"""
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import hashlib
import re
import stat
from tools.dw89_program_v1 import canonical, digest, hex64, require, Blocked

VERSION = '1.0.0'
MAX_TEXT = 4096
MAX_READ_ATTEMPTS = 2


class ReadFailure(Blocked):
    """Known local read failure: record a terminal receipt, not an ambiguous send."""
    def __init__(self, code, observation):
        super().__init__(code)
        self.observation=observation


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def relative_path(path):
    require(type(path) is str and 0 < len(path) <= 240 and '\\' not in path and ':' not in path, 'PATH_SCOPE')
    p = PurePosixPath(path)
    require(not p.is_absolute() and p.as_posix() == path and bool(p.parts) and all(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', x) and not x.endswith('.') for x in p.parts), 'PATH_SCOPE')
    require(all(x.lower().split('.')[0] not in {'con','prn','aux','nul',*[f'com{i}' for i in range(1,10)],*[f'lpt{i}' for i in range(1,10)]} for x in p.parts), 'PATH_DEVICE')
    return p


@dataclass(frozen=True)
class Spec:
    key: str
    operation: str
    payload_json: str

    def __post_init__(self):
        import json
        require(type(self.key) is str and re.fullmatch(r'[a-z][a-z0-9_-]{0,47}',self.key), 'CAPABILITY_KEY')
        p = json.loads(self.payload_json)
        require(type(p) is dict and canonical(p) == self.payload_json, 'PAYLOAD_CANONICAL')
        if self.operation == 'read-text':
            require(set(p)=={'path','sha256'} and hex64(p['sha256']), 'READ_CONTRACT')
            relative_path(p['path'])
        elif self.operation == 'sum-squares':
            require(set(p)=={'values'} and type(p['values']) is list and 1<=len(p['values'])<=64 and all(type(x) is int and abs(x)<=10000 for x in p['values']), 'COMPUTE_CONTRACT')
        else: raise Blocked('OPERATION_NOT_REGISTERED')

    @classmethod
    def create(cls,key,operation,payload):
        return cls(key,operation,canonical(payload))

    @property
    def payload(self):
        import json
        return json.loads(self.payload_json)

    @property
    def manifest(self):
        return dict(key=self.key, operation=self.operation, version=VERSION, payload=self.payload)

    @property
    def identity(self): return digest(self.manifest)


def safe_path(root, relative):
    require(root.resolve(strict=True)==root and not (getattr(root.lstat(),'st_file_attributes',0)&0x400),'ROOT_CHANGED')
    p = root
    for part in relative_path(relative).parts:
        p = p / part
        info = p.lstat()
        require(not stat.S_ISLNK(info.st_mode) and not (getattr(info,'st_file_attributes',0)&0x400),'PATH_REPARSE')
    require(p.resolve().is_relative_to(root) and p.is_file(),'PATH_NOT_REGULAR')
    return p


def local_read(root, relative):
    path = safe_path(root, relative)
    with path.open('rb') as f:
        data=f.read(MAX_TEXT+1)
    require(len(data)<=MAX_TEXT,'READ_SIZE')
    return data


def execute(spec, root, *, reader=local_read, before_attempt=lambda:None):
    """At most two attempts for known transient read exceptions. No write retries."""
    p=spec.payload
    if spec.operation=='sum-squares':
        before_attempt()
        result=0
        for x in p['values']: result+=x*x
        return dict(spec_sha256=spec.identity, result=result, attempts=1)
    def failure(code,attempt,**extra):
        return ReadFailure(code,dict(spec_sha256=spec.identity,attempts=attempt,classification=code,**extra))
    for attempt in range(1,MAX_READ_ATTEMPTS+1):
        before_attempt()
        try:
            data=reader(root,p['path'])
            break
        except (TimeoutError,InterruptedError):
            if attempt==MAX_READ_ATTEMPTS: raise failure('READ_TRANSIENT_EXHAUSTED',attempt) from None
        except (FileNotFoundError,PermissionError):
            raise failure('READ_UNAVAILABLE',attempt) from None
        except Blocked as exc:
            if str(exc) not in {'PATH_REPARSE','PATH_NOT_REGULAR','ROOT_CHANGED','READ_SIZE'}:raise
            raise failure(str(exc),attempt) from None
    require(type(data) is bytes,'READER_CONTRACT')
    if len(data)>MAX_TEXT:raise failure('READ_SIZE',attempt)
    actual=sha_bytes(data)
    if actual!=p['sha256']:raise failure('READ_EVIDENCE_CHANGED',attempt,observed_sha256=actual)
    try: text=data.decode('utf-8',errors='strict')
    except UnicodeError: raise failure('READ_NOT_UTF8',attempt,observed_sha256=actual) from None
    return dict(spec_sha256=spec.identity,result=text,attempts=attempt)


def verify(spec, value):
    """Pure verification of stored bytes/result against the pinned spec."""
    require(type(value) is dict and set(value)=={'spec_sha256','result','attempts'} and value['spec_sha256']==spec.identity and type(value['attempts']) is int,'OBSERVATION_CONTRACT')
    if spec.operation=='read-text':
        require(1<=value['attempts']<=MAX_READ_ATTEMPTS and type(value['result']) is str,'READ_OBSERVATION')
        try: data=value['result'].encode('utf-8')
        except UnicodeError: raise Blocked('READ_NOT_UTF8') from None
        require(len(data)<=MAX_TEXT and sha_bytes(data)==spec.payload['sha256'],'READ_EVIDENCE_CHANGED')
    else:
        require(value['attempts']==1 and type(value['result']) is int and value['result']==sum(pow(x,2) for x in spec.payload['values']),'COMPUTE_EVIDENCE_CHANGED')
    return value

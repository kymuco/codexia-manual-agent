"""Pure preparation and read-only repository adapters. No publication, execution
of candidate code, dispatch or semantic Work ownership. A read port is trusted.
"""
from dataclasses import dataclass
import ast
import base64
import hashlib
import re
import subprocess
from tools import dw89_program_v1 as j, dw92b_repository_profile_v1 as repo
from tools import dw89_short_protocol_v1 as science, dw89_short_runner_v1 as runner

MAX_FILE=16000
MAX_SNAPSHOT=32000
MAX_PROJECT_FILE=MAX_SNAPSHOT
MAX_PROPOSAL=12000
VERSION='1.0.0'


def sha(raw): return hashlib.sha256(raw).hexdigest()
def oid(raw): return hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
def hex40(v): return type(v) is str and re.fullmatch('[0-9a-f]{40}',v) is not None
def check(ok,code): j.require(ok,code)
def plain(v): return j.strict(j.canonical(v),limit=MAX_SNAPSHOT*4)
def text(v,limit):
    check(type(v) is str and 0<len(v.strip())<=limit and '\x00' not in v,'TEXT_CONTRACT')
    check(len(v.encode())<=limit*4,'TEXT_CONTRACT');return v


@dataclass(frozen=True)
class GitProfile:
    repository:str
    repository_id:int
    commit:str
    tree:str
    files:tuple # exact (path, blob) pins selected by operator
    edit_paths:tuple
    workflow_path:str
    workflow_blob:str
    private:bool=False
    project_sha256:str|None=None

    def __post_init__(self):
        check(type(self.repository) is str and re.fullmatch(r'[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+',self.repository) and '..' not in self.repository and type(self.repository_id) is int and self.repository_id>0,'REPOSITORY_ID')
        check(type(self.private) is bool,'REPOSITORY_VISIBILITY')
        check(self.project_sha256 is None or j.hex64(self.project_sha256),'PROJECT_POLICY_IDENTITY')
        check(all(hex40(x) for x in (self.commit,self.tree,self.workflow_blob)),'GIT_PINS')
        check(type(self.workflow_path) is str and re.fullmatch(r'\.github/workflows/[A-Za-z0-9_-][A-Za-z0-9_.-]*\.ya?ml',self.workflow_path),'WORKFLOW_SCOPE')
        check(type(self.files) is tuple and 1<=len(self.files) and (self.project_sha256 is not None or len(self.files)<=12) and all(type(x) is tuple and len(x)==2 for x in self.files),'FILE_PINS')
        paths=[repo.allowed_path(x[0]) for x in self.files]
        check(len(set(x.casefold() for x in paths))==len(paths) and all(hex40(x[1]) for x in self.files),'FILE_PINS')
        check(type(self.edit_paths) is tuple and 1<=len(self.edit_paths)<=len(paths) and len(set(self.edit_paths))==len(self.edit_paths) and all(type(x) is str and x in paths for x in self.edit_paths),'EDIT_SCOPE')

    @property
    def manifest(self):
        out=dict(repository=self.repository,repository_id=self.repository_id,commit=self.commit,tree=self.tree,files=[list(x) for x in self.files],edit_paths=list(self.edit_paths),workflow_path=self.workflow_path,workflow_blob=self.workflow_blob)
        if self.private:out['private']=True
        if self.project_sha256 is not None:out['project_sha256']=self.project_sha256
        return out
    @property
    def file_limit(self):return MAX_PROJECT_FILE if self.project_sha256 is not None else MAX_FILE
    @property
    def identity(self):return j.digest(self.manifest)
    @classmethod
    def restore(cls,v):
        required={'repository','repository_id','commit','tree','files','edit_paths','workflow_path','workflow_blob'}
        check(type(v) is dict and required<=set(v)<=required|{'private','project_sha256'},'GIT_PROFILE_FIELDS')
        check(type(v['files']) is list and all(type(x) is list and len(x)==2 for x in v['files']) and type(v['edit_paths']) is list,'GIT_PROFILE_FIELDS')
        p=cls(**dict(v,files=tuple(tuple(x) for x in v['files']),edit_paths=tuple(v['edit_paths'])))
        check(p.manifest==v,'GIT_PROFILE_CHANGED');return p



class GhRead:
    """Explicit trusted-host read port using gh CLI; no shell or write method.
    Creating this object grants nothing. The operator must authorize source
    access and inspect data before permitting external cognition.
    """
    def __init__(self,profile,*,run=subprocess.run):
        check(type(profile) is GitProfile,'GIT_PROFILE_REQUIRED')
        prefix='repos/'+profile.repository
        self._allowed=frozenset([prefix,prefix+'/git/commits/'+profile.commit,prefix+'/git/trees/'+profile.tree+'?recursive=1',*[prefix+'/git/blobs/'+oid for _,oid in profile.files]])
        self._run=run
    def __call__(self,endpoint):
        check(type(endpoint) is str and endpoint in self._allowed,'GET_ENDPOINT_SCOPE')
        try:
            result=self._run(['gh','api',endpoint,'--method','GET'],capture_output=True,encoding='utf-8',timeout=60,check=False)
        except subprocess.TimeoutExpired:raise TimeoutError('GITHUB_GET_TIMEOUT') from None
        except (OSError,UnicodeError):raise j.Blocked('GITHUB_GET_FAILED') from None
        check(result.returncode==0,'GITHUB_GET_FAILED')
        return j.strict(result.stdout,limit=4_000_000)


def file_record(path,raw,expected,*,limit=MAX_FILE):
    check(type(raw) is bytes and len(raw)<=limit and oid(raw)==expected,'BLOB_BYTES')
    try:t=raw.decode('utf-8',errors='strict')
    except UnicodeError:raise j.Blocked('BLOB_NOT_UTF8') from None
    check('\x00' not in t and '\r' not in t,'BLOB_TEXT_FORMAT')
    return dict(path=path,blob=expected,sha256=sha(raw),text=t)


def snapshot(profile, read, *, guard=lambda:None):
    """read(endpoint) is a GET-only trusted port. No arbitrary endpoint from model.
    Retry only explicitly transient reads. Immutable object pins; not a proof of
    current branch head or publication authority. No auth material in result.
    """
    check(type(profile) is GitProfile,'GIT_PROFILE_REQUIRED')
    prefix='repos/'+profile.repository
    def get(suffix):
        for i in range(2):
            guard()
            try:
                v=read(prefix+suffix)
                check(type(v) is dict,'GET_RESPONSE');return v
            except (TimeoutError,InterruptedError):
                if i:raise j.Blocked('GET_TRANSIENT_EXHAUSTED') from None
    r=get('');check(type(r.get('id')) is int and r.get('id')==profile.repository_id and r.get('full_name')==profile.repository,'REPOSITORY_CHANGED')
    if profile.private or 'private' in r:check(r.get('private') is profile.private,'REPOSITORY_VISIBILITY_CHANGED')
    c=get('/git/commits/'+profile.commit);check(c.get('sha')==profile.commit and type(c.get('tree')) is dict and c['tree'].get('sha')==profile.tree,'COMMIT_TREE_CHANGED')
    t=get('/git/trees/'+profile.tree+'?recursive=1');check(t.get('sha')==profile.tree and t.get('truncated') is False and type(t.get('tree')) is list and len(t['tree'])<=10000,'TREE_SCOPE')
    rows={}
    for row in t['tree']:
        check(type(row) is dict and type(row.get('path')) is str and row['path'] not in rows and hex40(row.get('sha')),'TREE_ROW')
        rows[row['path']]=row
    pins=dict(profile.files);pins[profile.workflow_path]=profile.workflow_blob
    for path,blob in pins.items():
        row=rows.get(path,{})
        check(row.get('type')=='blob' and row.get('mode')=='100644' and row.get('sha')==blob,'TREE_PIN_CHANGED:'+path)
    files=[]
    for path,blob in profile.files:
        b=get('/git/blobs/'+blob)
        check(b.get('sha')==blob and b.get('encoding')=='base64' and type(b.get('size')) is int and 0<=b['size']<=profile.file_limit and type(b.get('content')) is str and len(b['content'])<=profile.file_limit*2,'BLOB_META')
        try:raw=base64.b64decode(''.join(b['content'].split()),validate=True)
        except (ValueError,TypeError):raise j.Blocked('BLOB_ENCODING') from None
        check(len(raw)==b['size'],'BLOB_SIZE');files.append(file_record(path,raw,blob,limit=profile.file_limit))
        check(len(j.canonical(files).encode())<=MAX_SNAPSHOT,'SNAPSHOT_DIGEST_OR_SIZE')
    out=dict(schema='codexia.dw92b.git-snapshot.v1',profile=profile.manifest,profile_sha256=profile.identity,files=files,workflow_verified_in_tree=True)
    result=dict(out,snapshot_sha256=j.digest(out));return verify_snapshot(profile,result)


def verify_snapshot(profile,value):
    check(type(profile) is GitProfile and type(value) is dict and set(value)=={'schema','profile','profile_sha256','files','workflow_verified_in_tree','snapshot_sha256'},'SNAPSHOT_FIELDS')
    check(value['schema']=='codexia.dw92b.git-snapshot.v1' and value['profile']==profile.manifest and value['profile_sha256']==profile.identity and value['workflow_verified_in_tree'] is True,'SNAPSHOT_SCOPE')
    check(type(value['files']) is list and len(value['files'])==len(profile.files),'SNAPSHOT_FILES')
    for (path,blob),row in zip(profile.files,value['files']):
        check(type(row) is dict and type(row.get('text')) is str,'SNAPSHOT_FILE')
        check(row==file_record(path,row['text'].encode(),blob,limit=profile.file_limit),'SNAPSHOT_FILE_CHANGED')
    check(value['snapshot_sha256']==j.digest({k:v for k,v in value.items() if k!='snapshot_sha256'}) and len(j.canonical(value).encode())<=MAX_SNAPSHOT,'SNAPSHOT_DIGEST_OR_SIZE')
    return value


def compile_patch(profile,basis,proposal):
    """Generalize DW9.1 exact replacement compiler. Domain-specific policy and
    CI acceptance are separate gates, not implied by syntactic validity.
    """
    verify_snapshot(profile,basis)
    check(type(proposal) is dict and set(proposal)=={'task','criteria','edits'} and len(j.canonical(proposal).encode())<=MAX_PROPOSAL,'PATCH_FIELDS')
    text(proposal['task'],1600);criteria=proposal['criteria'];edits=proposal['edits']
    check(type(criteria) is list and 1<=len(criteria)<=5,'PATCH_CRITERIA');[text(x,1600) for x in criteria]
    check(type(edits) is list and 1<=len(edits)<=8,'PATCH_EDITS')
    sources={x['path']:x for x in basis['files']};changed={}
    for e in edits:
        check(type(e) is dict and set(e)=={'path','before','after'},'EDIT_FIELDS')
        p,a,b=e['path'],e['before'],e['after']
        check(type(p) is str and p in profile.edit_paths,'EDIT_OUTSIDE_SCOPE')
        check(type(a) is str and type(b) is str and 0<len(a.encode())<=6000 and len(b.encode())<=7000 and a!=b and '\x00' not in a+b and '\r' not in a+b,'EDIT_TEXT')
        original=changed.get(p,sources[p]['text']);check(original.count(a)==1,'EDIT_NOT_UNIQUE')
        changed[p]=original.replace(a,b,1)
    files={}
    for p,t in sorted(changed.items()):
        raw=t.encode();check(t!=sources[p]['text'] and len(raw)<=profile.file_limit,'EDIT_EMPTY_OR_SIZE')
        if p.endswith('.py'):
            try:ast.parse(t)
            except (SyntaxError,ValueError,RecursionError):raise j.Blocked('PATCH_SYNTAX') from None
        files[p]=dict(before_blob=sources[p]['blob'],after_blob=oid(raw),sha256=sha(raw),text=t)
    body=dict(schema='codexia.dw92b.patch-candidate.v1',profile_sha256=profile.identity,basis_sha256=basis['snapshot_sha256'],proposal=plain(proposal),files=files,publication_authorized=False,ci_verified=False,delivered=False)
    check(len(j.canonical(body).encode())<=MAX_SNAPSHOT,'PATCH_SIZE')
    return dict(body,candidate_sha256=j.digest(body))


def verify_patch(profile,basis,proposal,result):
    check(j.canonical(result)==j.canonical(compile_patch(profile,basis,proposal)),'PATCH_CANDIDATE_CHANGED');return result


def compile_protocol(predecessor,cycle,proposal):
    check(type(proposal) is dict and len(j.canonical(proposal).encode())<=MAX_PROPOSAL,'PROTOCOL_FIELDS')
    return science.compile_proposal(proposal,predecessor=predecessor,cycle=cycle)


def verify_protocol(predecessor,cycle,proposal,result):
    check(j.canonical(result)==j.canonical(compile_protocol(predecessor,cycle,proposal)),'PROTOCOL_CHANGED');return result


def score_trace(plan,trace,online):
    """Reuse DW8.9 scorer and online replay. Verify supplied data only: external
    run provenance, source authenticity and scientific validity are NOT proved.
    """
    science.check_plan(plan)
    verification=runner.verify_online(plan,trace,online)
    scored=science.score(plan,trace)
    body=dict(schema='codexia.dw92b.scored-trace.v1',protocol_sha256=plan['protocol_sha256'],trace_sha256=j.digest(trace),online_sha256=j.digest(online),score=scored,replay=verification,external_provenance_verified=False,execution_authorized=False,scientific_validity_verified=False)
    return dict(body,receipt_sha256=j.digest(body))


def verify_score(plan,trace,online,result):
    check(j.canonical(result)==j.canonical(score_trace(plan,trace,online)),'SCORE_RECEIPT_CHANGED');return result

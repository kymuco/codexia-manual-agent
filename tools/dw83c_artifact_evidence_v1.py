"""Bounded acquisition of one named artifact from an exact completed run.

Trusted Host supplies the scope. No extraction, execution, remote writes,
scientific validation, or completion claim. One Work owner assumed.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import subprocess
import threading
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import UUID, uuid5

from codexia_manual_agent.artifact_core import ArtifactAdmission, ArtifactRef
from codexia_manual_agent.capability_core import (
    CapabilityBinding, CapabilityHostBridge, CapabilityHostRequest,
    CapabilityNeedState, CapabilityOutcome, project_capability_handoff,
    project_capability_need,
)
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from tools import dw6_github_pr_gate_v1 as gate
from tools import dw83c_run_observation_v1 as observation

HOST_ID = 'standalone.github-artifact-evidence-v1'
OPERATION = 'acquire-workflow-artifact'
BINDING = CapabilityBinding.create(capability_id='github-artifact-evidence',
    version='1.0.0', contract_digest=gate._sha256('DW83C3: exact successful run; one named artifact; bounded ZIP; verified bytes; canonical reference; no completion'))
MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 128 * 1024 * 1024
MAX_MEMBERS = 256
MAX_METADATA_BYTES = 2 * 1024 * 1024


def require(ok, reason):
    if not ok:
        raise gate.GateStop(reason)


@dataclass(frozen=True)
class ArtifactEvidenceScope:
    work_id: str
    need_digest: str
    observation_need_id: str
    observation_outcome_id: str
    observation_outcome_digest: str
    repository: str
    run_id: int
    run_attempt: int
    artifact_name: str
    max_archive_bytes: int
    max_uncompressed_bytes: int
    max_members: int
    store_path: str

    def __post_init__(self):
        for k in ('work_id', 'observation_need_id', 'observation_outcome_id'):
            gate._valid(getattr(self,k),gate.UUID_RE,k)
        for k in ('need_digest','observation_outcome_digest'):
            gate._valid(getattr(self,k),gate.SHA256_RE,k)
        gate._endpoint(self.repository,'actions/runs')
        require(type(self.run_id) is int and self.run_id>0 and type(self.run_attempt) is int and self.run_attempt==1,'INVALID_RUN_IDENTITY')
        require(type(self.artifact_name) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',self.artifact_name),'INVALID_ARTIFACT_NAME')
        for k,limit in (('max_archive_bytes',MAX_ARCHIVE_BYTES),('max_uncompressed_bytes',MAX_UNCOMPRESSED_BYTES),('max_members',MAX_MEMBERS)):
            require(type(getattr(self,k)) is int and 0<getattr(self,k)<=limit,'INVALID_ARTIFACT_BUDGET:'+k)
        require(type(self.store_path) is str and Path(self.store_path).is_absolute(),'INVALID_STORE_PATH')

    @property
    def parameters(self):
        return {k:v for k,v in asdict(self).items() if k not in {'work_id','need_digest','store_path'}}

    @property
    def run_endpoint(self):
        return gate._endpoint(self.repository,f'actions/runs/{self.run_id}')

    @property
    def list_endpoint(self):
        return self.run_endpoint+'/artifacts?per_page=100'

    def archive_endpoint(self,artifact_id):
        require(type(artifact_id) is int and artifact_id>0,'INVALID_ARTIFACT_ID')
        return gate._endpoint(self.repository,f'actions/artifacts/{artifact_id}/zip')


def _bounded_get(endpoint, limit, *, timeout=120):
    """Binary stdout, bounded read, deadline, no shell or credential export."""
    argv=['gh','api','--hostname','github.com','--method','GET',
          '--header','Accept: application/vnd.github+json',
          '--header','X-GitHub-Api-Version: 2026-03-10',endpoint]
    expired=threading.Event()
    with subprocess.Popen(argv,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as p:
        def stop():
            expired.set()
            if p.poll() is None:
                try: p.kill()
                except ProcessLookupError: pass
        timer=threading.Timer(timeout,stop)
        timer.daemon=True
        timer.start()
        try:
            data=p.stdout.read(limit+1)
            require(len(data)<=limit,'REMOTE_RESPONSE_SIZE_LIMIT')
            p.wait(timeout=timeout)
            require(not expired.is_set() and p.returncode==0,'ARTIFACT_GET_FAILED')
            return data
        finally:
            timer.cancel()
            if p.poll() is None:
                p.kill()
            timer.join()


def _select(value,scope):
    require(type(value) is dict and type(value.get('artifacts')) is list and type(value.get('total_count')) is int
        and value['total_count']==len(value['artifacts'])<=100,'ARTIFACT_LIST_INCOMPLETE')
    ids=set(); matches=[]
    for item in value['artifacts']:
        require(type(item) is dict and type(item.get('id')) is int and item['id']>0 and item['id'] not in ids
            and type(item.get('name')) is str,'ARTIFACT_LIST_IDENTITY_INVALID')
        ids.add(item['id'])
        if item['name']==scope.artifact_name: matches.append(item)
    require(len(matches)==1,'EXPECTED_ARTIFACT_NOT_UNIQUE')
    return matches[0]


class GitHubArtifactEvidenceApi:
    """Only exact run/list GETs, and one ZIP GET for the selected artifact ID."""
    def __init__(self,scope):
        require(isinstance(scope,ArtifactEvidenceScope),'INVALID_ARTIFACT_SCOPE')
        self.scope=scope
        self.selected_id=None
        self.download_called=False

    def call(self,method,endpoint,body=None):
        require(method=='GET' and body is None and endpoint in {self.scope.run_endpoint,self.scope.list_endpoint},'ARTIFACT_API_DENIED')
        value=json.loads(_bounded_get(endpoint,MAX_METADATA_BYTES))
        require(type(value) is dict,'ARTIFACT_METADATA_INVALID')
        if endpoint==self.scope.list_endpoint:
            selected=_select(value,self.scope)['id']
            require(self.selected_id in (None,selected),'ARTIFACT_SELECTION_CHANGED')
            self.selected_id=selected
        return value

    def download(self,artifact_id,limit):
        require(type(artifact_id) is int and artifact_id==self.selected_id and type(limit) is int
            and 0<limit<=self.scope.max_archive_bytes and not self.download_called,'ARTIFACT_DOWNLOAD_DENIED')
        self.download_called=True
        return _bounded_get(self.scope.archive_endpoint(artifact_id),limit)


def _zip_manifest(raw,scope):
    require(type(raw) is bytes and 0<len(raw)<=scope.max_archive_bytes,'ARCHIVE_SIZE_LIMIT')
    # The archive stays opaque on disk. No extract/extractall and no execution.
    files=[]; nodes={}; seen=set(); declared=0; actual=0
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos=z.infolist()
        require(0<len(infos)<=scope.max_members,'ZIP_MEMBER_LIMIT')
        for item in infos:
            name=item.filename; directory=item.is_dir()
            require(item.orig_filename==name and 0<len(name)<=240 and not name.startswith('/') and '\\' not in name,'UNSAFE_ZIP_PATH')
            parts=name[:-1].split('/') if directory else name.split('/')
            for part in parts:
                require(re.fullmatch(r'[A-Za-z0-9_. -]{1,120}',part) and part not in ('.','..') and not part.endswith((' ','.'))
                    and part.split('.')[0].upper() not in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))},'UNSAFE_ZIP_PATH')
            mode=stat.S_IFMT(item.external_attr>>16)
            require(mode in (0,stat.S_IFDIR if directory else stat.S_IFREG) and not item.flag_bits&1
                and item.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED),'UNSAFE_ZIP_MEMBER_TYPE')
            for i in range(1,len(parts)+1):
                path='/'.join(parts[:i]); key=path.casefold(); isdir=i<len(parts) or directory
                require(key not in nodes or nodes[key]==(path,isdir),'ZIP_PATH_COLLISION')
                nodes[key]=(path,isdir)
            key='/'.join(parts).casefold()
            require(key not in seen,'DUPLICATE_ZIP_MEMBER')
            seen.add(key)
            require(item.file_size>=0 and (not directory or item.file_size==0),'INVALID_ZIP_MEMBER_SIZE')
            declared+=item.file_size
            require(declared<=scope.max_uncompressed_bytes,'ZIP_UNCOMPRESSED_LIMIT')
        for item in infos:
            digest=hashlib.sha256(); size=0
            with z.open(item) as handle:
                while chunk:=handle.read(64*1024):
                    size+=len(chunk); actual+=len(chunk)
                    require(size<=item.file_size and actual<=scope.max_uncompressed_bytes,'ZIP_UNCOMPRESSED_LIMIT')
                    digest.update(chunk)
            require(size==item.file_size,'ZIP_MEMBER_SIZE_MISMATCH')
            if not item.is_dir():
                files.append({'path':item.filename,'bytes':size,'sha256':digest.hexdigest()})
    require(bool(files) and actual==declared,'ZIP_EMPTY_OR_SIZE_MISMATCH')
    return sorted(files,key=lambda x:x['path'])


class GitHubArtifactEvidencePort:
    host_id=HOST_ID

    def __init__(self,*,store,scope,api):
        require(isinstance(store,SqliteWorkStore) and isinstance(scope,ArtifactEvidenceScope),'INVALID_HOST_CONFIGURATION')
        self.store,self.scope,self.api=store,scope,api
        require(str(store.path.resolve(strict=True))==scope.store_path,'ARTIFACT_STORE_CHANGED')
        self.journal=Path(scope.store_path+'.github-artifact-evidence-v1')

    def _source(self,events,need):
        s=self.scope
        source=project_capability_need(events,s.observation_need_id); o=source.outcome
        h=project_capability_handoff(events,s.observation_need_id)
        require(source.state is CapabilityNeedState.SUCCEEDED and o is not None and h is not None and h.host_id==observation.HOST_ID
            and source.need.binding==observation.BINDING and source.need.operation==observation.OPERATION
            and source.need.workflow_run_id==need.workflow_run_id and o.outcome_id==s.observation_outcome_id
            and o.outcome_digest==s.observation_outcome_digest,'ARTIFACT_SOURCE_CHANGED')
        obs=o.observation; params=dict(source.need.parameters)
        require(obs.get('kind')=='workflow-run-observation' and dict(obs.get('scope',{}))==params
            and params.get('repository')==s.repository and params.get('run_id')==s.run_id and params.get('run_attempt')==s.run_attempt
            and obs.get('terminal') is True and obs.get('jobs_observed') is True and dict(obs.get('run',{}))=={'status':'completed','conclusion':'success'}
            and obs.get('artifacts_verified') is False and obs.get('completion_authorized') is False,'ARTIFACT_SOURCE_NOT_SUCCESSFUL')
        old_scope=observation.RunObservationScope(work_id=need.work_id,need_digest=source.need.need_digest,store_path=s.store_path,**params)
        validator=observation.GitHubRunObservationPort(store=self.store,scope=old_scope,api=None)
        dispatch_scope=validator._source(events,source.need)
        require(dict(obs.get('dispatch_scope',{}))==dispatch_scope,'ARTIFACT_DISPATCH_SOURCE_CHANGED')
        return validator,dispatch_scope

    def _request(self,request,*,pending):
        require(isinstance(request,CapabilityHostRequest),'INVALID_HOST_REQUEST')
        n,h,s=request.need.need,request.handoff,self.scope
        require(n.work_id==s.work_id and n.need_digest==s.need_digest and n.binding==BINDING and n.operation==OPERATION
            and dict(n.parameters)==s.parameters and h.host_id==HOST_ID,'ARTIFACT_SCOPE_MISMATCH')
        events=self.store.events(n.work_id); current=project_capability_need(events,n.need_id)
        require(current.need==n and project_capability_handoff(events,n.need_id)==h,'ARTIFACT_CANONICAL_BINDING_CHANGED')
        validator,source=self._source(events,n)
        if pending:
            snap=self.store.snapshot(n.work_id)
            require(current.state is CapabilityNeedState.PENDING and snap.state is WorkState.ACTIVE and snap.revision==h.start_revision+1
                and snap.last_event_digest==h.to_event().event_digest,'ARTIFACT_FRONTIER_CHANGED')
        return current,validator,source

    def _paths(self,request):
        stem=self.journal/request.handoff.handoff_id
        return stem.with_suffix('.admitted.json'),stem.with_suffix('.zip'),stem.with_suffix('.outcome.json')

    def _identity(self,request):
        return {'schema':'codexia.dw83c3.artifact-evidence.v1','scope':asdict(self.scope),'handoff_digest':request.handoff.handoff_digest}

    def _run(self,value,validator,source):
        require(validator._run(value,source)=={'status':'completed','conclusion':'success'},'ARTIFACT_RUN_NOT_SUCCESSFUL')
        repo=value['repository'].get('id'); head=value['head_repository'].get('id')
        require(type(repo) is int and repo>0 and head==repo,'ARTIFACT_RUN_REPOSITORY_ID_INVALID')
        return repo

    def _metadata(self,item,source,repo_id):
        s=self.scope; digest=item.get('digest'); size=item.get('size_in_bytes'); run=item.get('workflow_run')
        require(item.get('name')==s.artifact_name and item.get('expired') is False and type(size) is int and 0<size<=s.max_archive_bytes
            and type(digest) is str and re.fullmatch(r'sha256:[0-9a-f]{64}',digest),'ARTIFACT_METADATA_INVALID')
        require(type(run) is dict and all(run.get(k)==v for k,v in {'id':s.run_id,'repository_id':repo_id,'head_repository_id':repo_id,
            'head_branch':source['ref'],'head_sha':source['head_sha']}.items()),'ARTIFACT_RUN_BINDING_CHANGED')
        return {'id':item['id'],'name':item['name'],'bytes':size,'sha256':digest[7:],'repository_id':repo_id}

    def _content(self,request,raw,metadata,archive):
        require(type(raw) is bytes and len(raw)==metadata['bytes'] and hashlib.sha256(raw).hexdigest()==metadata['sha256'],'ARTIFACT_BYTES_MISMATCH')
        files=_zip_manifest(raw,self.scope)
        ref=ArtifactRef.create(artifact_id=str(uuid5(UUID(request.handoff.handoff_id),'github-artifact:'+str(metadata['id']))),
            content_sha256=metadata['sha256'],size_bytes=metadata['bytes'],locator=archive.resolve().as_uri(),media_type='application/zip')
        return files,ref

    def submit(self,request):
        _,validator,source=self._request(request,pending=True)
        admitted,archive,result=self._paths(request); identity=self._identity(request)
        require(not archive.exists() and not result.exists(),'ARTIFACT_ALREADY_RECORDED')
        gate._write_new(admitted,identity)
        def get(endpoint):
            self._request(request,pending=True)
            require(endpoint in {self.scope.run_endpoint,self.scope.list_endpoint},'ARTIFACT_API_DENIED')
            return self.api.call('GET',endpoint)
        repo_id=self._run(get(self.scope.run_endpoint),validator,source)
        item=_select(get(self.scope.list_endpoint),self.scope)
        metadata=self._metadata(item,source,repo_id)
        self._request(request,pending=True)
        raw=self.api.download(metadata['id'],metadata['bytes'])
        files,ref=self._content(request,raw,metadata,archive)
        require(self._run(get(self.scope.run_endpoint),validator,source)==repo_id,'ARTIFACT_RUN_CHANGED_DURING_DOWNLOAD')
        self._request(request,pending=True)
        require(json.loads(admitted.read_bytes())==identity,'ARTIFACT_ADMISSION_CHANGED')
        with archive.open('xb') as handle:
            handle.write(raw); handle.flush(); os.fsync(handle.fileno())
        require(archive.read_bytes()==raw,'ARTIFACT_LOCAL_READBACK_FAILED')
        obs={'kind':'workflow-artifact-evidence','scope':self.scope.parameters,'dispatch_scope':source,'metadata':metadata,
            'members':files,'artifact_ref':ref.to_dict(),'artifact_bytes_verified':True,'domain_evidence_verified':False,
            'completion_authorized':False,'remote_get_calls':4}
        outcome=CapabilityOutcome.succeeded(request.need,attempt_id='github-artifact-evidence:'+request.handoff.handoff_id,
            attempt_digest=gate._sha256(gate._json(identity)),observation=obs)
        gate._write_new(result,{'identity':identity,'outcome':outcome.to_dict()})
        return outcome

    def recover(self,request):
        """Revalidate local bytes and receipt only; never download again."""
        current,_,source=self._request(request,pending=False)
        admitted,archive,result=self._paths(request); identity=self._identity(request)
        require(admitted.is_file() and json.loads(admitted.read_bytes())==identity,'ARTIFACT_ADMISSION_MISSING_OR_CHANGED')
        require(result.is_file() and archive.is_file() and not archive.is_symlink(),'ARTIFACT_RECEIPT_OR_BYTES_MISSING')
        saved=json.loads(result.read_bytes())
        require(saved.get('identity')==identity,'ARTIFACT_RECEIPT_CHANGED')
        o=CapabilityOutcome.from_dict(saved['outcome']); obs=o.observation
        require(o.attempt_id=='github-artifact-evidence:'+request.handoff.handoff_id and o.attempt_digest==gate._sha256(gate._json(identity))
            and o.need_digest==request.need.need.need_digest and o.status.value=='succeeded' and obs.get('kind')=='workflow-artifact-evidence'
            and dict(obs.get('scope',{}))==self.scope.parameters and dict(obs.get('dispatch_scope',{}))==source
            and obs.get('artifact_bytes_verified') is True and obs.get('domain_evidence_verified') is False
            and obs.get('completion_authorized') is False,'ARTIFACT_OUTCOME_BINDING_CHANGED')
        metadata=dict(obs['metadata'])
        require(set(metadata)=={'id','name','bytes','sha256','repository_id'} and type(metadata['id']) is int and metadata['id']>0
            and metadata['name']==self.scope.artifact_name and type(metadata['bytes']) is int and 0<metadata['bytes']<=self.scope.max_archive_bytes
            and type(metadata['sha256']) is str and re.fullmatch(r'[0-9a-f]{64}',metadata['sha256']) and type(metadata['repository_id']) is int
            and metadata['repository_id']>0,'ARTIFACT_RECEIPT_METADATA_INVALID')
        with archive.open('rb') as handle: raw=handle.read(self.scope.max_archive_bytes+1)
        files,ref=self._content(request,raw,metadata,archive)
        require([dict(x) for x in obs['members']]==files and dict(obs['artifact_ref'])==ref.to_dict(),'ARTIFACT_LOCAL_EVIDENCE_CHANGED')
        if current.outcome is not None:
            require(current.outcome==o,'ARTIFACT_CANONICAL_OUTCOME_CONFLICT')
            return current
        self._request(request,pending=True)
        return CapabilityHostBridge(self.store).record_outcome(o,host_id=HOST_ID)

    def record_artifact(self,request):
        """Explicit product/host step after Outcome; idempotent ArtifactAdmission."""
        current=self.recover(request)
        ref=ArtifactRef.from_dict(current.outcome.observation['artifact_ref'])
        return ArtifactAdmission(self.store).record(self.store.snapshot(request.need.need.work_id),ref)

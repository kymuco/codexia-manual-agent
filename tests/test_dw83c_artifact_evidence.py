"""Actual canonical dispatch and run observation, fake artifact API."""
import hashlib
import io
import json
import stat
import sys
import zipfile
from dataclasses import replace

import pytest
from codexia_manual_agent.artifact_core import project_artifact_refs
from codexia_manual_agent.capability_core import (
    CapabilityAdmission, CapabilityHostBridge, CapabilityHostPortError,
    CapabilityNeed, CapabilityNeedState,
)
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.workflow_core import project_workflow_run
from tools import dw83c_artifact_evidence_v1 as m, dw6_github_pr_gate_v1 as gate
from test_dw83c_run_observation import ready, new_observation
from test_dw83c_workflow_dispatch import setup, req, HEAD, REPO


def make_zip(items=None):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name,data in (items if items is not None else [('report.json',b'{"result":4}'),('data/scores.csv',b'x,y\n2,4\n')]):
            # Keep deliberately malformed names on disk even on Windows.
            if isinstance(name,str) and '\\' in name:
                info=zipfile.ZipInfo(name)
                info.filename=name
                info.compress_type=z.compression
                name=info
            z.writestr(name,data)
    return buf.getvalue()


class ArtifactApi:
    def __init__(self,run):
        self.run={**run,'repository':{'full_name':REPO,'id':77},'head_repository':{'full_name':REPO,'id':77}}
        self.calls=[]; self.changed=False
        self.raw=make_zip()
        self.item={'id':987,'name':'result','expired':False,'size_in_bytes':len(self.raw),'digest':'sha256:'+hashlib.sha256(self.raw).hexdigest(),
                   'workflow_run':{'id':456,'repository_id':77,'head_repository_id':77,'head_branch':'smoke-base','head_sha':HEAD}}
        self.listing={'total_count':1,'artifacts':[self.item]}
    def update_zip(self,raw):
        self.raw=raw; self.item.update(size_in_bytes=len(raw),digest='sha256:'+hashlib.sha256(raw).hexdigest())
    def call(self,method,endpoint,body=None):
        assert method=='GET' and body is None
        self.calls.append(endpoint)
        if endpoint.endswith('/artifacts?per_page=100'): return self.listing
        assert endpoint==f'repos/{REPO}/actions/runs/456'
        return self.run
    def download(self,artifact_id,limit):
        self.calls.append(('download',artifact_id,limit))
        assert artifact_id==987 and limit==self.item['size_in_bytes']
        if self.changed: self.run['run_attempt']=2
        return self.raw


@pytest.fixture
def observed(ready):
    store,source,api,dispatch_api=ready
    pending,port=new_observation(store,source,api)
    result=CapabilityHostBridge(store).dispatch_once(pending,port)
    return store,result,ArtifactApi(api.run),dispatch_api


def new_artifact(store,source,api,**overrides):
    n=source.need; o=source.outcome
    params=dict(observation_need_id=n.need_id,observation_outcome_id=o.outcome_id,observation_outcome_digest=o.outcome_digest,
        repository=REPO,run_id=456,run_attempt=1,artifact_name='result',max_archive_bytes=4096,max_uncompressed_bytes=8192,max_members=20)
    params.update(overrides)
    workflow=project_workflow_run(store.events(n.work_id),n.workflow_run_id)
    need=CapabilityNeed.create(workflow=workflow,snapshot=store.snapshot(n.work_id),binding=m.BINDING,operation=m.OPERATION,parameters=params)
    pending=CapabilityAdmission(store).admit_need(need)
    scope=m.ArtifactEvidenceScope(work_id=n.work_id,need_digest=need.need_digest,store_path=str(store.path.resolve()),**params)
    return pending,m.GitHubArtifactEvidencePort(store=store,scope=scope,api=api)


def test_exact_artifact_and_record_ref(observed):
    store,source,api,dispatch_api=observed
    p,port=new_artifact(store,source,api)
    result=CapabilityHostBridge(store).dispatch_once(p,port)
    assert result.state is CapabilityNeedState.SUCCEEDED
    obs=result.outcome.observation
    assert obs['artifact_bytes_verified'] is True and obs['domain_evidence_verified'] is False and obs['completion_authorized'] is False
    assert [x['path'] for x in obs['members']]==['data/scores.csv','report.json']
    assert obs['members'][1]['sha256']==hashlib.sha256(b'{"result":4}').hexdigest()
    assert port._paths(req(store,p))[1].read_bytes()==api.raw
    assert not project_artifact_refs(store.events(p.need.work_id))
    ref=port.record_artifact(req(store,p))
    assert ref.content_sha256==hashlib.sha256(api.raw).hexdigest()
    assert project_artifact_refs(store.events(p.need.work_id))==(ref,)
    rev=store.snapshot(p.need.work_id).revision
    assert port.record_artifact(req(store,p))==ref and port.recover(req(store,p))==result
    assert CapabilityHostBridge(store).dispatch_once(p,port)==result
    assert len(api.calls)==4 and dispatch_api.posts==1 and store.snapshot(p.need.work_id).revision==rev


def test_interruption_and_reopen(observed):
    store,source,api,_=observed
    p,port=new_artifact(store,source,api)
    class Interrupt:
        host_id=m.HOST_ID
        def submit(self,request):
            port.submit(request)
            raise RuntimeError('controlled interruption')
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,Interrupt())
    rev=store.snapshot(p.need.work_id).revision
    reopened=SqliteWorkStore(store.path)
    port=m.GitHubArtifactEvidencePort(store=reopened,scope=port.scope,api=api)
    result=port.recover(req(reopened,p))
    assert result.state is CapabilityNeedState.SUCCEEDED and reopened.snapshot(p.need.work_id).revision==rev+1
    ref=port.record_artifact(req(reopened,p))
    assert reopened.snapshot(p.need.work_id).revision==rev+2
    assert port.record_artifact(req(reopened,p))==ref and len(api.calls)==4


@pytest.mark.parametrize('overrides',[{'run_id':999},{'observation_outcome_digest':'b'*64},{'repository':'owner/other'}])
def test_source_scope_mismatch(observed,overrides):
    store,source,api,_=observed
    p,port=new_artifact(store,source,api,**overrides)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,port)
    assert not api.calls


@pytest.mark.parametrize('status,conclusion',[('queued',None),('completed','failure')])
def test_non_success_source(ready,status,conclusion):
    store,source,api,_=ready
    api.run.update(status=status,conclusion=conclusion); api.jobs['jobs'][0]['conclusion']=conclusion
    p,port=new_observation(store,source,api)
    observed=CapabilityHostBridge(store).dispatch_once(p,port)
    remote=ArtifactApi(api.run); p,port=new_artifact(store,observed,remote)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,port)
    assert not remote.calls


@pytest.mark.parametrize('case',['incomplete','duplicate_name','duplicate_id','missing','expired','missing_digest','wrong_run','wrong_repo','wrong_head','oversize','wrong_bytes','wrong_digest','changed_attempt','wrong_branch','wrong_repo_id'])
def test_metadata_and_run_fail_closed(observed,case):
    store,source,api,_=observed
    if case=='incomplete': api.listing['total_count']=2
    if case=='duplicate_name': api.listing={'total_count':2,'artifacts':[api.item,{**api.item,'id':988}]}
    if case=='duplicate_id': api.listing={'total_count':2,'artifacts':[api.item,{**api.item,'name':'other'}]}
    if case=='missing': api.item['name']='other'
    if case=='expired': api.item['expired']=True
    if case=='missing_digest': api.item['digest']=None
    if case=='wrong_run': api.item['workflow_run']['id']=999
    if case=='wrong_repo': api.item['workflow_run']['repository_id']=99
    if case=='wrong_head': api.item['workflow_run']['head_sha']='b'*40
    if case=='oversize': api.item['size_in_bytes']=99999
    if case=='wrong_bytes': api.raw+=b'x'
    if case=='wrong_digest': api.item['digest']='sha256:'+'b'*64
    if case=='changed_attempt': api.changed=True
    if case=='wrong_branch': api.run['head_branch']='other'
    if case=='wrong_repo_id': api.run['head_repository']['id']=99
    p,port=new_artifact(store,source,api)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,port)
    assert not port._paths(req(store,p))[2].exists()
    count=len(api.calls)
    with pytest.raises(gate.GateStop): port.recover(req(store,p))
    assert CapabilityHostBridge(store).dispatch_once(p,port).state is CapabilityNeedState.PENDING and len(api.calls)==count


@pytest.mark.parametrize('name',['../escape','/absolute','C:/file','a\\b','a/../b','NUL.txt','a//b','file.','file ','a:stream','a?b'])
def test_unsafe_archive_names(observed,name):
    store,source,api,_=observed
    raw=make_zip([(name,b'x')])
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        assert archive.infolist()[0].orig_filename==name, 'TEST_FIXTURE_NAME_NORMALIZED'
    api.update_zip(raw)
    p,port=new_artifact(store,source,api)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,port)
    assert not port._paths(req(store,p))[1].exists()


@pytest.mark.parametrize('items',[[('a',b'x'),('A',b'y')],[('a/b',b'x'),('A/c',b'y')],[('a',b'x'),('a/b',b'y')]])
def test_collision(observed,items):
    store,source,api,_=observed
    api.update_zip(make_zip(items)); p,port=new_artifact(store,source,api)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,port)


@pytest.mark.parametrize('case',['symlink','too_many','expanded','not_zip','crc'])
def test_bad_zip(observed,case):
    store,source,api,_=observed
    kwargs={}
    if case=='symlink':
        item=zipfile.ZipInfo('link'); item.create_system=3; item.external_attr=(stat.S_IFLNK|0o777)<<16
        api.update_zip(make_zip([(item,b'target')]))
    if case=='too_many': kwargs['max_members']=1
    if case=='expanded': kwargs['max_uncompressed_bytes']=1
    if case=='not_zip': api.update_zip(b'not a zip')
    if case=='crc':
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_STORED) as z: z.writestr('file.txt',b'unique data')
        api.update_zip(buf.getvalue().replace(b'unique data',b'broken data'))
    p,port=new_artifact(store,source,api,**kwargs)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,port)
    assert not port._paths(req(store,p))[2].exists()


@pytest.mark.parametrize('case',['bytes','missing','receipt'])
def test_local_integrity_recheck(observed,case):
    store,source,api,_=observed
    p,port=new_artifact(store,source,api); CapabilityHostBridge(store).dispatch_once(p,port)
    _,archive,receipt=port._paths(req(store,p))
    if case=='bytes': archive.write_bytes(b'tampered')
    if case=='missing': archive.unlink()
    if case=='receipt':
        value=json.loads(receipt.read_bytes()); value['identity']['scope']['run_id']=999; receipt.write_text(json.dumps(value))
    with pytest.raises(gate.GateStop): port.record_artifact(req(store,p))
    assert len(api.calls)==4 and not project_artifact_refs(store.events(p.need.work_id))


def test_transport_allowlist(observed,monkeypatch):
    store,source,api,_=observed
    p,port=new_artifact(store,source,api)
    calls=[]
    def get(ep,limit):
        calls.append((ep,limit))
        return json.dumps(api.listing).encode() if ep==port.scope.list_endpoint else api.raw
    monkeypatch.setattr(m,'_bounded_get',get)
    transport=m.GitHubArtifactEvidenceApi(port.scope)
    for method,ep,body in [('POST',port.scope.run_endpoint,None),('GET',port.scope.run_endpoint,{}),('GET',port.scope.archive_endpoint(987),None)]:
        with pytest.raises(gate.GateStop): transport.call(method,ep,body)
    with pytest.raises(gate.GateStop): transport.download(987,len(api.raw))
    transport.call('GET',port.scope.list_endpoint)
    with pytest.raises(gate.GateStop): transport.download(988,len(api.raw))
    assert transport.download(987,len(api.raw))==api.raw
    with pytest.raises(gate.GateStop): transport.download(987,len(api.raw))
    assert len(calls)==2


def test_bounded_binary_transport(monkeypatch):
    original=m.subprocess.Popen
    def popen(argv,**kwargs):
        assert argv[0:5]==['gh','api','--hostname','github.com','--method'] and argv[5]=='GET'
        return original([sys.executable,'-c','import sys;sys.stdout.buffer.write(b"\\x00\\xff"*100)'],**kwargs)
    monkeypatch.setattr(m.subprocess,'Popen',popen)
    assert m._bounded_get('test',200,timeout=5)==b'\x00\xff'*100
    with pytest.raises(gate.GateStop,match='SIZE_LIMIT'): m._bounded_get('test',199,timeout=5)


def test_download_error_not_replayed(observed):
    store,source,api,_=observed
    p,port=new_artifact(store,source,api)
    def fail(*args):
        api.calls.append('failed-download'); raise OSError('network')
    api.download=fail
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,port)
    with pytest.raises(gate.GateStop): port.recover(req(store,p))
    assert CapabilityHostBridge(store).dispatch_once(p,port).state is CapabilityNeedState.PENDING and len(api.calls)==3


def test_bounded_transport_timeout(monkeypatch):
    original=m.subprocess.Popen
    def popen(argv,**kwargs):
        return original([sys.executable,'-c','import time;time.sleep(10)'],**kwargs)
    monkeypatch.setattr(m.subprocess,'Popen',popen)
    with pytest.raises(gate.GateStop,match='GET_FAILED'): m._bounded_get('test',200,timeout=.2)


@pytest.mark.parametrize('items',[[('a//',b''),('a/x',b'x')],[('a/',b'')]])
def test_noncanonical_or_empty_archive(observed,items):
    store,source,api,_=observed
    api.update_zip(make_zip(items)); p,port=new_artifact(store,source,api)
    with pytest.raises(CapabilityHostPortError): CapabilityHostBridge(store).dispatch_once(p,port)


def test_explicit_directory_allowed(observed):
    store,source,api,_=observed
    api.update_zip(make_zip([('a/',b''),('a/report.json',b'{}')]))
    p,port=new_artifact(store,source,api)
    result=CapabilityHostBridge(store).dispatch_once(p,port)
    assert [x['path'] for x in result.outcome.observation['members']]==['a/report.json']


def test_wrong_store_and_invalid_budget(observed,tmp_path):
    store,source,api,_=observed
    p,port=new_artifact(store,source,api)
    with pytest.raises(gate.GateStop,match='STORE_CHANGED'):
        m.GitHubArtifactEvidencePort(store=SqliteWorkStore(tmp_path/'other.sqlite'),scope=port.scope,api=api)
    for kwargs in ({'max_archive_bytes':m.MAX_ARCHIVE_BYTES+1},{'max_members':0},{'artifact_name':'../other'},{'run_attempt':2}):
        with pytest.raises(gate.GateStop): replace(port.scope,**kwargs)
    assert not api.calls

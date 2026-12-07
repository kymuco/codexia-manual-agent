import copy
from pathlib import Path
import pytest
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87e_regime_workflow_v1 as w
from tools import dw87e_workflow_deployment_v1 as d

HEAD='e'*40

def getter(*,deployed=False,change=None):
    root=d.base_path(); p=d.plan(); original=[dict(path='README.md',type='blob',mode='100644',sha='1'*40)]
    added=[dict(path=f['path'],type='blob',mode='100644',sha=f['git_blob']) for f in p['files']]
    head=HEAD if deployed else c.MAIN
    result={root:dict(id=w.REPO_ID,full_name=w.REPO,archived=False,default_branch='main'),'user':dict(login=w.ACTOR),root+'/git/ref/heads/main':dict(ref='refs/heads/main',object=dict(type='commit',sha=head)),root+'/git/trees/'+c.MAIN+'?recursive=1':dict(truncated=False,tree=original),root+'/git/trees/'+HEAD+'?recursive=1':dict(truncated=False,tree=original+added),root+'/compare/'+c.MAIN+'...'+HEAD:dict(status='ahead',merge_base_commit=dict(sha=c.MAIN)),root+'/actions/workflows/ar-diag-01.yml':dict(id=123,path=w.WORKFLOW,state='active')}
    if change: change(result,root)
    return lambda path: copy.deepcopy(result[path])

def test_deploy_plan_exact():
    p=d.plan(); assert len(p['files'])==4 and p['workflow_sha256']==d.WORKFLOW_SHA
    assert p['max_draft_prs']==1 and not p['merge'] and not p['execution_authorized']
    text=d.files()[w.WORKFLOW].decode(); assert 'workflow_dispatch:' in text and 'pull_request:' not in text and 'timeout-minutes: 30' in text
    for name,h in d.HELPER_HASHES.items(): assert h+'  infra/'+w.HELPER_ROOT+'/'+name in text

def test_preflight():
    r=d.preflight(getter()); assert r['plan_sha256']==c.digest(r['plan']) and r['github_writes']==0

def test_postflight():
    r=d.postflight(getter(deployed=True)); assert r['profile']['head_sha']==HEAD and r['profile']['workflow_id']==123 and r['profile']['max_compute_minutes']==60
    assert not r['profile']['execution_authorized'] and r['profile_sha256']==c.digest(r['profile'])

@pytest.mark.parametrize('change',[lambda x,r:x['user'].update(login='other'),lambda x,r:x[r+'/git/ref/heads/main']['object'].update(sha=HEAD),lambda x,r:x[r+'/git/trees/'+c.MAIN+'?recursive=1'].update(truncated=True),lambda x,r:x[r+'/git/trees/'+c.MAIN+'?recursive=1']['tree'].append(dict(path=w.WORKFLOW,type='blob',mode='100644',sha='2'*40))])
def test_preflight_fail(change):
    with pytest.raises(c.ContractError): d.preflight(getter(change=change))

@pytest.mark.parametrize('change',[lambda x,r:x[r+'/git/trees/'+HEAD+'?recursive=1']['tree'].pop(),lambda x,r:x[r+'/git/trees/'+HEAD+'?recursive=1']['tree'].append(dict(path='unexpected.py',type='blob',mode='100644',sha='2'*40)),lambda x,r:x[r+'/compare/'+c.MAIN+'...'+HEAD].update(status='diverged'),lambda x,r:x[r+'/actions/workflows/ar-diag-01.yml'].update(state='disabled_manually')])
def test_postflight_fail(change):
    with pytest.raises(c.ContractError): d.postflight(getter(deployed=True,change=change))

def test_publish_confirmation_required(tmp_path,monkeypatch):
    monkeypatch.setattr(d,'preflight',lambda: d.preflight_mock)
    monkeypatch.setattr(d,'preflight_mock',dict(plan_sha256='b'*64),raising=False)
    path=tmp_path/'new'
    with pytest.raises(c.ContractError,match='DEPLOYMENT_CONFIRMATION_REQUIRED'): d.publish(path,approval='no')
    assert not path.exists()

"""Offline, real Gen2, simulated two-draft GitHub effects. No network."""
import copy, time
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore,WorkState
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield
from tools import dw92b_adaptive_ports_v1 as e,dw92b_adaptive_pack_v1 as p,dw92b_adaptive_host_v1 as h,dw89_program_v1 as j,dw84_host_composition_v1 as composed
from test_dw92b_execution import Api,xp
from test_dw92b_preparation import Transport,finish

class TwoDraftApi:
    def __init__(self,mode='repair'):
        self.first=Api('failed-ci' if mode in ('repair','both-fail','duplicate','infra') else mode)
        self.second=Api('failed-ci' if mode=='both-fail' else 'normal');self.second.new_head='9'*40;self.second.new_tree='8'*40
        self.current=self.first;self.mode=mode;self.calls=[];self.writes=[];self.on_write=lambda n:None
    @property
    def git(self):return self.first.git
    @property
    def basis(self):return self.first.basis
    def __call__(self,method,path,body=None):
        self.calls.append((method,path,copy.deepcopy(body)))
        if method=='POST':
            self.writes.append((path,copy.deepcopy(body)));self.on_write(len(self.writes))
        api=self.current
        # Independent draft IDs and run IDs. Preserve first instance as history.
        mapped=path.replace('/pulls/8','/pulls/7').replace('/actions/runs/34/jobs','/actions/runs/33/jobs') if api is self.second else path
        out=api(method,mapped,body)
        if api is self.second:
            if path.endswith('/pulls') or path.endswith('/pulls/8'):out=dict(out,number=8)
            if '/runs?' in path:
                for row in out['workflow_runs']:row['id']=34
            if path.endswith('/actions/runs/34/jobs?per_page=100'):
                for row in out['jobs']:row['run_id']=34
        if '/jobs?' in path and api.mode=='failed-ci' and self.mode!='infra':
            for row in out['jobs']:
                row['conclusion']='failure';row['steps'][0]['conclusion']='failure'
            if api is self.first:self.current=self.second
        return out

def make(tmp,mode='repair',**kw):
    api=TwoDraftApi(mode);profile=p.Profile.create('Correct square and verify CI.',api.basis,xp(),repair_steps=(('test (3.11)','Tests'),));s=SqliteWorkStore(tmp/'work.sqlite');v=p.Provider(profile)
    wid=composed.ComposedWorkHost(store=s,selector=v.selector,plugin_service=v).start(objective=profile.objective,source_id='adaptive')['work']['work_id'];t=Transport('normal' if mode=='duplicate' else 'continue' if mode in ('repair','both-fail') else 'normal')
    scope=dict(mode='fixture-transport',anchors=copy.deepcopy(t.anchors),transport={},reasoning_effort='medium');now=int(time.time());cfg=h.config_for(s,v,wid,scope,'fixture-api',budget=j.Budget(16,7,7,2,4),created=now,expires=now+1800)
    return h.Host.admit_native(s,v,wid,cfg,approved_digest=j.digest(cfg),scope=scope,effect_mode='fixture-api',api=api,transport=t,latest=t.latest,sleep=lambda _:None,**kw),t,api

def reopen(host,t,api,**kw):
    return h.Host(SqliteWorkStore(host.store.path),p.Provider(p.Profile.restore(host.provider.profile.manifest)),host.wid,j.Journal(host.journal.path,host.journal.config),scope=host.scope,effect_mode='fixture-api',api=api,transport=t,latest=t.latest,sleep=lambda _:None,**kw)

def test_adaptive_two_drafts_same_work(tmp_path):
    host,t,api=make(tmp_path);assert finish(host)['reason']=='yielded';ev=host.store.events(host.wid)
    assert host.store.snapshot(host.wid).state is WorkState.COMPLETED and project_work_completion(ev)
    caps=project_capability_needs(ev);assert [n.need.binding for n in caps]==[p.ACTION,p.PUBLISH,p.CI,p.ACTION,p.PUBLISH,p.CI,p.SEAL]
    pubs=[n.outcome.observation for n in caps if n.need.binding==p.PUBLISH];assert [x['pr'] for x in pubs]==[7,8]
    assert [x['branch'] for x in pubs]==[e.branch_for(e.slot_for(host.wid,r)) for r in (0,1)]
    assert api.first.pr['draft'] and api.second.pr['draft'] and api.first.refs['main']==api.git.commit==api.second.refs['main']
    assert len(api.writes)==10 and len(t.calls)==6 and all(g.work_id==host.wid for g,_ in t.calls)
    assert t.calls[2][1]['feedback']=='VERIFIED_REQUIRED_CI_FAILURE' and any('failure' in j.canonical(x) for x in t.calls[2][1]['trace'])
    assert host.journal.usage()==dict(sends=6,dispatches=7,steps=7,cycles=2,repairs=0)
    assert host.journal.events()[-1]['kind']=='stop'
    before=len(api.calls);assert finish(reopen(host,t,api))['reason']=='yielded' and len(api.calls)==before

@pytest.mark.parametrize('mode,writes',[('pending',5),('infra',5),('duplicate',5),('both-fail',10)])
def test_adaptive_attention(tmp_path,mode,writes):
    host,t,api=make(tmp_path,mode);assert finish(host)['reason']=='yielded';ev=host.store.events(host.wid)
    assert not project_work_completion(ev) and len(api.writes)==writes
    assert project_durable_work_yield(host.wid,store=host.store).kind.value=='attention' and host.journal.events()[-1]['kind']=='stop'

def test_recovery_after_failed_ci(tmp_path):
    count=[]
    def crash(kind):
        count.append(kind)
        if len(count)==3:raise RuntimeError('saved CI receipt')
    host,t,api=make(tmp_path,after_receipt=crash)
    with pytest.raises(Exception):finish(host)
    assert len(api.writes)==5
    host=reopen(host,t,api);before=len(api.calls);assert host.recover() and len(api.calls)==before
    assert finish(host)['reason']=='yielded' and len(api.writes)==10 and project_work_completion(host.store.events(host.wid))

def test_unknown_second_publication(tmp_path):
    host,t,api=make(tmp_path);api.second.mode='unknown'
    with pytest.raises(Exception):finish(host)
    assert len(api.writes)==6 and not project_work_completion(host.store.events(host.wid))
    api.second.mode='normal';host=reopen(host,t,api)
    with pytest.raises(j.Blocked,match='RECOVERY_RECEIPT_MISSING_OR_CHANGED'):finish(host)
    assert len(api.writes)==6

@pytest.mark.parametrize('slot',['main','00000000-0000-0000-0000-000000000000-r3','00000000-0000-0000-0000-000000000000','x-r1'])
def test_slot_denied(slot):
    with pytest.raises(j.Blocked):e.branch_for(slot)

def test_repair_requires_explicit_test_step():
    from test_dw92b_execution import publish
    api=Api('failed-ci');wid,port,pub,_=publish(api);ci=port.observe(wid,pub,guard=lambda:None)
    ci['jobs'][0]['conclusion']='failure';ci['jobs'][0]['steps'][0]['conclusion']='failure'
    assert e.repairable(xp(),pub,ci,(('test (3.11)','Tests'),))
    assert not e.repairable(xp(),pub,ci,())
    ci['jobs'][0]['steps'][0]['conclusion']='skipped';assert not e.repairable(xp(),pub,ci,(('test (3.11)','Tests'),))
    with pytest.raises(j.Blocked,match='ADAPTIVE_REPAIR_STEPS'):
        p.Profile.create('Correct square.',api.basis,xp(),repair_steps=(('test (3.11)','Unknown'),))


def test_adaptive_post_scope():
    from types import SimpleNamespace
    from uuid import uuid4
    calls=[]
    def run(argv,**kw):calls.append(argv);return SimpleNamespace(returncode=0,stdout='{}')
    api=e.GhApi('example/project',run=run);wid=str(uuid4());slot=e.slot_for(wid,1);branch=e.branch_for(slot)
    api('POST','repos/example/project/git/refs',dict(ref='refs/heads/'+branch,sha='a'*40))
    api('GET','repos/example/project/git/matching-refs/heads/'+branch)
    for ref in ('main','codexia/dw92b-adaptive/'+wid+'-r3','codexia/dw92b/'+wid):
        with pytest.raises(j.Blocked):api('POST','repos/example/project/git/refs',dict(ref='refs/heads/'+ref,sha='a'*40))
    with pytest.raises(j.Blocked):api('PATCH','repos/example/project/git/refs/heads/'+branch,dict(sha='a'*40))
    assert len(calls)==2

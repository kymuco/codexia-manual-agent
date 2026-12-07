"""Offline exact-profile tests. No GitHub or model calls."""
import base64,json,hashlib,time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import pytest
from tools import dw87d_smoke_profile_v1 as s, dw87d_live_smoke_effects_v1 as e, dw87d_live_mixed_runtime_v1 as m, dw87d_live_smoke_evidence_v1 as bridge
from tools import dw87b_program_cognition_host_v1 as c, dw87b_program_conversation_v1 as v, dw87b_program_continuation_v1 as cont, dw87b_program_progression_v1 as prog, dw86_research_synthesis_v1 as syn, dw84_unified_research_v1 as u
from codexia_manual_agent.work_core import SqliteWorkStore,Work,WorkIngressBinding
from codexia_manual_agent.delegation_core import Delegation,DelegationAdmission
from codexia_manual_agent.workflow_core import WorkflowAdmission,WorkflowRun
from codexia_manual_agent.pack_core import PackAdmission,PackWorkflowBinding
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
import test_dw6_github_pr_gate_v1 as gate_fixture
import test_dw83b_github_publication as pub_fixture
import test_dw83b_github_repair as repair_fixture
from test_dw83c_run_observation import Api as ObservationApi
from test_dw83c_artifact_evidence import ArtifactApi,make_zip

YAML=(Path(__file__).parent/'fixtures/dw87d_live/workflow.txt').read_bytes()
SRC='b'*40

def report(mode,source=SRC,rid=1,offset=0):
    xs=list(range(-10,-3)) if mode=='negative' else list(range(4,11)); expected=[x*x+x for x in xs]; ys=[x+offset for x in expected]
    return dict(schema='codexia.dw854.predictor.v1',source_sha=source,run_id=rid,run_attempt=1,mode=mode,inputs=xs,predicted=ys,expected=expected,absolute_errors=[abs(offset)]*7,mae=float(abs(offset)))

def row(choice,rid=1,offset=0,source=SRC):
    raw=c.canonical(report(s.MODES[choice],source,rid,offset))
    return dict(choice=choice,source_sha=source,workflow_head_sha=s.BASE,workflow_sha256=s.WORKFLOW_SHA,run_id=rid,run_attempt=1,report_json_text=raw,report_sha256=c.sha(raw))

class Remote:
    def __init__(self): self.calls=[]; self.change=None; self.head_reads=0
    def call(self,method,endpoint,body=None):
        assert method=='GET' and body is None; self.calls.append(endpoint); root='repos/'+s.REPO
        if endpoint=='user': return {'login':'other' if self.change=='actor' else s.ACTOR}
        if endpoint==root: return dict(id=s.REPO_ID,full_name=s.REPO,archived=self.change=='archived',default_branch='main')
        if endpoint.endswith('/git/ref/heads/main'):
            self.head_reads+=1
            return {'object':{'sha':'0'*40 if self.change=='head' or self.change=='drift' and self.head_reads==2 else s.BASE}}
        if endpoint==root+'/actions/workflows/'+str(s.WORKFLOW_ID): return dict(id=s.WORKFLOW_ID,path=s.WORKFLOW_PATH,state='disabled_manually' if self.change=='workflow' else 'active')
        if endpoint==root+'/contents/'+s.WORKFLOW_PATH+'?ref='+s.BASE: return dict(type='file',path=s.WORKFLOW_PATH,encoding='base64',sha=s.WORKFLOW_BLOB,content=base64.b64encode(YAML+(b'changed' if self.change=='bytes' else b'')).decode())
        raise AssertionError(endpoint)

def test_preflight_exact_workflow():
    a=Remote(); out=s.remote_preflight(a); assert len(a.calls)==6 and out['pack_digest']==s.provider().pack.binding_digest and out['github_writes']==0
    assert hashlib.sha256(YAML).hexdigest()==s.WORKFLOW_SHA and hashlib.sha1(b'blob '+str(len(YAML)).encode()+b'\0'+YAML).hexdigest()==s.WORKFLOW_BLOB

@pytest.mark.parametrize('change',['actor','archived','head','drift','workflow','bytes'])
def test_preflight_fail_closed(change):
    a=Remote(); a.change=change
    with pytest.raises(e.ProgramStop): s.remote_preflight(a)

def test_real_schema_and_catalog():
    # Order is immaterial; both modes are bound to their actual candidate index.
    v=s.validate_pair([row(1,2,offset=2),row(0,1)]); z=s.comparison_catalog(v)
    assert v['negative']['exact_match'] and v['positive']['mae']==2
    assert z['smoke/positive/mae/negative']['mean_direction']=='higher'
    assert z['smoke/negative/mae/zero-target']['mean_direction']=='equal'

@pytest.mark.parametrize('field,value',[('mode','positive'),('run_id',2),('run_attempt',True),('inputs',[0]*7),('predicted',[False]*7),('expected',[0]*7),('absolute_errors',[1]*7),('mae',False),('mae',1),('source_sha','c'*40),('schema','fixture')])
def test_invalid_report(field,value):
    r=report('negative'); r[field]=value
    with pytest.raises(e.ProgramStop): s.validate_report(c.canonical(r),source_sha=SRC,run_id=1,run_attempt=1,mode='negative')

@pytest.mark.parametrize('kind',['duplicate_mode','source','run','workflow','hash','duplicate_key'])
def test_invalid_pair(kind):
    a,b=row(0),row(1,2)
    if kind=='duplicate_mode': b=row(0,2)
    if kind=='source': b=row(1,2,source='c'*40)
    if kind=='run': b=row(1,1)
    if kind=='workflow': b['workflow_sha256']='0'*64
    if kind=='hash': b['report_sha256']='0'*64
    if kind=='duplicate_key':
        b['report_json_text']=b['report_json_text'][:-1]+',"mae":0}'
        b['report_sha256']=c.sha(b['report_json_text'])
    with pytest.raises(e.ProgramStop): s.validate_pair([a,b])


def test_profile_no_repository_widening():
    p=s.provider(); assert p.scope.paths==(s.PATH,) and p.deployment_mode==u.SAME_REF
    q=u.UnifiedProvider(replace(p.scope,paths=('experiments/dw854/other.py',)),p.probe,role_format=p.role_format,deployment_mode=p.deployment_mode)
    with pytest.raises(e.ProgramStop,match='PROVIDER_CHANGED'): s.check_provider(q)


@pytest.fixture
def live(tmp_path,monkeypatch):
    # Fake API classes retain native publication, observation and repair logic.
    for mod in (gate_fixture,pub_fixture,repair_fixture):
        monkeypatch.setattr(mod,'REPO',s.REPO); monkeypatch.setattr(mod,'BASE',s.BASE)
    monkeypatch.setattr(repair_fixture,'HEAD',pub_fixture.HEAD)
    store=SqliteWorkStore(tmp_path/'work.sqlite3'); root=Work.create(objective='Live smoke scope offline test',ingress=WorkIngressBinding.create(source_namespace='standalone.api',source_id='test-live-smoke',payload_digest=c.sha('test'))); store.create(root)
    def child(parent,objective):
        d=Delegation.create(parent=store.snapshot(parent),child_objective=objective); DelegationAdmission(store).admit(d); return d.child_work
    cp=child(root.work_id,'pre'); ep=child(root.work_id,'effect'); post=child(root.work_id,'post'); w=child(ep.work_id,'Implement only experiments/dw854/predictor.py to return x*x+x. Evaluate negative and positive modes. No merge.')
    p=s.provider(); wr=WorkflowAdmission(store).admit_start(WorkflowRun.create(snapshot=store.snapshot(w.work_id),binding=p.binding)); PackAdmission(store).admit_workflow_binding(PackWorkflowBinding.create(workflow=wr,snapshot=store.snapshot(w.work_id),pack=p.pack))
    expires=int(time.time())+1800
    g=u.UnifiedGrant.for_work(store,w.work_id,p,worker_conversation=str(uuid4()),worker_parent=str(uuid4()),controller_conversation=str(uuid4()),controller_parent=str(uuid4()),max_observations=s.OBS,expires_unix=expires)
    eff=e.EffectEnvelope(ep.work_id,ep.work_digest,str(store.path.resolve()),p.pack.binding_digest,expires,1,2,8,s.OBS,2,1,1,(g,),c.sha('test only'))
    material=dict(source={'grant_revoked':True,'test_only':True},evidence_sha256=c.sha('pre'),validator_id='synthetic',comparisons={'test':{'mean_direction':'equal'}},required_ids=['test'],expected_assessment='mixed',limitations=['fixture'],aggregation='test',protocol={})
    base=syn.SynthesisScope(c.canonical(material)); plan=cont.Plan(cont.evidence_digest(base),'pre',(prog.Stage('pre'),)); pr=cont.Provider(base,plan,'pre')
    chats=lambda: (str(uuid4()),str(uuid4()))
    slots=(c.ChildSlot('pre','Review synthetic preflight',pr.pack.binding_digest,pr.binding.binding_digest,tuple(c.TurnSlot(b.binding_digest,*chats()) for b in pr.roles)),)
    cog=c.CognitionProgram(cp.work_id,cp.work_digest,str(store.path.resolve()),v.basis(plan),expires,2,slots)
    env=m.Envelope(root.work_id,root.work_digest,expires,10,cog,eff); scope=m.Scope(env,post.work_id,post.work_digest,(chats(),chats()),12)
    sends=[]; pre=[]; final=[]; published=[]; repairs=[]; runs=[]; artifacts=[]; controls=SimpleNamespace(reject=False,invalid_report=False)
    class T:
        def __init__(self,role,dest): self.role,self.dest=role,dest
        def send_once(self,grant,prompt):
            x=json.loads(json.loads(prompt)['context']); self.dest.append(x)
            if self.role==cont.WORKER or self.role==cont.CONTROLLER:
                evidence=x['evidence']; d=dict(evidence_sha256=evidence['evidence_sha256'],continuation_sha256=x['continuation_sha256'])
                if self.role==cont.WORKER: d.update(assessment=evidence['expected_assessment'],findings=[dict(comparison_id=k,mean_direction=evidence['comparisons'][k]['mean_direction']) for k in evidence['required_ids']],interpretation='Verified arithmetic only',limitations='No generalization',next_hypothesis='No further execution')
                else: d.update(worker_sha256=c.sha(x['worker_output']),decision='reject' if controls.reject and self.dest is pre else 'approve',rationale='Test review')
            elif self.role==u.p.CONTROLLER: d=dict(worker_sha256=x['worker_sha256'],decision='approve',rationale='Test review')
            elif x['schema']=='codexia.unified-research-context.v1': d=dict(choice=x['round']-1,rationale='Test both modes')
            elif x.get('phase')=='repair': d=dict(base_sha=pub_fixture.HEAD,edits=[dict(path=s.PATH,old='return x*x+x+1',new='return x*x+x')],summary='Correct bounded predictor')
            else: d=dict(base_sha=s.BASE,files=[dict(path=s.PATH,content='def predict(x):\n    return x*x+x+1\n')],rationale='Test initial failure')
            raw=c.canonical(d); return VerifiedTurn(grant.conversation_id,grant.parent_message_id,str(uuid4()),str(uuid4()),c.sha(prompt),c.sha(raw),raw,'stop')
    class Repair(repair_fixture.Remote):
        def call(self,method,endpoint,body=None,*,not_found=False):
            if 'actions/runs?' in endpoint:
                self.calls.append((method,endpoint,body,not_found)); return dict(total_count=1,workflow_runs=[dict(id=123 if self.head==pub_fixture.HEAD else 124,head_sha=self.head,event='pull_request',status='completed',conclusion='failure' if self.head==pub_fixture.HEAD else 'success',pull_requests=[dict(number=58)])])
            if 'actions/runs/124/jobs?' in endpoint:
                return dict(total_count=1,jobs=[dict(name='Python',steps=[dict(name='pytest',conclusion='success')])])
            return super().call(method,endpoint,body,not_found=not_found)
    def publish(ch):
        r=pub_fixture.Remote(u.r.gate._read_plan(Path(ch.gate_directory),ch.plan_sha256)); published.append(r); return r
    def repair(_):
        if not repairs: repairs.append(Repair(published[0].plan))
        return repairs[0]
    class Dispatch(Remote):
        def __init__(self,ch,rid):
            super().__init__(); self.ch=ch; self.rid=rid; self.posts=0
            self.run=dict(id=rid,workflow_id=s.WORKFLOW_ID,head_sha=s.BASE,head_branch='main',event='workflow_dispatch',run_attempt=1,actor={'login':s.ACTOR},repository={'full_name':s.REPO,'id':s.REPO_ID},head_repository={'full_name':s.REPO,'id':s.REPO_ID})
        def call(self,method,endpoint,body=None):
            if method=='POST':
                assert endpoint==f'repos/{s.REPO}/actions/workflows/{s.WORKFLOW_ID}/dispatches' and body==self.ch.payload and body['inputs']['source_sha']==repairs[0].head
                self.posts+=1; return {'workflow_run_id':self.rid}
            if endpoint==f'repos/{s.REPO}/actions/runs/{self.rid}': return self.run
            return super().call(method,endpoint,body)
    class Obs(ObservationApi):
        def __init__(self,run):
            super().__init__(run); self.jobs['jobs'][0].update(run_id=run['id'],head_sha=s.BASE)
        def call(self,method,endpoint,body=None):
            assert method=='GET' and body is None; self.calls.append(endpoint)
            if endpoint.endswith('/attempts/1/jobs?per_page=100'): return self.jobs
            assert endpoint==f'repos/{s.REPO}/actions/runs/{self.run["id"]}'; return self.run
    class Art(ArtifactApi):
        def __init__(self,run):
            super().__init__(run); self.run['repository']=self.run['head_repository']={'full_name':s.REPO,'id':s.REPO_ID}
            self.item.update(name=s.ARTIFACT); self.item['workflow_run'].update(id=run['id'],repository_id=s.REPO_ID,head_repository_id=s.REPO_ID,head_sha=s.BASE,head_branch='main')
        def call(self,method,endpoint,body=None):
            assert method=='GET' and body is None; self.calls.append(endpoint)
            if endpoint.endswith('/artifacts?per_page=100'): return self.listing
            assert endpoint==f'repos/{s.REPO}/actions/runs/{self.run["id"]}'; return self.run
    def dispatch(ch):
        rid=456+len(runs); remote=Dispatch(ch,rid); ob=Obs(remote.run); ar=Art(ob.run)
        value=report(json.loads(ch.inputs_json)['mode'],repairs[0].head,rid)
        if controls.invalid_report: value['mae']=1
        ar.update_zip(make_zip([('report.json',c.canonical(value).encode())])); runs.append((remote,ob)); artifacts.append(ar); return remote
    apis={u.r.pub.OPERATION:publish,u.ci.OPERATION:repair,u.r.preview.OPERATION:repair,u.r.rep.OPERATION:repair,u.d.OPERATION:dispatch,u.o.OPERATION:lambda ch:runs[ch.run_id-456][1],u.a.OPERATION:lambda ch:artifacts[ch.run_id-456]}
    ts={k:T(k,sends) for k in (u.p.WORKER,u.p.CONTROLLER)}; pres={'pre':{b.binding_digest:T(b.role_id,pre) for b in pr.roles}}; posts={b.binding_digest:T(b.role_id,final) for b in pr.roles}
    def runtime(): return m.Runtime(store,scope,plan=plan,base=base,provider=p,pre_transports=pres,effect_transports=ts,apis=apis,post_transports=posts)
    return SimpleNamespace(runtime=runtime,scope=scope,store=store,p=p,g=g,pre=pre,final=final,sends=sends,runs=runs,repairs=repairs,controls=controls)


def test_live_profile_reject_no_effect(live):
    live.controls.reject=True; r=live.runtime(); r.admit(live.scope.digest); out=r.run()
    assert out['reason']=='pre_not_approved_stop',out
    assert len(live.pre)==2 and not live.sends and not live.final and not live.runs


def test_live_profile_full_mixed(live):
    r=live.runtime(); r.admit(live.scope.digest); out=r.run(); assert out['reason']=='post_review_approved_stop',out.get('error') or out['results'].get('effect_reason')
    assert len(live.pre)==2 and len(live.sends)==8 and len(live.final)==2 and len(live.runs)==2
    assert [x[0].posts for x in live.runs]==[1,1] and len(live.repairs[0].writes)==1
    assert out['results']['effect_evidence']['metrics']['negative']['mae']==out['results']['effect_evidence']['metrics']['positive']['mae']==0
    assert live.final[0]['evidence']['source']['bridge']==out['results']['effect_evidence']
    assert live.final[0]['evidence']['comparisons']['smoke/positive/mae/negative']['mean_direction']=='equal'
    assert u.UnifiedAuthority(live.store,live.p,live.g).status()['revoked']
    assert live.runtime().run()==out and len(live.sends)==8

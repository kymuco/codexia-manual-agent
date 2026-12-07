"""Real reported bytes, adversarial mutations, and an actual local runtime audit."""
from pathlib import Path
from dataclasses import replace
import json
import pytest
from tools import dw86_tdnr02a_evidence_v1 as t, dw86_tdnr02a_audit_v1 as audit
from tools.dw86_research_evidence_v1 import ReportInput, EvidenceError, sha, digest, canonical

FIX=Path(__file__).parent/'fixtures'/'dw864a'
SOURCE='db28fb39458f1e847915d694b714fcb57141c128'
HASHES={'alpha-a':'7e5e3ad0256cf0c1e0411d164e1678e29cb0abe06c9b1446e37432ce22031eb3','alpha-b':'295c1f30a299d50d8c180f8e80298f538e6536b667d7628bed20fd593a35b261'}
IDS={'alpha-a':46261897373,'alpha-b':46262699390}

@pytest.fixture
def evidence():
    config=(FIX/'config.json').read_bytes()
    assert sha(config)=='61697b98204bd0d60eb4f69d0478f8d089ac686ee0bf5887103c68131eff2c1e'
    return t.TDNR02AValidator(t.TDNRScope(SOURCE,config)),tuple(ReportInput(m,IDS[m],1,HASHES[m],(FIX/(m+'.json')).read_bytes()) for m in t.MODES)


def rewrite(r,change):
    v=json.loads(r.raw); change(v); raw=canonical(v).encode(); return replace(r,raw=raw,report_sha256=sha(raw))


def test_real_reports(evidence):
    v,rs=evidence; out=v.validate(rs)
    assert out==v.validate(tuple(reversed(rs)))
    assert out['validation_sha256']==digest({k:x for k,x in out.items() if k!='validation_sha256'})
    assert out['repeated_reference_values_checked']==162 and len(out['summaries'])==144
    assert out['scientific_validity_verified'] is False and out['completion_authorized'] is False
    assert out['repeated_reference_max_abs_delta']['baseline']==pytest.approx(3.600647557888692e-12)
    def get(m,c,w,metric,ref): return next(x for x in out['summaries'] if (x['mode'],x['condition'],x['window'],x['metric'],x['reference'])==(m,c,w,metric,ref))
    for mode,expected in [('alpha-a',-23.121598144149413),('alpha-b',-37.2867623447788)]:
        x=get(mode,'target-0.8','all_windows','mae','baseline'); assert x['relative_mean_change_pct']==pytest.approx(expected) and x['lower']==9
        for c in ('clean','input-0.8'):
            for metric in ('mae','rmse'): assert get(mode,c,'all_windows',metric,'baseline')['higher']==9
    x=get('alpha-b','target-0.8','early_post','mae','ridge'); assert x['lower']==2 and x['higher']==1


@pytest.mark.parametrize('field,value',[('schema','x'),('source_sha','0'*40),('frozen_scientific_sha','0'*40),('research_frontier','0'*40),('config_sha256','0'*64),('run_id',1),('run_attempt',2),('mode','alpha-b'),('candidate_alpha',.1),('baseline_alpha',.1),('seeds',[200,201,100]),('windows',['pre','late_post','early_post']),('metric_order',['rmse','mae']),('holdout_used',True),('exploratory_only',False),('python','3.12'),('numpy','2'),('conditions',{'clean':[0,0]})])
def test_wrong_identity_or_protocol(evidence,field,value):
    v,rs=evidence
    with pytest.raises(EvidenceError): v.validate((rewrite(rs[0],lambda x:x.update({field:value})),rs[1]))


@pytest.mark.parametrize('change',[
    lambda x:x['rows'].pop(),
    lambda x:x['rows'].__setitem__(1,x['rows'][0]),
    lambda x:x['rows'][0].update(seed=True),
    lambda x:x['rows'][0].update(condition='other'),
    lambda x:x['rows'][0]['candidate'].__setitem__(0,-1),
    lambda x:x['rows'][0]['candidate'].__setitem__(0,True),
    lambda x:x['rows'][0]['candidate'].__setitem__(0,100),
    lambda x:x['rows'][0]['baseline'].__setitem__(0,0),
    lambda x:x['rows'][0]['ridge'].__setitem__(0,0),
    lambda x:x['rows'][0]['persistence'].__setitem__(0,0),
    lambda x:x['rows'][0]['candidate'].pop(),
])
def test_bad_rows(evidence,change):
    v,rs=evidence
    with pytest.raises(EvidenceError): v.validate((rewrite(rs[0],change),rs[1]))


@pytest.mark.parametrize('bad',[b'{"schema":1,"schema":2}',b'{"x":NaN}',b'\xff',b'{}{}'])
def test_malformed_report(evidence,bad):
    v,rs=evidence
    with pytest.raises(EvidenceError): v.validate((replace(rs[0],raw=bad,report_sha256=sha(bad)),rs[1]))


def test_changed_bytes_and_duplicate_runs(evidence):
    v,rs=evidence
    with pytest.raises(EvidenceError,match='REPORT_BYTES_CHANGED'): replace(rs[0],raw=rs[0].raw+b' ')
    with pytest.raises(EvidenceError,match='DISTINCT_RUNS_REQUIRED'): v.validate((rs[0],rs[0]))
    with pytest.raises(EvidenceError,match='DISTINCT_RUNS_REQUIRED'): v.validate((rs[0],replace(rs[1],run_id=rs[0].run_id)))
    with pytest.raises(EvidenceError,match='TWO_REPORTS_REQUIRED'): v.validate((rs[0],))


def test_overflow_and_zero_reference(evidence):
    v,rs=evidence
    # JSON's exponent syntax may overflow without using an explicit NaN token.
    raw=rs[0].raw.replace(b'0.0049288234371368984',b'1e999',1)
    with pytest.raises(EvidenceError): v.validate((replace(rs[0],raw=raw,report_sha256=sha(raw)),rs[1]))
    def zero(x):
        for r in x['rows']: r['baseline']=[0]*6
    out=v.validate(tuple(rewrite(r,zero) for r in rs))
    assert all(x['relative_mean_change_pct'] is None for x in out['summaries'] if x['reference']=='baseline')


import json,time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from dataclasses import replace
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.capability_core import project_capability_needs, CapabilityHostPortError
from codexia_manual_agent.artifact_core import project_artifact_refs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
from tools import dw84_unified_research_v1 as u, dw84_delegated_probe_pack_v1 as p, dw84_development_publication_v1 as dev, dw84_host_composition_v1 as h
from tools import dw83b_github_publication_v1 as pub, dw83b_github_ci_observation_v1 as ci, dw83b_github_repair_v1 as rep, dw6_github_pr_gate_v1 as gate
from tools import dw83c_workflow_dispatch_v1 as d, dw83c_run_observation_v1 as o, dw83c_artifact_evidence_v1 as a
from test_dw83b_github_publication import Remote as PublicationRemote, HEAD
import test_dw83b_github_repair as repair_fixture
from test_dw6_github_pr_gate_v1 import REPO, BASE, SRC_PATH, TEST_PATH
from test_dw83c_workflow_dispatch import FakeApi, PARAMS, REPO as PROBE_REPO, HEAD as PROBE_HEAD
from test_dw83c_run_observation import Api
from test_dw83c_artifact_evidence import ArtifactApi, make_zip

@pytest.fixture
def audit_setup(tmp_path,monkeypatch):
    from tools import dw86_tdnr02a_evidence_v1 as t, dw86_tdnr02a_audit_v1 as audit
    monkeypatch.setattr(t,"FRONTIER",BASE)
    monkeypatch.setattr(audit,"REPO",REPO)
    monkeypatch.setattr(audit,"WORKFLOW_ID",PARAMS["workflow_id"])
    monkeypatch.setattr(audit,"WORKFLOW_PATH",PARAMS["workflow_path"])
    monkeypatch.setattr(audit,"WORKFLOW_SHA",PARAMS["workflow_sha256"])
    cfg=(FIX/"config.json").read_bytes()
    separate=True
    base_branch='codexia/research-base' if separate else 'main'
    workflow_head='9'*40 if separate else BASE
    monkeypatch.setattr(repair_fixture,'HEAD',HEAD)
    scope=dev.DevelopmentScope(REPO,base_branch,BASE,(t.CONFIG_PATH,),max_observations=8)
    candidates=[dict(PARAMS,repository=REPO,ref='main',head_sha=workflow_head,inputs_json=p.canonical(dict(mode=mode,source_sha=u.SENTINEL,confirmation='APPROVE-TDNR02A-EXPLORATORY'))) for mode in ('alpha-a','alpha-b')]
    probe=p.ProbeScope(p.canonical(candidates),audit.ARTIFACT_NAME,max_observations=2)
    provider=u.UnifiedProvider(scope,probe,**(dict(role_format=u.decoder.ESCAPE,deployment_mode=u.SPLIT_MAIN) if separate else {})); store=SqliteWorkStore(tmp_path/'work.sqlite'); wid=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider).start(objective='Develop and evaluate bounded code.',source_id='unified')['work']['work_id']
    grant=u.UnifiedGrant.for_work(store,wid,provider,worker_conversation=str(uuid4()),worker_parent=str(uuid4()),controller_conversation=str(uuid4()),controller_parent=str(uuid4()),max_observations=8,expires_unix=int(time.time())+600)
    mode=SimpleNamespace(first='success',second='success',lost=False,wrong_source=False,workflow_drift=False,stop=False,choices=[0,1])
    sends=[]; prompts=[]; remotes=[]; repairs=[]; dispatches=[]; observed=[]; artifacts=[]
    class Transport:
        def __init__(self,role): self.role=role; self.ids=[]
        def send_once(self,child,prompt):
            ctx=json.loads(json.loads(prompt)['context']); prompts.append(ctx); sends.append(child); self.ids.append(str(uuid4()))
            if self.role==p.CONTROLLER: out=p.canonical(dict(worker_sha256=ctx['worker_sha256'],decision='approve',rationale='reviewed'))
            elif ctx['schema']=='codexia.unified-research-context.v1': out=p.canonical(dict(choice=None if mode.stop else mode.choices[ctx['round']-1],rationale='compare exact source'))
            elif ctx.get('phase')=='repair': out=p.canonical(dict(base_sha=HEAD,edits=[dict(path=TEST_PATH,old='return 3',new='return 4')],summary='repair'))
            else: out=p.canonical(dict(base_sha=BASE,files=[dict(path=t.CONFIG_PATH,content=cfg.decode())],rationale='bounded code'))
            return VerifiedTurn(child.conversation_id,child.parent_message_id,str(uuid4()),self.ids[-1],p.sha(prompt),p.sha(out),out,'stop')
    ts={k:Transport(k) for k in (p.WORKER,p.CONTROLLER)}
    class RepairRemote(repair_fixture.Remote):
        def call(self,method,endpoint,body=None,*,not_found=False):
            if 'actions/runs?' in endpoint:
                self.calls.append((method,endpoint,body,not_found)); return dict(total_count=1,workflow_runs=[dict(id=123 if self.head==HEAD else 124,head_sha=self.head,event='pull_request',status='completed',conclusion=mode.first if self.head==HEAD else mode.second,pull_requests=[dict(number=58)])])
            if 'actions/runs/124/jobs?' in endpoint:
                self.calls.append((method,endpoint,body,not_found)); return dict(total_count=1,jobs=[dict(name='Python',steps=[dict(name='pytest',conclusion='failure')])])
            return super().call(method,endpoint,body,not_found=not_found)
    class SplitPublication(PublicationRemote):
        def call(self,method,endpoint,body=None,*,not_found=False):
            if separate and method=='GET' and endpoint.endswith('/git/ref/heads/'+base_branch):
                self.calls.append((method,endpoint,body,not_found)); return dict(object=dict(sha=BASE))
            if separate and method=='POST' and endpoint.endswith('/pulls'):
                assert body['base']==base_branch
                result=super().call(method,endpoint,dict(body,base='main'),not_found=not_found)
                self.calls[-1]=(method,endpoint,body,not_found); return result
            result=super().call(method,endpoint,body,not_found=not_found)
            if separate and method=='GET' and '/pulls/58' in endpoint and self.pr_created: result['base']['ref']=base_branch
            return result
    def publish(child):
        remote=SplitPublication(gate._read_plan(Path(child.gate_directory),child.plan_sha256)); remotes.append(remote); return remote
    def repair_api(_):
        if not repairs: repairs.append(RepairRemote(remotes[0].plan))
        repairs[0].fail_write=mode.lost; return repairs[0]
    class Dispatch(FakeApi):
        def __init__(self,child,i):
            super().__init__(); self.child=child; self.rid=456+i; self.response={'workflow_run_id':self.rid}; self.run.update(id=self.rid,head_sha=workflow_head,head_branch='main',repository={'full_name':REPO},head_repository={'full_name':REPO})
        def call(self,method,endpoint,body=None):
            if method=='POST':
                assert body==dict(ref='main',inputs=json.loads(self.child.inputs_json)); assert body['inputs']['source_sha']==repairs[0].head
                return super().call(method,endpoint.replace(REPO,PROBE_REPO),{'ref':'smoke-base','inputs':{'mode':'probe'}})
            if endpoint==f'repos/{REPO}': return dict(full_name=REPO,archived=False)
            if endpoint.endswith('/git/ref/heads/main'): return dict(object={'sha':'0'*40 if mode.workflow_drift else workflow_head})
            return super().call(method,endpoint.replace(REPO,PROBE_REPO).replace(workflow_head,PROBE_HEAD).replace('/runs/'+str(self.rid),'/runs/456'),body)
    class Obs(Api):
        def __init__(self,run): super().__init__(run); self.jobs['jobs'][0].update(run_id=run['id'],head_sha=workflow_head,name='evaluate')
        def call(self,method,endpoint,body=None): return super().call(method,endpoint.replace(REPO,PROBE_REPO).replace('/runs/'+str(self.run['id']),'/runs/456'))
    class Art(ArtifactApi):
        def __init__(self,run):
            super().__init__(run); self.run['repository']['full_name']=REPO; self.run['head_repository']['full_name']=REPO
        def call(self,method,endpoint,body=None): return super().call(method,endpoint.replace(REPO,PROBE_REPO).replace('/runs/'+str(self.run['id']),'/runs/456'))
    def dispatch(child):
        remote=Dispatch(child,len(dispatches)); dispatches.append(remote)
        obs=Obs(remote.run); observed.append(obs); art=Art(obs.run)
        art.item['workflow_run'].update(id=remote.rid,head_sha=workflow_head,head_branch='main')
        art.item.update(id=987+len(dispatches),name=audit.ARTIFACT_NAME)
        def download(artifact_id,limit):
            assert artifact_id==art.item['id'] and limit==len(art.raw)
            art.calls.append(('download',artifact_id,limit)); return art.raw
        art.download=download
        name=json.loads(child.inputs_json)['mode']; data=json.loads((FIX/(name+'.json')).read_bytes())
        data.update(source_sha=repairs[0].head,research_frontier=BASE,run_id=remote.rid)
        art.update_zip(make_zip([('report.json',p.canonical(data).encode())])); artifacts.append(art); return remote
    apis={pub.OPERATION:publish,ci.OPERATION:repair_api,u.r.preview.OPERATION:repair_api,rep.OPERATION:repair_api,d.OPERATION:dispatch,o.OPERATION:lambda child:observed[child.run_id-456],a.OPERATION:lambda child:artifacts[child.run_id-456]}
    def admit(gr=grant): return u.UnifiedAuthority.admit(store,provider,gr,approved_digest=gr.digest)
    def drive(auth): return u.UnifiedDriver(auth,transports=ts,apis=apis).drive(max_steps=64)
    return SimpleNamespace(scope=scope,probe=probe,provider=provider,store=store,wid=wid,grant=grant,mode=mode,sends=sends,prompts=prompts,ts=ts,remotes=remotes,repairs=repairs,dispatches=dispatches,artifacts=artifacts,admit=admit,drive=drive)


def test_full_source_audit(audit_setup):
    from tools.dw86_tdnr02a_audit_v1 import audit_authority, ReadOnlyStore
    from test_dw85_receipt_recovery import counts
    s=audit_setup; auth=s.admit(); assert s.drive(auth)['reason']=='quiescent'
    with pytest.raises(EvidenceError,match='SOURCE_GRANT_NOT_REVOKED'): audit_authority(auth)
    auth.revoke(); ro=ReadOnlyStore(s.store.path,existing=True); reopened=u.UnifiedAuthority(ro,s.provider,s.grant)
    before=counts(s); events=s.store.events(s.wid); status=auth.status()
    result=audit_authority(reopened)
    assert result==audit_authority(reopened) and result['source']['revision']==len(events)
    assert result['source']['grant_revoked'] and len(result['lineage'])==2 and not result['completion_authorized']
    assert counts(s)==before and s.store.events(s.wid)==events and auth.status()==status
    archive=next(s.store.path.parent.glob('work.sqlite.github-artifact-evidence-v1/*.zip')); archive.write_bytes(b'bad')
    with pytest.raises(Exception,match='ARTIFACT_BYTES_MISMATCH'): audit_authority(reopened)
    assert counts(s)==before and s.store.events(s.wid)==events and auth.status()==status

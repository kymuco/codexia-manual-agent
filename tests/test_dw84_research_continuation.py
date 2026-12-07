import json,time
from dataclasses import replace
from types import SimpleNamespace
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.role_core import project_role_runs
from codexia_manual_agent.capability_core import project_capability_needs, CapabilityHostPortError
from codexia_manual_agent.artifact_core import project_artifact_refs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn, SingleTurnCognitionAuthority
from tools import dw84_research_continuation_v1 as m, dw84_delegated_probe_pack_v1 as p, dw84_host_composition_v1 as h, dw84_goal_authority_v1 as g
from tools import dw83c_workflow_dispatch_v1 as d, dw83c_run_observation_v1 as o, dw83c_artifact_evidence_v1 as a
from test_dw83c_workflow_dispatch import FakeApi, PARAMS, REPO
from test_dw83c_run_observation import Api
from test_dw83c_artifact_evidence import ArtifactApi, make_zip

@pytest.fixture
def setup(tmp_path):
    # Exact second candidate has a different input and distinct remote run ID.
    candidates=[PARAMS,{**PARAMS,'inputs_json':'{"mode":"followup"}'}]
    provider=m.ResearchProvider(p.ProbeScope(p.canonical(candidates),'result',max_observations=4))
    store=SqliteWorkStore(tmp_path/'work.sqlite')
    wid=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider).start(objective='Compare two fixed probes without presuming the result.',source_id='research')['work']['work_id']
    grant=m.ResearchGrant.for_work(store,wid,provider,worker_conversation='worker-chat',worker_parent='worker-seed',controller_conversation='controller-chat',controller_parent='controller-seed',max_observations=4,expires_unix=int(time.time())+600)
    auth=m.ResearchAuthority.admit(store,provider,grant,approved_digest=grant.digest)
    class FollowupApi(FakeApi):
        def __init__(self):
            super().__init__(); self.response={'workflow_run_id':457}; self.run['id']=457
        def call(self,method,endpoint,body=None):
            if method=='POST':
                assert body=={'ref':'smoke-base','inputs':{'mode':'followup'}}
                body={'ref':'smoke-base','inputs':{'mode':'probe'}}
            return super().call(method,endpoint.replace('/runs/457','/runs/456'),body)
    class FollowupObservation(Api):
        def call(self,method,endpoint,body=None): return super().call(method,endpoint.replace('/runs/457','/runs/456'),body)
    class FollowupArtifact(ArtifactApi):
        def call(self,method,endpoint,body=None): return super().call(method,endpoint.replace('/runs/457','/runs/456'),body)
    remotes=[FakeApi(),FollowupApi()]; obs=[Api(remotes[0].run),FollowupObservation(remotes[1].run)]; obs[1].jobs['jobs'][0]['run_id']=457
    arts=[ArtifactApi(obs[0].run),FollowupArtifact(obs[1].run)]; arts[1].item['workflow_run']['id']=457
    for i,art in enumerate(arts): art.update_zip(make_zip([('report.json',json.dumps({'measured':17+i,'run_id':456+i}).encode())]))
    sends=[]; prompts=[]; choices=[0,1]; reject=[False,False]
    class Transport:
        def __init__(self,role): self.role=role
        def send_once(self,child,prompt):
            i=sum(x.role_id==self.role for x in sends); sends.append(child)
            ctx=json.loads(json.loads(prompt)['context']); prompts.append(ctx)
            if self.role==p.WORKER: out=p.canonical(dict(choice=choices[i],rationale='Inspect evidence then choose.'))
            else: out=p.canonical(dict(worker_sha256=ctx['worker_sha256'],decision='reject' if reject[i] else 'approve',rationale='Review exact proposal.'))
            return VerifiedTurn(child.conversation_id,child.parent_message_id,f'{self.role}-user-{i}',f'{self.role}-assistant-{i}',p.sha(prompt),p.sha(out),out,'stop')
    transports={k:Transport(k) for k in (p.WORKER,p.CONTROLLER)}
    apis={d.OPERATION:lambda child:remotes[json.loads(child.inputs_json)['mode']=='followup'],o.OPERATION:lambda child:obs[child.run_id==457],a.OPERATION:lambda child:arts[child.run_id==457]}
    def drive(authority=auth,steps=64): return m.ResearchDriver(authority,transports=transports,apis=apis).drive(max_steps=steps)
    return SimpleNamespace(store=store,provider=provider,wid=wid,grant=grant,auth=auth,remotes=remotes,obs=obs,arts=arts,sends=sends,prompts=prompts,choices=choices,reject=reject,drive=drive)

def test_two_rounds_one_grant(setup):
    s=setup; out=s.drive(); assert out['reason']=='quiescent'
    assert [x.posts for x in s.remotes]==[1,1] and len(s.sends)==4
    assert [x.parent_message_id for x in s.sends]==['worker-seed','controller-seed',f'{p.WORKER}-assistant-0',f'{p.CONTROLLER}-assistant-0']
    data=[x['data'] for x in s.prompts[2]['observations'] if x['operation']==m.report.OPERATION]
    assert len(data)==1 and json.loads(data[0]['report_json_text'])=={'measured':17,'run_id':456} and not data[0]['scientific_validity_verified']
    assert s.prompts[2]['used_choices']==[0] and s.prompts[2]['round']==2
    ev=s.store.events(s.wid); assert len(project_artifact_refs(ev))==2 and len(project_capability_needs(ev))==8 and project_work_completion(ev) is None
    assert [r['kind'] for r in s.auth.status()['reservations']]==['worker','controller','dispatch','observe','artifact','report']*2
    assert s.drive(m.ResearchAuthority(SqliteWorkStore(s.store.path),s.provider,s.grant))['reason']=='quiescent'
    assert s.store.events(s.wid)==ev and [x.posts for x in s.remotes]==[1,1] and len(s.sends)==4

def test_second_choice_can_stop(setup):
    s=setup; s.choices[1]=None; assert s.drive()['reason']=='quiescent'; assert len(s.sends)==3 and [x.posts for x in s.remotes]==[1,0]

def test_same_candidate_denied(setup):
    s=setup; s.choices[1]=0
    with pytest.raises(p.PackStop,match='ALREADY_USED'): s.drive()
    assert [x.posts for x in s.remotes]==[1,0] and len(s.sends)==3

def test_second_review_rejects(setup):
    s=setup; s.reject[1]=True; assert s.drive()['reason']=='quiescent'; assert [x.posts for x in s.remotes]==[1,0] and len(s.sends)==4

def test_terminal_failure_can_inform_distinct_experiment(setup):
    s=setup; s.obs[0].run['conclusion']='failure'; s.obs[0].jobs['jobs'][0]['conclusion']='failure'
    assert s.drive()['reason']=='quiescent'; assert not s.arts[0].calls and [x.posts for x in s.remotes]==[1,1]
    assert any(x['data'].get('run',{}).get('conclusion')=='failure' for x in s.prompts[2]['observations'])
    assert project_work_completion(s.store.events(s.wid)) is None

def test_lost_dispatch_ack_does_not_continue(setup):
    s=setup; s.remotes[0].post_error=True
    with pytest.raises(CapabilityHostPortError): s.drive()
    assert s.drive()['reason']=='recovery_required' and [x.posts for x in s.remotes]==[1,0] and len(s.sends)==2

def test_pending_run_cannot_trigger_followup(setup):
    s=setup; s.obs[0].run.update(status='queued',conclusion=None)
    assert s.drive()['reason']=='quiescent'; assert [x.posts for x in s.remotes]==[1,0] and len(s.sends)==2 and not s.arts[0].calls

@pytest.mark.parametrize('raw',[b'not-json',b'{"a":1,"a":2}',b'{"a":NaN}',b'[]',b'{"x":"'+b'a'*8192+b'"}'])
def test_bad_report_blocks_followup(setup,raw):
    s=setup; s.arts[0].update_zip(make_zip([('report.json',raw)]))
    with pytest.raises(CapabilityHostPortError): s.drive()
    assert len(s.sends)==2 and [x.posts for x in s.remotes]==[1,0] and s.drive()['reason']=='recovery_required'

def test_prior_receipt_required(setup):
    s=setup
    for _ in range(40):
        if len(project_role_runs(s.store.events(s.wid)))==3: break
        assert s.drive(steps=2)['reason']=='bound_exhausted'
    assert len(s.sends)==2 and len(project_role_runs(s.store.events(s.wid)))==3
    first=project_role_runs(s.store.events(s.wid))[0]
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(SingleTurnCognitionAuthority.ledger_path(s.store,first.request_id))) as db,db: db.execute("UPDATE single_turn SET receipt_json=NULL,receipt_digest=NULL")
    with pytest.raises(g.AuthorityStop,match='PRIOR_COGNITION_RECEIPT'): s.drive()
    assert len(s.sends)==2 and [x.posts for x in s.remotes]==[1,0]

def test_old_grant_cannot_open_new_policy(setup):
    s=setup; old=g.GoalGrant(**vars(s.grant))
    with pytest.raises(g.AuthorityStop,match='RESEARCH_GRANT_REQUIRED'): m.ResearchAuthority(s.store,s.provider,old)

def test_scope_does_not_allow_duplicate_semantic_candidate():
    with pytest.raises(p.PackStop,match='DISTINCT'): m.ResearchProvider(p.ProbeScope(p.canonical([PARAMS,{**PARAMS,'actor':'other'}]),'result'))


def test_duplicate_remote_run_id_blocks_after_ack(setup):
    s=setup; s.remotes[1].response={'workflow_run_id':456}
    with pytest.raises(CapabilityHostPortError): s.drive()
    assert [x.posts for x in s.remotes]==[1,1] and s.drive()['reason']=='recovery_required'
    assert not s.obs[1].calls and not s.arts[1].calls
    assert len([n for n in project_capability_needs(s.store.events(s.wid)) if n.need.binding==d.BINDING and n.outcome is not None])==1
    assert len(list(s.store.path.parent.glob('*.github-workflow-dispatch-v1/*.ack.json')))==2

def test_exhausted_observation_budget_blocks_second_dispatch(setup):
    s=setup; s.obs[0].run.update(status='queued',conclusion=None)
    orig=s.obs[0].call
    def call(method,endpoint,body=None):
        if len(s.obs[0].calls)==3: s.obs[0].run.update(status='completed',conclusion='success')
        return orig(method,endpoint,body)
    s.obs[0].call=call
    with pytest.raises(g.AuthorityStop,match='OBSERVATION_BUDGET_REQUIRED'): s.drive()
    assert [x.posts for x in s.remotes]==[1,0] and len(s.sends)==4

def test_mutated_provider_scope_is_not_authority(setup):
    s=setup; s.provider.scope=replace(s.provider.scope,max_observations=3)
    with pytest.raises(g.AuthorityStop,match='RESEARCH_POLICY_CHANGED'): s.drive()
    assert not s.sends and all(not x.calls for x in s.remotes)

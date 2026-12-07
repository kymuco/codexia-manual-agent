import time,json
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.capability_core import project_capability_needs, CapabilityHostPortError
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn, SingleTurnCognitionAuthority
from codexia_manual_agent.role_core import project_role_runs
from tools import dw84_development_publication_v1 as dev, dw84_delegated_probe_pack_v1 as p, dw84_goal_authority_v1 as g, dw84_host_composition_v1 as h
from tools import dw6_github_pr_gate_v1 as gate, dw83b_github_publication_v1 as pub, dw83b_github_ci_observation_v1 as ci
from test_dw83b_github_publication import Remote, HEAD
from test_dw6_github_pr_gate_v1 import REPO, BASE, SRC_PATH, TEST_PATH

@pytest.fixture
def setup(tmp_path):
    store=SqliteWorkStore(tmp_path/'work.sqlite'); scope=dev.DevelopmentScope(REPO,'main',BASE,tuple(sorted((SRC_PATH,TEST_PATH))))
    provider=dev.DevelopmentProvider(scope); wid=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider).start(objective='add a bounded benchmark test',source_id='dev-goal')['work']['work_id']
    grant=dev.DevelopmentGrant.for_work(store,wid,provider,worker_conversation=str(uuid4()),worker_parent=str(uuid4()),controller_conversation=str(uuid4()),controller_parent=str(uuid4()),max_observations=3,expires_unix=int(time.time())+600)
    text=p.canonical(dict(base_sha=BASE,files=[dict(path=TEST_PATH,content='def test_probe():\n    assert 2 + 2 == 4\n')],rationale='bounded test'))
    sends=[]; remotes=[]; reads=[]; mode=SimpleNamespace(conclusion='success',pending=0,fail=False)
    class Transport:
        def __init__(self,text): self.text=text; self.assistant=str(uuid4())
        def send_once(self,grant,prompt):
            sends.append(grant); return VerifiedTurn(grant.conversation_id,grant.parent_message_id,str(uuid4()),self.assistant,p.sha(prompt),p.sha(self.text),self.text,'stop')
    ts={p.WORKER:Transport(text),p.CONTROLLER:Transport(p.canonical(dict(worker_sha256=p.sha(text),decision='approve',rationale='reviewed')))}
    def publish(child):
        remote=Remote(gate._read_plan(__import__('pathlib').Path(child.gate_directory),child.plan_sha256)); remotes.append(remote)
        if mode.fail:
            original=remote.call
            def lost(method,endpoint,body=None,*,not_found=False):
                result=original(method,endpoint,body,not_found=not_found)
                if method=='PUT': raise gate.GateStop('SIMULATED_LOST_PUT_ACK')
                return result
            remote.call=lost
        return remote
    class Observe:
        def call(self,method,endpoint):
            assert method=='GET'; reads.append(endpoint)
            plan=remotes[0].plan
            if '/pulls/' in endpoint: return dict(number=58,state='open',draft=True,merged_at=None,head=dict(sha=HEAD,ref=plan['branch'],repo=dict(full_name=REPO)),base=dict(ref='main',repo=dict(full_name=REPO)))
            if 'actions/runs?' in endpoint:
                pending=mode.pending>0; mode.pending-=int(pending)
                return dict(total_count=1,workflow_runs=[dict(id=123,head_sha=HEAD,event='pull_request',status='in_progress' if pending else 'completed',conclusion=None if pending else mode.conclusion,pull_requests=[dict(number=58)])])
            if 'actions/runs/123/jobs?' in endpoint: return dict(total_count=1,jobs=[dict(name='Python',steps=[dict(name='pytest',conclusion='failure')])])
            raise AssertionError(endpoint)
    apis={pub.OPERATION:publish,ci.OPERATION:lambda _:Observe()}
    def admit(gr=grant): return dev.DevelopmentAuthority.admit(store,provider,gr,approved_digest=gr.digest)
    def driver(auth): return dev.DevelopmentDriver(auth,transports=ts,apis=apis)
    def update(value,decision='approve'):
        ts[p.WORKER].text=p.canonical(value); ts[p.CONTROLLER].text=p.canonical(dict(worker_sha256=p.sha(ts[p.WORKER].text),decision=decision,rationale='review'))
    return SimpleNamespace(store=store,provider=provider,scope=scope,wid=wid,grant=grant,sends=sends,remotes=remotes,reads=reads,mode=mode,ts=ts,admit=admit,driver=driver,update=update)

def test_native_publication_and_ci(setup):
    s=setup; auth=s.admit(); result=s.driver(auth).drive(max_steps=64)
    assert result['reason']=='quiescent'; assert len(s.sends)==2
    assert [r['kind'] for r in auth.status()['reservations']]==['worker','controller','plan','publish','observe']
    remote=s.remotes[0]; assert len(remote.mutations)==3; assert remote.plan['proposal_message_id']==s.ts[p.WORKER].assistant and s.ts[p.CONTROLLER].assistant in remote.plan['body']
    assert remote.plan['files'][0]['content']==json.loads(s.ts[p.WORKER].text)['files'][0]['content']
    caps=project_capability_needs(s.store.events(s.wid)); assert caps[-1].outcome.observation['ci']['status']=='CI_PASSED'; assert not caps[-1].outcome.observation['completion_authorized']
    rev=s.store.snapshot(s.wid).revision; counts=(len(remote.calls),len(s.reads),len(s.sends))
    reopened=dev.DevelopmentAuthority(SqliteWorkStore(s.store.path),s.provider,s.grant)
    assert s.driver(reopened).drive(max_steps=64)['reason']=='quiescent' and s.store.snapshot(s.wid).revision==rev
    assert counts==(len(remote.calls),len(s.reads),len(s.sends))

@pytest.mark.parametrize('bad',[dict(path='tests/benchmarks/other.py',content='x=1'),dict(path='.github/workflows/x.yml',content='x'),dict(path='../escape.py',content='x')])
def test_scope_denied(setup,bad):
    s=setup; s.update(dict(base_sha=BASE,files=[bad],rationale='bad')); auth=s.admit()
    with pytest.raises(RuntimeError): s.driver(auth).drive(max_steps=64)
    assert len(s.sends)==1 and not s.remotes

def test_controller_reject(setup):
    s=setup; s.update(json.loads(s.ts[p.WORKER].text),'reject'); assert s.driver(s.admit()).drive(max_steps=64)['reason']=='quiescent'; assert not s.remotes and len(s.sends)==2

def test_worker_stop(setup):
    s=setup; s.update(dict(base_sha=BASE,files=[],rationale='stop')); assert s.driver(s.admit()).drive(max_steps=64)['reason']=='quiescent'; assert not s.remotes and len(s.sends)==1

def test_wrong_base(setup):
    s=setup; v=json.loads(s.ts[p.WORKER].text); v['base_sha']='a'*40; s.update(v)
    with pytest.raises(RuntimeError): s.driver(s.admit()).drive(max_steps=64)
    assert not s.remotes

def test_wrong_controller_digest(setup):
    s=setup; v=json.loads(s.ts[p.CONTROLLER].text); v['worker_sha256']='0'*64; s.ts[p.CONTROLLER].text=p.canonical(v)
    with pytest.raises(RuntimeError): s.driver(s.admit()).drive(max_steps=64)
    assert not s.remotes

def test_failed_ci_retained(setup):
    s=setup; s.mode.conclusion='failure'; assert s.driver(s.admit()).drive(max_steps=64)['reason']=='quiescent'
    assert project_capability_needs(s.store.events(s.wid))[-1].outcome.observation['ci']['status']=='CI_FAILED' and len(s.remotes[0].mutations)==3

def test_pending_then_success(setup):
    s=setup; s.mode.pending=1; auth=s.admit(); assert s.driver(auth).drive(max_steps=64)['reason']=='ci_pending'; assert s.driver(auth).drive(max_steps=64)['reason']=='quiescent'
    assert [r['kind'] for r in auth.status()['reservations']].count('observe')==2 and len(s.remotes[0].mutations)==3

def test_lost_write_no_replay(setup):
    s=setup; s.mode.fail=True; auth=s.admit()
    with pytest.raises(CapabilityHostPortError): s.driver(auth).drive(max_steps=64)
    count=len(s.remotes[0].mutations); assert count>=1
    assert s.driver(dev.DevelopmentAuthority(s.store,s.provider,s.grant)).drive(max_steps=64)['reason']=='recovery_required'; assert len(s.remotes)==1 and len(s.remotes[0].mutations)==count

def test_no_new_approval(setup):
    s=setup; s.admit()
    with pytest.raises(FileExistsError): s.admit(replace(s.grant,expires_unix=s.grant.expires_unix+1))

def test_revoked(setup):
    s=setup; auth=s.admit(); auth.revoke()
    with pytest.raises(g.AuthorityStop,match='REVOKED'): s.driver(auth).drive(max_steps=64)
    assert not s.sends and not s.remotes

def test_exact_approval_required(setup):
    s=setup
    with pytest.raises(g.AuthorityStop,match='APPROVAL'): dev.DevelopmentAuthority.admit(s.store,s.provider,s.grant,approved_digest='0'*64)
    assert not dev.DevelopmentAuthority.ledger_path(s.store,s.wid).exists()

def test_lower_ci_budget(setup):
    s=setup; s.mode.pending=5; auth=s.admit(replace(s.grant,max_observations=1))
    assert s.driver(auth).drive(max_steps=64)['reason']=='ci_observation_budget_exhausted'
    revision=s.store.snapshot(s.wid).revision
    assert s.driver(auth).drive(max_steps=64)['reason']=='ci_observation_budget_exhausted' and s.store.snapshot(s.wid).revision==revision
    assert len(s.remotes[0].mutations)==3 and [r['kind'] for r in auth.status()['reservations']].count('observe')==1

def test_missing_role_receipt(setup):
    s=setup; auth=s.admit(); driver=s.driver(auth)
    # Advance only until both canonical outcomes exist, before the plan Need is submitted.
    for _ in range(10):
        if len(s.sends)>=2: break
        driver.drive(max_steps=3)
    assert len(s.sends)==2
    roles=project_role_runs(s.store.events(s.wid)); assert len(roles)==2
    # Change ledger contents, not the canonical Work.
    from contextlib import closing
    ledger=SingleTurnCognitionAuthority(SingleTurnCognitionAuthority.ledger_path(s.store,roles[0].request_id),s.store)
    with closing(ledger._connect()) as db,db: db.execute('UPDATE single_turn SET receipt_json=NULL,receipt_digest=NULL WHERE id=1')
    with pytest.raises(RuntimeError,match='ROLE_RECEIPT_CHANGED'): driver.drive(max_steps=64)
    assert not s.remotes

def test_plan_tamper_before_publish(setup):
    s=setup; auth=s.admit(); driver=s.driver(auth)
    # A one-step bound after the local plan outcome leaves a separate publication frontier.
    for _ in range(10):
        if list(auth.directory.glob('plans/*.json')): break
        driver.drive(max_steps=3)
    assert list(auth.directory.glob('plans/*.json'))
    assert not s.remotes
    plan=next(auth.directory.glob('plans/*.json')); v=json.loads(plan.read_bytes()); v['files'][0]['content']='changed'; plan.write_text(json.dumps(v))
    with pytest.raises(RuntimeError,match='PLAN_CONTENT_TAMPERED'): driver.drive(max_steps=64)
    assert not s.remotes

def test_revoke_during_preflight(setup):
    s=setup; auth=s.admit(); driver=s.driver(auth); factory=driver.apis[pub.OPERATION]
    def wrap(child):
        remote=factory(child); original=remote.call
        def call(method,endpoint,body=None,*,not_found=False):
            result=original(method,endpoint,body,not_found=not_found)
            if method=='GET': auth.revoke()
            return result
        remote.call=call; return remote
    driver.apis[pub.OPERATION]=wrap
    with pytest.raises(CapabilityHostPortError): driver.drive(max_steps=64)
    assert not s.remotes[0].mutations and auth.status()['revoked']

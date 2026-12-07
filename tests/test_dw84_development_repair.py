import time,json
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4
from pathlib import Path
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.capability_core import project_capability_needs, CapabilityHostPortError
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
from codexia_manual_agent.role_core import project_role_runs
from tools import dw84_development_repair_v1 as r, dw84_development_publication_v1 as dev, dw84_delegated_probe_pack_v1 as p, dw84_host_composition_v1 as h, dw84_goal_authority_v1 as g
from tools import dw83b_github_publication_v1 as pub, dw83b_github_ci_observation_v1 as ci, dw83b_github_repair_v1 as rep, dw6_github_pr_gate_v1 as gate
from test_dw83b_github_publication import Remote as PublicationRemote, HEAD
import test_dw83b_github_repair as repair_fixture
from test_dw6_github_pr_gate_v1 import REPO, BASE, SRC_PATH, TEST_PATH

@pytest.fixture
def setup(tmp_path,monkeypatch):
    monkeypatch.setattr(repair_fixture,'HEAD',HEAD)
    store=SqliteWorkStore(tmp_path/'work.sqlite'); scope=dev.DevelopmentScope(REPO,'main',BASE,tuple(sorted((SRC_PATH,TEST_PATH))),max_observations=4)
    provider=r.RepairProvider(scope); wid=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider).start(objective='repair bounded source code',source_id='repair-goal')['work']['work_id']
    grant=r.DevelopmentRepairGrant.for_work(store,wid,provider,worker_conversation=str(uuid4()),worker_parent=str(uuid4()),controller_conversation=str(uuid4()),controller_parent=str(uuid4()),max_observations=4,expires_unix=int(time.time())+600)
    text=p.canonical(dict(base_sha=BASE,files=[dict(path=TEST_PATH,content='def result():\n    return 3\n')],rationale='bounded code'))
    fix=p.canonical(dict(base_sha=HEAD,edits=[dict(path=TEST_PATH,old='return 3',new='return 4')],summary='fix result'))
    def approval(t,decision='approve'): return p.canonical(dict(worker_sha256=p.sha(t),decision=decision,rationale='reviewed'))
    sends=[]; remotes=[]; repair_remotes=[]; mode=SimpleNamespace(first='failure',second='success',lost=False,pending=0)
    class Transport:
        def __init__(self,texts): self.texts=texts; self.ids=[]; self.prompts=[]; self.grants=[]
        def send_once(self,grant,prompt):
            self.grants.append(grant); self.prompts.append(prompt); self.ids.append(str(uuid4())); sends.append(grant); t=self.texts[len(self.ids)-1]; return VerifiedTurn(grant.conversation_id,grant.parent_message_id,str(uuid4()),self.ids[-1],p.sha(prompt),p.sha(t),t,'stop')
    ts={p.WORKER:Transport([text,fix]),p.CONTROLLER:Transport([approval(text),approval(fix)])}
    class RepairRemote(repair_fixture.Remote):
        def call(self,method,endpoint,body=None,*,not_found=False):
            if 'actions/runs?' in endpoint:
                self.calls.append((method,endpoint,body,not_found)); pending=mode.pending>0; mode.pending-=int(pending)
                return dict(total_count=1,workflow_runs=[dict(id=123 if self.head==HEAD else 124,head_sha=self.head,event='pull_request',status='in_progress' if pending else 'completed',conclusion=None if pending else mode.first if self.head==HEAD else mode.second,pull_requests=[dict(number=58)])])
            if 'actions/runs/124/jobs?' in endpoint:
                self.calls.append((method,endpoint,body,not_found)); return dict(total_count=1,jobs=[dict(name='Python',steps=[dict(name='pytest',conclusion='failure')])])
            return super().call(method,endpoint,body,not_found=not_found)
    def publish(child):
        plan=gate._read_plan(Path(child.gate_directory),child.plan_sha256); remote=PublicationRemote(plan); remotes.append(remote); return remote
    def api(_):
        if not repair_remotes:
            assert remotes[0].pr_created; repair_remotes.append(RepairRemote(remotes[0].plan))
        repair_remotes[0].fail_write=mode.lost; return repair_remotes[0]
    def admit(gr=grant): return r.DevelopmentRepairAuthority.admit(store,provider,gr,approved_digest=gr.digest)
    def driver(auth): return r.RepairDriver(auth,transports=ts,apis={pub.OPERATION:publish,ci.OPERATION:api,r.preview.OPERATION:api,rep.OPERATION:api})
    def update(value,decision='approve'):
        ts[p.WORKER].texts[1]=p.canonical(value); ts[p.CONTROLLER].texts[1]=approval(ts[p.WORKER].texts[1],decision)
    return SimpleNamespace(store=store,provider=provider,wid=wid,grant=grant,sends=sends,remotes=remotes,repair_remotes=repair_remotes,mode=mode,ts=ts,admit=admit,driver=driver,update=update)

def caps(s): return project_capability_needs(s.store.events(s.wid))

def test_full_cycle(setup):
    s=setup; auth=s.admit(); result=s.driver(auth).drive(max_steps=64)
    assert result['reason']=='quiescent'; assert len(s.sends)==4; assert len(s.remotes)==1 and len(s.remotes[0].mutations)==3; assert len(s.repair_remotes[0].writes)==1
    assert [x['kind'] for x in auth.status()['reservations']]==['worker','controller','plan','publish','observe','worker','controller','preview','repair','observe']
    assert caps(s)[-1].outcome.observation['ci']['status']=='CI_PASSED'; assert caps(s)[-1].outcome.observation['scope']['head_sha']==repair_fixture.NEW
    assert caps(s)[2].outcome.observation['ci']['status']=='CI_FAILED'; assert not caps(s)[-1].outcome.observation['completion_authorized']
    for transport in s.ts.values(): assert transport.grants[1].parent_message_id==transport.ids[0]
    assert 'failed_steps' in s.ts[p.WORKER].prompts[1] and HEAD in s.ts[p.WORKER].prompts[1] and 'return 3' in s.ts[p.WORKER].prompts[1]
    rev=s.store.snapshot(s.wid).revision; calls=len(s.repair_remotes[0].calls); reopened=r.DevelopmentRepairAuthority(SqliteWorkStore(s.store.path),s.provider,s.grant)
    assert s.driver(reopened).drive(max_steps=64)['reason']=='quiescent'; assert s.store.snapshot(s.wid).revision==rev and len(s.repair_remotes[0].calls)==calls

def test_pass_no_repair(setup):
    s=setup; s.mode.first='success'; assert s.driver(s.admit()).drive(max_steps=64)['reason']=='quiescent'; assert len(s.sends)==2 and not s.repair_remotes[0].writes

def test_second_failure_stops(setup):
    s=setup; s.mode.second='failure'; assert s.driver(s.admit()).drive(max_steps=64)['reason']=='quiescent'; assert len(s.sends)==4 and len(s.repair_remotes[0].writes)==1 and caps(s)[-1].outcome.observation['ci']['status']=='CI_FAILED'

def test_reject(setup):
    s=setup; s.update(json.loads(s.ts[p.WORKER].texts[1]),'reject'); assert s.driver(s.admit()).drive(max_steps=64)['reason']=='quiescent'; assert len(s.sends)==4 and not s.repair_remotes[0].writes

def test_stop(setup):
    s=setup; s.update(dict(base_sha=HEAD,edits=[],summary='stop')); assert s.driver(s.admit()).drive(max_steps=64)['reason']=='quiescent'; assert len(s.sends)==3 and not s.repair_remotes[0].writes

@pytest.mark.parametrize('field,value',[('path',SRC_PATH),('old','not present'),('new','return 3')])
def test_invalid_edit(setup,field,value):
    s=setup; v=json.loads(s.ts[p.WORKER].texts[1]); v['edits'][0][field]=value; s.update(v)
    with pytest.raises(RuntimeError): s.driver(s.admit()).drive(max_steps=64)
    assert not s.repair_remotes[0].writes

def test_wrong_head(setup):
    s=setup; v=json.loads(s.ts[p.WORKER].texts[1]); v['base_sha']='0'*40; s.update(v)
    with pytest.raises(RuntimeError): s.driver(s.admit()).drive(max_steps=64)
    assert not s.repair_remotes[0].writes

def test_budget(setup):
    s=setup; auth=s.admit(replace(s.grant,max_observations=1)); assert s.driver(auth).drive(max_steps=64)['reason']=='ci_observation_budget_exhausted'; assert len(s.sends)==2 and not s.repair_remotes[0].writes

def test_pending(setup):
    s=setup; s.mode.pending=1; auth=s.admit(); assert s.driver(auth).drive(max_steps=64)['reason']=='ci_pending'; assert s.driver(auth).drive(max_steps=64)['reason']=='quiescent'; assert len(s.repair_remotes[0].writes)==1

def test_lost_ack(setup):
    s=setup; s.mode.lost=True; auth=s.admit()
    with pytest.raises(CapabilityHostPortError): s.driver(auth).drive(max_steps=64)
    assert len(s.repair_remotes[0].writes)==1
    assert s.driver(r.DevelopmentRepairAuthority(s.store,s.provider,s.grant)).drive(max_steps=64)['reason']=='recovery_required'; assert len(s.repair_remotes[0].writes)==1

def before_repair(s,auth):
    for _ in range(20):
        if (auth.directory/'repair-preview.json').exists(): break
        s.driver(auth).drive(max_steps=1 if len(s.sends)==4 else 3)
    assert (auth.directory/'repair-preview.json').exists() and not s.repair_remotes[0].writes

def test_changed_ci_after_preview(setup):
    s=setup; auth=s.admit(); before_repair(s,auth); s.mode.first='success'
    with pytest.raises(CapabilityHostPortError): s.driver(auth).drive(max_steps=64)
    assert not s.repair_remotes[0].writes

def test_preview_tamper(setup):
    s=setup; auth=s.admit(); before_repair(s,auth); path=auth.directory/'repair-preview.json'; plan=json.loads(path.read_bytes()); plan['files'][0]['after_content']='tampered'; path.write_text(json.dumps(plan))
    with pytest.raises(g.AuthorityStop,match='PREVIEW_TAMPERED'): s.driver(auth).drive(max_steps=64)
    assert not s.repair_remotes[0].writes

def test_revoked_after_preview(setup):
    s=setup; auth=s.admit(); before_repair(s,auth); auth.revoke()
    with pytest.raises(g.AuthorityStop,match='REVOKED'): s.driver(auth).drive(max_steps=64)
    assert not s.repair_remotes[0].writes

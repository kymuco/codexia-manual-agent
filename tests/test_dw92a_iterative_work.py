"""Canonical iteration acceptance; all external lanes are deterministic fixtures."""
import time
import pytest
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from codexia_manual_agent.completion_core import project_work_completion, project_admitted_completion_claims
from codexia_manual_agent.role_core import project_role_runs, project_cognition_handoffs
from codexia_manual_agent.capability_core import project_capability_needs, project_capability_handoffs
from codexia_manual_agent.evidence_core import project_evidence_refs
from codexia_manual_agent.attention_core import project_attention_needs
from tools import dw92a_iterative_work_v1 as p, dw92a_fixture_host_v1 as f, dw89_program_v1 as j, dw84_host_composition_v1 as h


def make(tmp_path,kind='research',budget=None,**kw):
    s=SqliteWorkStore(tmp_path/'work.sqlite');v=p.Provider(p.FixtureProfile(kind))
    wid=h.ComposedWorkHost(store=s,selector=v.selector,plugin_service=v).start(objective=v.profile.objective,source_id='fixture')['work']['work_id']
    now=int(time.time());cfg=f.Host.configuration(s,v,wid,budget=budget or j.Budget(8,4,4,2,0),created=now,expires=now+300)
    return f.Host.admit(s,v,wid,cfg,approved_digest=j.digest(cfg),**kw)


def reopen(a,**kw):
    s=SqliteWorkStore(a.store.path);v=p.Provider(p.FixtureProfile(a.provider.profile.kind))
    return f.Host(s,v,a.wid,j.Journal(a.journal.path,a.journal.config),**kw)


def finished(a):
    assert a.drive(max_steps=64)['reason']=='yielded'
    ev=a.store.events(a.wid); assert a.store.snapshot(a.wid).state is WorkState.COMPLETED
    assert project_work_completion(ev) is not None and len(project_admitted_completion_claims(ev))==1
    assert len(project_role_runs(ev))==8 and len(project_capability_needs(ev))==4 and len(project_evidence_refs(ev))==4
    assert all(r.run.work_id==a.wid for r in project_role_runs(ev))
    assert all(n.need.work_id==a.wid for n in project_capability_needs(ev))
    assert a.journal.usage()==dict(sends=8,dispatches=4,steps=4,cycles=2,repairs=0)
    assert len([e for e in a.journal.events() if e['kind']=='receipt'])==12
    b=reopen(a); assert b.drive(max_steps=64)['steps_used']==0 and b.store.events(a.wid)==ev
    return ev


@pytest.mark.parametrize('kind',['research','development'])
def test_two_cycles_one_work(tmp_path,kind):
    a=make(tmp_path,kind);assert a.drive(max_steps=14)['reason']=='bound_exhausted'
    assert a.store.snapshot(a.wid).state is WorkState.ACTIVE
    before=a.store.events(a.wid); a=reopen(a); ev=finished(a);assert ev[:len(before)]==before
    assert [n.outcome.observation['result'] for n in project_capability_needs(ev) if n.need.binding==p.ACTION]==[a.provider.profile.expected(k) for k in ('a','b')]


@pytest.mark.parametrize('lane',['cognition','capability'])
def test_receipt_crash_recovery(tmp_path,lane):
    def fail(kind):
        if kind==lane:raise RuntimeError('simulated loss after receipt')
    a=make(tmp_path,after_receipt=fail)
    with pytest.raises(Exception):a.drive(max_steps=64)
    before=a.journal.events(); assert before[-1]['kind']=='receipt'
    b=reopen(a); assert b.recover();assert b.journal.events()==before
    finished(b)


@pytest.mark.parametrize('lane',['cognition','capability'])
def test_unknown_effect_no_replay(tmp_path,lane):
    calls=[]
    def fail(_):calls.append(1);raise RuntimeError('unknown outcome')
    a=make(tmp_path,**({'cognition':fail} if lane=='cognition' else {'action':fail}))
    with pytest.raises(Exception):a.drive(max_steps=64)
    ev=a.store.events(a.wid); receipts=a.journal.events();assert receipts[-1]['kind']=='intent'
    b=reopen(a,**({'cognition':fail} if lane=='cognition' else {'action':fail}))
    with pytest.raises(j.Blocked,match='RECOVERY_RECEIPT_MISSING'):b.drive(max_steps=64)
    assert len(calls)==1 and ev==b.store.events(a.wid) and receipts==b.journal.events()


def test_invalid_evidence_never_completes(tmp_path):
    a=make(tmp_path,action=lambda params:dict(kind='fixture-action',parameters_sha256=j.digest(params),result=-1))
    with pytest.raises(j.Blocked,match='FIXTURE_EVIDENCE_REJECTED'):a.drive(max_steps=64)
    ev=a.store.events(a.wid);assert not project_evidence_refs(ev) and project_work_completion(ev) is None
    with pytest.raises(j.Blocked,match='FIXTURE_EVIDENCE_REJECTED'):reopen(a).drive(max_steps=64)
    assert a.store.events(a.wid)==ev and a.journal.usage()['dispatches']==1


@pytest.mark.parametrize('stage',['critique','interpret','review'])
def test_rejected_role_no_completion(tmp_path,stage):
    def cognitive(text):
        out=j.strict(f.decision(text))
        if j.strict(text,limit=100000)['stage']==stage:out['decision']='reject'
        return j.canonical(out)
    a=make(tmp_path,cognition=cognitive);assert a.drive(max_steps=64)['reason']=='quiescent'
    assert project_work_completion(a.store.events(a.wid)) is None
    assert a.journal.usage()['dispatches']==(0 if stage=='critique' else 1)


def test_attention_and_resume_same_work(tmp_path):
    def ask(text):
        c=j.strict(text,limit=100000)
        if c['stage']=='plan' and c['cycle']==0:return j.canonical(dict(context_sha256=p.sha(text),decision='attention',candidate=None))
        return f.decision(text)
    a=make(tmp_path,cognition=ask);out=a.drive(max_steps=64)
    assert out['status']['yield']['kind']=='attention' and a.journal.usage()['sends']==1 and a.journal.usage()['dispatches']==0
    ev=a.store.events(a.wid);need=project_attention_needs(ev)[0];b=reopen(a)
    assert b.drive(max_steps=64)['steps_used']==0
    b.composed().surface.answer(b.wid,response_text='b',attention_id=need.attention_id,source_id='choice')
    finished(b)


def test_budget_exhaustion_no_handoff(tmp_path):
    a=make(tmp_path,budget=j.Budget(1,4,4,2,0));assert a.drive(max_steps=64)['reason']=='authority_required'
    ev=a.store.events(a.wid);assert len(project_cognition_handoffs(ev))==1 and not project_capability_handoffs(ev)
    assert reopen(a).drive(max_steps=64)['reason']=='authority_required' and a.store.events(a.wid)==ev


def test_revocation_fences_progression(tmp_path):
    a=make(tmp_path);a.drive(max_steps=2);a.revoke();ev=a.store.events(a.wid)
    assert reopen(a).drive(max_steps=64)['reason']=='authority_inactive' and a.store.events(a.wid)==ev


def test_wrong_profile_reopen_rejected(tmp_path):
    a=make(tmp_path)
    with pytest.raises(j.Blocked):f.Host(a.store,p.Provider(p.FixtureProfile('development')),a.wid,a.journal)


def test_true_process_exit_after_receipt(tmp_path):
    import json, os, subprocess, sys
    from pathlib import Path
    repo=Path(__file__).resolve().parents[1]
    env={**os.environ,'PYTHONPATH':os.pathsep.join((str(repo/'src'),str(repo/'tests'),str(repo))), 'PYTHONDONTWRITEBYTECODE':'1'}
    code='''
import json, os, sys
from pathlib import Path
from test_dw92a_iterative_work import make, finished
from tools import dw92a_fixture_host_v1 as f, dw92a_iterative_work_v1 as p, dw89_program_v1 as j
from codexia_manual_agent.work_core import SqliteWorkStore
from codexia_manual_agent.completion_core import project_work_completion
root=Path(sys.argv[1])
if sys.argv[2]=='crash':
    a=make(root,after_receipt=lambda lane:os._exit(73) if lane=='capability' else None)
    (root/'fixture.json').write_text(json.dumps(dict(wid=a.wid,config=a.journal.config)))
    a.drive(max_steps=64)
    raise AssertionError('Expected abrupt exit after durable receipt')
state=json.loads((root/'fixture.json').read_text())
s=SqliteWorkStore(root/'work.sqlite');wid=state['wid'];v=p.Provider(p.FixtureProfile('research'))
a=f.Host(s,v,wid,j.Journal(f.Host.ledger_path(s,wid),state['config']))
before=a.journal.events();assert before[-1]['kind']=='receipt'
assert a.recover() and a.journal.events()==before
finished(a)
print(json.dumps(dict(work_id=wid,completion=project_work_completion(s.events(wid)).completion_id,usage=a.journal.usage())))
'''
    first=subprocess.run([sys.executable,'-B','-c',code,str(tmp_path),'crash'],cwd=repo,env=env,capture_output=True,text=True,timeout=60)
    assert first.returncode==73, first.stderr
    state=json.loads((tmp_path/'fixture.json').read_text())
    second=subprocess.run([sys.executable,'-B','-c',code,str(tmp_path),'resume'],cwd=repo,env=env,capture_output=True,text=True,timeout=60)
    assert second.returncode==0,second.stderr
    result=json.loads(second.stdout)
    assert result['work_id']==state['wid'] and result['completion']
    assert result['usage']==dict(sends=8,dispatches=4,steps=4,cycles=2,repairs=0)


def test_equal_float_is_not_exact_fixture_evidence(tmp_path):
    def floating(params):
        value=f.execute_fixture(p.FixtureProfile('research'),params)
        value['result']=float(value['result']);return value
    a=make(tmp_path,action=floating)
    with pytest.raises(j.Blocked,match='FIXTURE_EVIDENCE_REJECTED'):a.drive(max_steps=64)
    assert project_work_completion(a.store.events(a.wid)) is None


def test_context_hash_mismatch_stops_before_effect(tmp_path):
    def wrong(text):
        out=j.strict(f.decision(text));out['context_sha256']='0'*64;return j.canonical(out)
    a=make(tmp_path,cognition=wrong)
    with pytest.raises(j.Blocked,match='ROLE_RESPONSE_BINDING'):a.drive(max_steps=64)
    assert a.journal.usage()['dispatches']==0 and not project_capability_needs(a.store.events(a.wid))


def test_premature_review_not_completion(tmp_path):
    def early(text):
        out=j.strict(f.decision(text))
        if j.strict(text,limit=100000)['stage']=='review':out['decision']='complete'
        return j.canonical(out)
    a=make(tmp_path,cognition=early)
    with pytest.raises(j.Blocked,match='REVIEW_DECISION_INVALID'):a.drive(max_steps=64)
    assert a.journal.usage()['dispatches']==1 and project_work_completion(a.store.events(a.wid)) is None


def test_revoke_after_receipt_allows_observation_not_new_action(tmp_path):
    def fail(kind):
        if kind=='capability':raise RuntimeError('crash after capability receipt')
    a=make(tmp_path,after_receipt=fail)
    with pytest.raises(Exception):a.drive(max_steps=64)
    a.revoke();b=reopen(a);usage=b.journal.usage();before=b.journal.events()
    assert b.drive(max_steps=64)['reason']=='authority_inactive'
    assert b.journal.events()==before and b.journal.usage()==usage
    assert project_capability_needs(b.store.events(b.wid))[0].outcome is not None
    assert project_work_completion(b.store.events(b.wid)) is None

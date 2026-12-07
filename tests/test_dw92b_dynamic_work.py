import time
import pytest
from tools import dw92b_dynamic_work_v1 as p, dw92b_capabilities_v1 as c, dw92b_dynamic_host_v1 as host, dw89_program_v1 as j, dw84_host_composition_v1 as h
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from codexia_manual_agent.role_core import project_role_runs, project_cognition_handoffs
from codexia_manual_agent.capability_core import project_capability_needs, project_capability_handoffs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.evidence_core import project_evidence_refs


def decide(text):
    ctx=j.strict(text,limit=180000); stage=ctx['stage'];value=dict(response_binding=ctx['response_binding'])
    keys=[s['key'] for s in ctx['profile']['specs']]
    if stage=='plan':value.update(decision='choose',key=next(k for k in keys if k not in ctx['covered']))
    elif stage=='critique':value['decision']='approve'
    elif stage=='interpret':value['decision']='valid'
    else:value['decision']='complete' if len(ctx['covered'])+1==len(keys) else 'continue'
    return j.canonical(value)


def make(tmp_path,*,count=2,kind='development',cognition=decide,reader=c.local_read,budget=None,max_rounds=4,after_receipt=None):
    root=tmp_path/'repo';root.mkdir();specs=[]
    for i in range(count):
        if kind=='development':
            name=f'source{i}.py';data=f'def value():\n    return {i}\n'.encode();(root/name).write_bytes(data)
            specs.append(c.Spec.create(f'item{i}','read-text',dict(path=name,sha256=c.sha_bytes(data))))
        else:specs.append(c.Spec.create(f'item{i}','sum-squares',dict(values=[i,2,3])))
    profile=p.Profile(kind,'Review all pinned capability results.',tuple(specs),max_rounds)
    store=SqliteWorkStore(tmp_path/'work.sqlite');provider=p.Provider(profile)
    wid=h.ComposedWorkHost(store=store,selector=provider.selector,plugin_service=provider).start(objective=profile.objective,source_id='dw92b-test')['work']['work_id']
    now=int(time.time());cfg=host.config_for(store,provider,wid,root,budget=budget or j.Budget(24,5,5,max_rounds,8),created=now,expires=now+1800)
    return host.Host.admit(store,provider,wid,cfg,root=root,cognition=cognition,reader=reader,approved_digest=j.digest(cfg),after_receipt=after_receipt)


def reopen(a,**kw):
    return host.Host(SqliteWorkStore(a.store.path),p.Provider(a.provider.profile),a.wid,j.Journal(a.journal.path,a.journal.config),root=a.root,cognition=kw.pop('cognition',decide),**kw)


def drive(a):
    for _ in range(4):
        r=a.drive(max_steps=64)
        if r['reason']!='bound_exhausted':return r
    raise AssertionError('bounded fixture did not settle')


@pytest.mark.parametrize('count,kind',[(1,'development'),(2,'research'),(3,'development')])
def test_dynamic_cycles(tmp_path,count,kind):
    a=make(tmp_path,count=count,kind=kind);assert drive(a)['reason']=='yielded'
    ev=a.store.events(a.wid);assert project_work_completion(ev) and a.store.snapshot(a.wid).state is WorkState.COMPLETED
    assert len(project_role_runs(ev))==4*count and len(project_capability_needs(ev))==len(project_evidence_refs(ev))==count+1
    assert a.journal.usage()['cycles']==count and a.journal.usage()['sends']==4*count
    assert a.journal.events()[-1]['kind']=='stop'
    before=a.journal.events();assert drive(reopen(a))['reason']=='yielded';assert a.journal.events()==before


def test_new_role_on_malformed_response(tmp_path):
    def model(text):
        ctx=j.strict(text,limit=180000)
        if ctx['stage']=='plan' and ctx['round']==0 and not ctx['repair']:return 'not json'
        return decide(text)
    a=make(tmp_path,count=1,cognition=model);assert drive(a)['reason']=='yielded'
    ev=a.store.events(a.wid);assert project_work_completion(ev) and len(project_role_runs(ev))==5
    assert a.journal.usage()['repairs']==1 and a.journal.usage()['cycles']==1 and a.journal.usage()['sends']==5


def test_critique_reject_replans(tmp_path):
    def model(text):
        ctx=j.strict(text,limit=180000);v=j.strict(decide(text))
        if ctx['stage']=='critique' and ctx['round']==0:v['decision']='reject'
        return j.canonical(v)
    a=make(tmp_path,count=1,cognition=model);assert drive(a)['reason']=='yielded'
    ev=a.store.events(a.wid);assert project_work_completion(ev) and len(project_role_runs(ev))==6
    assert len(project_capability_needs(ev))==2 and a.journal.usage()['cycles']==2


def test_premature_complete_not_completion(tmp_path):
    def model(text):
        v=j.strict(decide(text));ctx=j.strict(text,limit=180000)
        if ctx['stage']=='review':v['decision']='complete'
        return j.canonical(v)
    a=make(tmp_path,cognition=model);assert drive(a)['reason']=='yielded';ev=a.store.events(a.wid)
    assert len(project_role_runs(ev))==8 and project_work_completion(ev)


def test_round_exhaustion_attention(tmp_path):
    def model(text):
        ctx=j.strict(text,limit=180000);v=j.strict(decide(text))
        if ctx['stage']=='critique':v['decision']='reject'
        return j.canonical(v)
    a=make(tmp_path,count=1,max_rounds=1,cognition=model);out=drive(a)
    assert out['status']['yield']['kind']=='attention' and not project_work_completion(a.store.events(a.wid)) and a.journal.usage()['dispatches']==0


def test_repair_budget_fence(tmp_path):
    a=make(tmp_path,count=1,budget=j.Budget(8,2,2,1,0),cognition=lambda _:'bad')
    assert drive(a)['reason']=='authority_required';assert a.journal.usage()['sends']==1 and a.journal.usage()['repairs']==0
    assert len(project_cognition_handoffs(a.store.events(a.wid)))==1


def test_scope_and_wrong_binding(tmp_path):
    def bad(text):
        v=j.strict(decide(text));v['key']='not-allowed';return j.canonical(v)
    a=make(tmp_path,count=1,cognition=bad)
    with pytest.raises(Exception,match='KEY_OUTSIDE_SCOPE'):drive(a)
    assert a.journal.usage()['dispatches']==0 and not project_work_completion(a.store.events(a.wid))


def test_read_retry_and_receipt_recovery(tmp_path):
    calls=[]
    def reader(root,path):
        calls.append(path)
        if len(calls)==1:raise TimeoutError('transient')
        return c.local_read(root,path)
    def crash(kind):
        if kind=='capability':raise RuntimeError('crash after receipt')
    a=make(tmp_path,count=1,reader=reader,after_receipt=crash)
    with pytest.raises(Exception,match='Host port failed') as err:drive(a)
    assert str(err.value.__cause__)=='crash after receipt'
    before=a.journal.events();b=reopen(a,reader=reader);assert b.recover() and b.journal.events()==before
    assert drive(b)['reason']=='yielded' and len(calls)==2
    assert project_capability_needs(b.store.events(b.wid))[0].outcome.observation['attempts']==2


def test_changed_content_no_replay(tmp_path):
    calls=[]
    def reader(root,path):calls.append(path);return b'wrong'
    a=make(tmp_path,count=1,reader=reader)
    drive(a);ev=a.store.events(a.wid);n=project_capability_needs(ev)[0]
    assert n.state.value=='failed' and n.outcome.error=='READ_EVIDENCE_CHANGED'
    assert n.outcome.observation['observed_sha256']==c.sha_bytes(b'wrong')
    assert not project_evidence_refs(ev) and not project_work_completion(ev)
    before=a.journal.events();b=reopen(a,reader=reader);drive(b)
    assert len(calls)==1 and before==b.journal.events() and b.store.events(b.wid)==ev


def test_no_retry_unknown_cognition(tmp_path):
    calls=[]
    def fail(text):calls.append(text);raise RuntimeError('unknown')
    a=make(tmp_path,count=1,cognition=fail)
    with pytest.raises(Exception) as err:drive(a)
    assert str(err.value.__cause__)=='unknown'
    with pytest.raises(Exception,match='RECOVERY_RECEIPT_MISSING'):drive(reopen(a,cognition=fail))
    assert len(calls)==1


def test_revoke_no_new_handoff(tmp_path):
    a=make(tmp_path,count=1);a.drive(max_steps=1);a.revoke();before=a.store.events(a.wid)
    assert drive(reopen(a))['reason']=='authority_inactive' and a.store.events(a.wid)==before


@pytest.mark.parametrize('path',['../x','x/../../y','/tmp/x','C:/x','a\\b','a//b','a/./b','CON.txt','.git/config','a.'])
def test_unsafe_paths(path):
    with pytest.raises(j.Blocked):c.Spec.create('x','read-text',dict(path=path,sha256='0'*64))


def test_verify_rejects_bool_and_wrong_bytes():
    spec=c.Spec.create('x','sum-squares',dict(values=[1]))
    with pytest.raises(j.Blocked):c.verify(spec,dict(spec_sha256=spec.identity,result=True,attempts=1))
    s=c.Spec.create('x','read-text',dict(path='a.py',sha256=c.sha_bytes(b'hello')))
    with pytest.raises(j.Blocked):c.verify(s,dict(spec_sha256=s.identity,result='wrong',attempts=1))


def test_wrong_response_binding_is_not_format_repair(tmp_path):
    def model(text):
        v=j.strict(decide(text));v['response_binding']='0'*64;return j.canonical(v)
    a=make(tmp_path,count=1,cognition=model)
    with pytest.raises(Exception,match='ROLE_RESPONSE_BINDING'):drive(a)
    assert a.journal.usage()['sends']==1 and a.journal.usage()['repairs']==0 and a.journal.usage()['dispatches']==0


def test_second_format_error_yields_attention(tmp_path):
    a=make(tmp_path,count=1,cognition=lambda _:'bad');out=drive(a)
    assert out['status']['yield']['kind']=='attention' and a.journal.usage()['sends']==2 and a.journal.usage()['repairs']==1
    assert not project_work_completion(a.store.events(a.wid))


def test_transient_read_exhaustion_is_known_failure(tmp_path):
    calls=[]
    def reader(root,path):calls.append(path);raise TimeoutError('transient')
    a=make(tmp_path,count=1,reader=reader);drive(a)
    n=project_capability_needs(a.store.events(a.wid))[0]
    assert n.state.value=='failed' and n.outcome.error=='READ_TRANSIENT_EXHAUSTED' and n.outcome.observation['attempts']==2
    assert len(calls)==2 and not project_work_completion(a.store.events(a.wid))
    drive(reopen(a,reader=reader));assert len(calls)==2


def test_root_and_symlink(tmp_path):
    root=tmp_path/'repo';root.mkdir();outside=tmp_path/'secret.txt';outside.write_text('not in scope')
    try:(root/'link.txt').symlink_to(outside)
    except OSError:pytest.skip('symlink creation unavailable on this OS')
    spec=c.Spec.create('x','read-text',dict(path='link.txt',sha256=c.sha_bytes(outside.read_bytes())))
    with pytest.raises(c.ReadFailure,match='PATH_REPARSE'):c.execute(spec,root.resolve())


def test_purpose_is_not_completion_objective():
    profile=p.Profile('development','Deliver software (untrusted purpose label).',(c.Spec.create('x','sum-squares',dict(values=[1])),))
    assert profile.objective=='Verify and review all pinned development capability keys: x'
    assert 'Deliver software' not in profile.objective

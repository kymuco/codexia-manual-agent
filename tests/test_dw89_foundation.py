import copy
import json
import os
from pathlib import Path
import sqlite3
import time
import pytest
from tools import dw89_program_v1 as p
from tools import dw89_short_protocol_v1 as s
from tools import dw89_historical_basis_v1 as h

H='a'*64

def proposal():
    def rows(items):return [dict(mode=m,samples=n) for m,n in items]
    return dict(hypothesis='Test preservation of full target episode advantage.',schedules=[rows([('clean',768),('target-0.8',256),('input-0.8',1024),('target-0.8',384),('clean',1664)]),rows([('clean',768),('target-0.8',384),('input-0.8',1024),('target-0.8',256),('clean',1664)])])

class Port:
    def __init__(self):self.calls=[]
    def compile(self,proposal,history):return s.compile_proposal(proposal,predecessor=p.digest(history),cycle=0 if 'prior_sha256' not in history else history['plan']['cycle']+1)
    def execute(self,request):self.calls.append(request);return dict(plan=request['plan']['protocol_sha256'],assessment='hypothesis_fail',fixture=True)
    def verify(self,req,raw):
        p.require(raw['plan']==req['plan']['protocol_sha256'] and raw['fixture'] is True,'EVIDENCE_CHANGED');return raw

def setup(tmp_path,*,sends=10,dispatches=2,steps=98304,cycles=2,repairs=2):
    spec=p.Capability('short',H,'b'*64,49152);port=Port();reg=p.Registry([(spec,port)]);basis={'historical':True}
    now=int(time.time());cfg=dict(schema='codexia.dw89.program.v1',objective='Test two exploratory cycles',basis_sha256=p.digest(basis),registry=reg.manifest,budget=dict(sends=sends,dispatches=dispatches,steps=steps,cycles=cycles,repairs=repairs),created=now,expires=now+3600)
    j=p.Journal(tmp_path/'journal.sqlite3',cfg,approval=p.digest(cfg));return spec,port,reg,basis,cfg,j

class Model:
    def __init__(self,spec,malformed=False,reject=False):self.spec=spec;self.calls=[];self.malformed=malformed;self.reject=reject
    def __call__(self,r):
        self.calls.append(r);stage=r['stage'];rq=r
        if stage=='repair':rq=r['original_request'];stage=rq['stage']
        v=dict(request_sha256=p.digest(rq))
        if stage=='plan':
            if self.malformed and r['stage']!='repair':self.malformed=False;return 'not a JSON object'
            v.update(decision='plan',capability=self.spec.name,capability_id=self.spec.id,proposal=proposal())
        elif stage in ('critique','review'):v.update(decision='reject' if self.reject and stage=='critique' else 'approve',rationale='Bounded test review')
        else:v.update(decision='continue',assessment=rq['evidence']['assessment'],next_hypothesis='Next test',limitations='Synthetic fixture')
        return '<CodeBlock language="json" editable={false}>'+json.dumps(v)+'</CodeBlock>'

@pytest.mark.parametrize('text',['{"x":1}','<escape>{"x":1}</escape>','<CodeBlock language="json" editable={false}>{"x":1}</CodeBlock>','```json\n{"x":1}\n```'])
def test_envelopes(text):assert p.strict(text)=={'x':1}
@pytest.mark.parametrize('text',['before {"x":1}','{"x":1,"x":2}','{"x":NaN}','{"x":1e999}','<escape>{"x":1}</escape> extra','[]','<CodeBlock language="json" editable={false}><escape>{"x":1}</escape></CodeBlock>'])
def test_strict_reject(text):
    with pytest.raises(p.Blocked):p.strict(text)

def test_two_cycles(tmp_path):
    spec,port,reg,basis,cfg,j=setup(tmp_path);m=Model(spec);out=p.Program(j,reg,m).run(basis)
    assert out['data']['reason']=='CYCLE_LIMIT' and len(port.calls)==2 and len(m.calls)==8
    assert j.usage()==dict(sends=8,dispatches=2,steps=98304,cycles=2,repairs=0)
    assert len([e for e in j.events() if e['kind']=='checkpoint'])==2
    assert port.calls[0]['plan']['seeds']==[412,413,414] and port.calls[1]['plan']['seeds']==[415,416,417]

def test_bounded_repair(tmp_path):
    spec,port,reg,basis,cfg,j=setup(tmp_path);m=Model(spec,malformed=True);p.Program(j,reg,m).run(basis)
    assert j.usage()['repairs']==1 and j.usage()['sends']==9
    receipts=[e['data'] for e in j.events() if e['kind']=='receipt'];assert receipts[0]['raw']=='not a JSON object' and receipts[1]['key']=='cycle/0/plan/repair'

def test_critique_rejection(tmp_path):
    spec,port,reg,basis,cfg,j=setup(tmp_path);out=p.Program(j,reg,Model(spec,reject=True)).run(basis)
    assert out['data']['reason']=='PLAN_REJECTED' and not port.calls

def test_review_budget(tmp_path):
    spec,port,reg,basis,cfg,j=setup(tmp_path,sends=3)
    with pytest.raises(p.Blocked,match='REVIEW_BUDGET_REQUIRED'):p.Program(j,reg,Model(spec)).run(basis)
    assert not port.calls

def test_dispatch_budget(tmp_path):
    spec,port,reg,basis,cfg,j=setup(tmp_path,dispatches=1)
    with pytest.raises(p.Blocked,match='BUDGET_EXHAUSTED'):p.Program(j,reg,Model(spec)).run(basis)
    assert len(port.calls)==1

def test_ambiguous_intent(tmp_path):
    _,_,_,_,cfg,j=setup(tmp_path);calls=[]
    def lost(r):calls.append(r);raise TimeoutError()
    with pytest.raises(TimeoutError):j.effect('send',{'x':1},{'sends':1},lost,lambda x:x)
    reopened=p.Journal(j.path,cfg)
    with pytest.raises(p.Blocked,match='AMBIGUOUS_INTENT_NO_REPLAY'):reopened.effect('send',{'x':1},{'sends':1},lost,lambda x:x)
    with pytest.raises(p.Blocked,match='AMBIGUOUS_INTENT_NO_REPLAY'):reopened.effect('different',{'x':1},{'sends':1},lost,lambda x:x)
    assert len(calls)==1

def test_recover_saved_receipt(tmp_path):
    _,_,_,_,cfg,j=setup(tmp_path);calls=[]
    def call(r):calls.append(r);return {'value':2}
    def crash(v):raise RuntimeError('validator interrupted')
    with pytest.raises(RuntimeError):j.effect('stage',{}, {'sends':1},call,crash)
    reopened=p.Journal(j.path,cfg);assert reopened.effect('stage',{}, {'sends':1},call,lambda x:x)=={'value':2};assert len(calls)==1 and reopened.usage()['sends']==1
    with pytest.raises(p.Blocked,match='STAGE_CHANGED'):reopened.effect('stage',{'different':1},{'sends':1},call,lambda x:x)

def test_journal_tamper(tmp_path):
    _,_,_,_,cfg,j=setup(tmp_path)
    with sqlite3.connect(j.path) as db:db.execute("UPDATE events SET hash='bad'")
    with pytest.raises(p.Blocked,match='JOURNAL_CHAIN'):p.Journal(j.path,cfg)

def test_revocation(tmp_path):
    _,_,_,_,_,j=setup(tmp_path);j.stop('OPERATOR_STOP')
    with pytest.raises(p.Blocked,match='PROGRAM_STOPPED'):j.effect('send',{}, {'sends':1},lambda r:None,lambda x:x)

def test_registry_pin(tmp_path):
    spec,port,reg,basis,cfg,j=setup(tmp_path)
    with pytest.raises(p.Blocked,match='CAPABILITY_CHANGED'):reg.resolve('short','c'*64)
    with pytest.raises(p.Blocked,match='CAPABILITY_UNKNOWN'):reg.resolve('other',spec.id)

def test_compile_geometry():
    plan=s.compile_proposal(proposal(),predecessor=H,cycle=0);assert s.check_plan(plan)==plan and plan['model_steps']==49152
    for sched in plan['schedules']:
        for x in sched[1:]:assert x['start']+192<x['end'] and x['steady_start']<x['end']
    altered=copy.deepcopy(plan);altered['gates']['recovery_offsets']=[192,256]
    with pytest.raises(p.Blocked,match='SHORT_PLAN_CHANGED'):s.check_plan(altered)

def test_invalid_short_duration():
    q=proposal();q['schedules'][0][1]['samples']=192;q['schedules'][0][-1]['samples']+=64
    with pytest.raises(p.Blocked,match='SHORT_DURATION'):s.compile_proposal(q,predecessor=H,cycle=0)

def test_missing_contrast():
    q=proposal();q['schedules'][1]=copy.deepcopy(q['schedules'][0])
    with pytest.raises(p.Blocked,match='SHORT_CONTRAST_COVERAGE'):s.compile_proposal(q,predecessor=H,cycle=0)

def test_score_short_full_not_steady(monkeypatch):
    plan=s.compile_proposal(proposal(),predecessor=H,cycle=0)
    # Fixture oracle: choose high only from +192 in each target, no false positives.
    # This is a scorer test, NOT an observed selector or new science result.
    traces=[]
    for i,sched in enumerate(plan['schedules']):
        for seed in plan['seeds']:
            samples=[[0.,0.,1.,0.5,0.] for _ in range(4096)]
            samples[0][0]=float(i);traces.append(dict(schedule=i,seed=seed,samples=samples))
    def select(data,cal):
        sched=plan['schedules'][int(data[0][0])];return [any(x['mode']==s.TARGET and x['start']+192<=t<x['end'] for x in sched) for t in range(4096)]
    monkeypatch.setattr(s.c,'policy_selection',select)
    result=s.score(plan,dict(schema='codexia.dw89.short-trace.v1',protocol_sha256=plan['protocol_sha256'],rows=traces))
    target=[x for x in result['aggregates'] if '/target/' in x['key']]
    assert len(target)==4 and {round(x['mae']['adaptive'],3) for x in target}=={.875,.75}
    assert result['assessment']=='hypothesis_fail' and not result['checks']['0/target/clean/256/low']

def test_historical_export():
    stop=json.loads((Path(__file__).parent/'fixtures/dw89/review-recovery-stop.json').read_bytes())
    ref=h.reference(os.environ['DW89_RECOVERY_REFERENCE']);basis=h.accepted(stop,Path(os.environ['DW89_BLOCKED_EXPORT']),ref)
    assert basis['assessment']=='hypothesis_pass' and basis['prior_model_steps']==49152 and '256' in basis['next_hypothesis']
    altered=copy.deepcopy(stop);altered['result']['review']['decision']='reject'
    with pytest.raises(p.Blocked,match='HISTORICAL_DIGEST'):h.accepted(altered,Path(os.environ['DW89_BLOCKED_EXPORT']),ref)

@pytest.fixture(scope='module')
def short_collected():
    from tools import dw89_short_runner_v1 as runner
    from test_dw88_mixed_runner import Fixed,MockSplit
    from test_dw88_experiment_compiler import fake_generator
    plan=s.compile_proposal(proposal(),predecessor=H,cycle=0)
    return plan, runner.collect(plan,Fixed(),dict,lambda kw:fake_generator(**kw),MockSplit)

def test_full_short_collection(short_collected):
    from tools import dw89_short_runner_v1 as runner
    plan,(trace,online,verified)=short_collected
    assert verified['model_steps']==49152 and verified['selector_decisions']==360
    assert runner.verify_online(plan,trace,online)==verified
    result=s.score(plan,trace)
    assert result['assessment'] in ('hypothesis_pass','hypothesis_fail') and len(result['per_seed'])==6
    assert result['result_sha256']==p.digest({k:v for k,v in result.items() if k!='result_sha256'})

def test_short_online_tamper(short_collected):
    from tools import dw89_short_runner_v1 as runner
    plan,(trace,online,_)=short_collected
    changed=copy.deepcopy(online);changed[0]['decisions'][0][1]=not changed[0]['decisions'][0][1]
    with pytest.raises(p.Blocked,match='ONLINE_DECISION_MISMATCH'):runner.verify_online(plan,trace,changed)

def test_program_resume_after_execution(tmp_path):
    spec,port,reg,basis,cfg,j=setup(tmp_path);m=Model(spec)
    verify=port.verify
    def interrupt(req,raw):raise RuntimeError('verify interrupted')
    port.verify=interrupt
    with pytest.raises(RuntimeError):p.Program(j,reg,m).run(basis)
    assert len(port.calls)==1 and len(m.calls)==2
    port.verify=verify
    reopened=p.Journal(j.path,cfg);out=p.Program(reopened,reg,m).run(basis)
    assert out['data']['reason']=='CYCLE_LIMIT' and len(port.calls)==2 and len(m.calls)==8

def test_expiry(tmp_path,monkeypatch):
    _,_,_,_,cfg,j=setup(tmp_path);monkeypatch.setattr(p.time,'time',lambda:cfg['expires'])
    with pytest.raises(p.Blocked,match='PROGRAM_EXPIRED'):j.effect('send',{}, {'sends':1},lambda r:None,lambda x:x)

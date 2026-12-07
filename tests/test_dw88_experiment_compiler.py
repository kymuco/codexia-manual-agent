import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import dw88_experiment_compiler_v1 as e


@pytest.fixture(scope='module')
def stop():
    return json.loads(Path(os.environ['DW88_REVIEWED_STOP']).read_bytes())


@pytest.fixture(scope='module')
def plan(stop):
    return e.accepted(stop)


@pytest.fixture(scope='module')
def trace(plan):
    # Constructed test samples, not the scientific generator or model outputs.
    rows=[]
    for i,schedule in enumerate(plan['schedules']):
        for seed in e.SEEDS:
            samples=[]
            for seg in schedule:
                for t in range(seg['start'],seg['end']):
                    target=seg['mode']=='target-0.8'
                    low=.1 if target else .01
                    high=.05 if target else .0105
                    residual=(.2 if t%4<2 else -.2) if target else .0001
                    samples.append([1. if seg['mode']=='input-0.8' else 0.,low+residual,low,high,0.])
            rows.append(dict(schedule=i,seed=seed,samples=samples))
    return dict(schema=e.SCHEMA,protocol_sha256=e.PROTOCOL,rows=rows)


def test_exact_reviewed_protocol(plan):
    assert plan['protocol_sha256']==e.PROTOCOL
    assert plan['model_steps']==49152
    assert not plan['execution_authorized']


def test_tampered_stop(stop):
    s=copy.deepcopy(stop);s['execution_authorized']=True
    with pytest.raises(e.c.ContractError,match='REVIEWED_STOP_CHANGED'): e.accepted(s)


def test_tampered_plan(plan):
    p=copy.deepcopy(plan);p['gate']['negative_fpr_max']=1
    with pytest.raises(e.c.ContractError,match='PROTOCOL_CHANGED'):e.check_plan(p)


def fake_generator(**kw):
    n=kw['n_samples'];h=13;latent=[float(i%17) for i in range(n+h)];clean=[float(i%11) for i in range(n)]
    return SimpleNamespace(history_size=h,latent_signal=latent,clean_targets=clean,
                           observed_signal=[z+kw['input_noise']*(i+1) for i,z in enumerate(latent)],
                           training_targets=[z+kw['target_noise']*(i+1) for i,z in enumerate(clean)],reference_scale=1.)


def test_mask_and_continuous_boundary_delta(plan):
    calls=[]
    def generate(kw):calls.append(kw);return fake_generator(**kw)
    xs,ys,clean=e.mixed_data(plan,0,409,dict,generate)
    assert len(calls)==3 and all(x['seed']==409 and x['n_samples']==4096 for x in calls)
    assert [x['input_noise'] for x in calls]==[0,.8,0]
    assert [x['target_noise'] for x in calls]==[0,0,.8]
    for t in (0,639,640,1407,1408,2047,2048,2943,2944,4095):
        seg=next(s for s in plan['schedules'][0] if s['start']<=t<s['end'])
        expected=float((t+13)%17)+(.8*(t+14) if seg['mode']=='input-0.8' else 0.)
        assert xs[t][0]==expected
        assert xs[t][1]==expected-(xs[t-1][0] if t else 12.)
        assert ys[t]==clean[t]+(.8*(t+1) if seg['mode']=='target-0.8' else 0.)


def test_generator_misalignment(plan):
    def gen(kw):
        s=fake_generator(**kw)
        if kw['input_noise']:s.clean_targets[0]+=1
        return s
    with pytest.raises(e.c.ContractError,match='GENERATOR_ALIGNMENT'):e.mixed_data(plan,0,409,dict,gen)


@pytest.mark.parametrize('schedule,seed',[(2,409),(0,412),(True,409)])
def test_generator_scope(plan,schedule,seed):
    with pytest.raises(e.c.ContractError,match='DATA_SCOPE'):e.mixed_data(plan,schedule,seed,dict,lambda _:None)


def test_scoring_pass_and_all_boundaries(plan,trace):
    out=e.score(plan,trace)
    assert out['result']=='hypothesis_pass',out['checks']
    assert len(out['boundaries'])==9 and len(out['per_seed'])==6
    assert len(out['checks'])==34
    assert all(b['both_correct_seeds']==3 for b in out['boundaries'])
    assert e.c.digest({k:v for k,v in out.items() if k!='result_sha256'})==out['result_sha256']
    assert not out['scientific_validity_verified']


def test_all_low_fails(plan,trace,monkeypatch):
    monkeypatch.setattr(e.c,'policy_selection',lambda *_:[False]*4096)
    out=e.score(plan,trace)
    assert out['result']=='hypothesis_fail'
    assert not out['checks']['0/steady/target-0.8/rate']
    assert not out['checks']['0/boundary/640']


def test_same_seeds_required_for_two_offsets(plan,trace,monkeypatch):
    original=e.c.policy_selection;counter=iter(range(6))
    def choices(samples,cal):
        i=next(counter); v=original(samples,cal)
        if i==0:v[640+192]=False
        if i==1:v[640+256]=False
        return v
    monkeypatch.setattr(e.c,'policy_selection',choices)
    out=e.score(plan,trace)
    b=out['boundaries'][0]
    assert b['both_correct_seeds']==1
    assert not out['checks']['0/boundary/640']
    assert out['result']=='hypothesis_fail'


def test_transition_gate_independent(plan,trace):
    x=copy.deepcopy(trace)
    # Make the already-selected high comparator disastrous on target exit.
    for row in x['rows'][:3]:
        for t in range(1408,1472):row['samples'][t][3]=100.
    out=e.score(plan,x)
    assert not out['checks']['0/transition/target-0.8/input-0.8']
    assert out['result']=='hypothesis_fail'


def test_zero_reference_fails(plan,trace):
    x=copy.deepcopy(trace)
    for row in x['rows'][:3]:
        for t in range(256,640):row['samples'][t][4]=row['samples'][t][2]
        for t in range(3136,4096):row['samples'][t][4]=row['samples'][t][2]
    assert not e.score(plan,x)['checks']['0/steady/clean/low']


@pytest.mark.parametrize('change,err',[(lambda x:x['rows'].pop(),'TRACE_SCOPE'),(lambda x:x['rows'].__setitem__(1,x['rows'][0]),'TRACE_IDENTITY'),(lambda x:x['rows'][0]['samples'].pop(),'TRACE_LENGTH'),(lambda x:x['rows'][0]['samples'][0].__setitem__(0,float('nan')),'TRACE_SAMPLE')])
def test_bad_trace(plan,trace,change,err):
    x=copy.deepcopy(trace);change(x)
    with pytest.raises(e.c.ContractError,match=err):e.score(plan,x)


def test_no_current_target_or_high_or_truth_in_decision(plan,trace):
    samples=copy.deepcopy(trace['rows'][0]['samples']);cal={'candidate':'joint','thresholds':plan['selector']['thresholds']}
    a=e.c.policy_selection(samples,cal)
    for t in range(832,4096):samples[t][3]=1234.;samples[t][4]=-42.
    samples[832][1]+=1234.
    b=e.c.policy_selection(samples,cal)
    assert a[:896]==b[:896]


def test_equal_seed_weight_and_pooling(plan,trace,monkeypatch):
    calls=iter(range(6))
    def choices(samples,cal):
        i=next(calls);schedule=plan['schedules'][i//3]
        return [next(s['mode']=='target-0.8' for s in schedule if s['start']<=t<s['end']) for t in range(4096)]
    monkeypatch.setattr(e.c,'policy_selection',choices)
    x=copy.deepcopy(trace)
    for k,row in enumerate(x['rows'][:3]):
        for a,b,v in [(832,1408,k+1.),(2240,2944,2*(k+1.))]:
            for t in range(a,b):row['samples'][t][2]=v;row['samples'][t][3]=v/2
    out=e.score(plan,x)
    a=next(r for r in out['aggregates'] if r['schedule']==0 and r.get('mode')=='target-0.8')
    expected=2*(576+2*704)/(576+704)
    assert a['mae']['low']==pytest.approx(expected)
    assert a['mae']['adaptive']==pytest.approx(expected/2)
    assert a['rate']==1


def test_sustained_recovery_not_first_correct(plan,trace,monkeypatch):
    original=e.c.policy_selection;calls=iter(range(6))
    def choices(samples,cal):
        v=original(samples,cal); i=next(calls)
        if i==0:v[640+320:640+384]=[False]*64
        return v
    monkeypatch.setattr(e.c,'policy_selection',choices)
    out=e.score(plan,trace)
    b=out['boundaries'][0]['per_seed'][0]
    assert b['both_correct'] and b['first_correct']<b['sustained_recovery']
    assert b['sustained_recovery']==384

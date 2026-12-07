import copy
import hashlib
from dataclasses import dataclass
from types import SimpleNamespace
import pytest
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87e_regime_trace_runner_v1 as runner


def trace(phase='diagnostic',candidate='magnitude',*,bad_eval=False,flat=False):
    rows=[]
    seeds=c.CAL+c.DIAG if phase=='diagnostic' else c.POLICY
    for s in seeds:
        for k in c.CONDITIONS:
            positive=k=='target-0.8' and not flat and not (bad_eval and s in c.DIAG)
            if phase=='diagnostic': row=[.1,2.0 if positive else 0.0,0.0]
            else: row=[.1,3.0 if positive else .1,1.0 if positive else .1,.1 if positive else .2,0.0]
            rows.append(dict(seed=s,condition=k,samples=[row[:] for _ in range(c.N)]))
    return dict(schema=c.SCHEMA,protocol_sha256=c.protocol_sha(),phase=phase,candidate=candidate,scientific_sha=c.FROZEN,rows=rows)

@pytest.fixture(scope='module')
def good(): return trace()
@pytest.fixture(scope='module')
def good_policy(): return trace('policy')

def test_scope_budget_and_partitions():
    p=c.contract(); assert len(set(c.CAL+c.DIAG+c.POLICY))==9
    assert not set(c.CAL+c.DIAG+c.POLICY)&set(range(100,130))
    assert p['max_model_steps']=={'diagnostic':98304,'policy':98304}
    assert p['execution_authorized'] is False and p['tdnr02b'] is False
    assert c.TIMES[0]==256 and c.TIMES[-1]==4032
    assert [t for t in c.TIMES if c.group('drift',t)=='drift-transition']==[2112,2176]

def test_diagnostic_pass_and_counts(good):
    d=c.diagnostic(good,'magnitude'); assert d['result']=='diagnostic_pass'
    assert d['next_action']=='eligible_policy_cycle' and d['execution_authorized'] is False
    assert d['evaluation_counts']['target-0.8']=={'positives':180,'total':180}
    assert d['evaluation_counts']['drift-transition']=={'positives':0,'total':6}
    assert d['result_sha256']==c.digest({k:v for k,v in d.items() if k!='result_sha256'})

def test_joint_calibration():
    d=c.diagnostic(trace(candidate='joint'),'joint'); assert d['result']=='diagnostic_pass'
    assert len(d['calibration']['thresholds'])==3

def test_eval_failure_cannot_retune(good):
    d=c.diagnostic(trace(bad_eval=True),'magnitude'); assert d['result']=='diagnostic_fail'
    assert d['next_action']=='stop_negative' and d['evaluation_counts']['target-0.8']['positives']==0
    assert d['calibration']==c.diagnostic(good,'magnitude')['calibration']

def test_calibration_failure_not_eval_failure():
    d=c.diagnostic(trace(flat=True),'magnitude'); assert d['result']=='no_calibration_rule'
    assert d['evaluation_counts'] is None and d['next_action']=='stop_calibration_failure'

def test_policy_pass(good,good_policy):
    r=c.policy(good,good_policy,'magnitude'); assert r['result']=='policy_pass'
    assert all(r['checks'].values()) and r['next_action']=='stop_review' and not r['execution_authorized']
    assert r['diagnostic_result_sha256']==c.diagnostic(good,'magnitude')['result_sha256']
    assert len(r['scores'])==15

def test_policy_fails_if_target_no_benefit(good,good_policy):
    bad=copy.deepcopy(good_policy)
    for row in bad['rows']:
        if row['condition']=='target-0.8':
            for x in row['samples']: x[3]=x[2]
    r=c.policy(good,bad,'magnitude'); assert r['result']=='policy_fail'
    assert not r['checks']['target-0.8/all']

def test_policy_rejects_failed_diagnostic(good_policy):
    with pytest.raises(c.ContractError,match='DIAGNOSTIC_GATE_CLOSED'):
        c.policy(trace(bad_eval=True),good_policy,'magnitude')

def test_policy_rejects_forged_result(good_policy):
    with pytest.raises(c.ContractError,match='TRACE_FIELDS'):
        c.policy({'result':'diagnostic_pass','result_sha256':'0'*64},good_policy,'magnitude')

def test_causal_feature_suffix_and_offline_columns(good_policy):
    samples=copy.deepcopy(good_policy['rows'][0]['samples'])
    f=c.features(samples); cal={'thresholds':[1.0],'candidate':'magnitude'}
    choices=c.policy_selection(samples,cal)
    for x in samples: x[3]=999.; x[4]=-999.
    assert c.features(samples)==f and c.policy_selection(samples,cal)==choices
    for x in samples[512:]: x[1]=100.
    assert [a for a in c.features(samples) if a[0]<=512]==[a for a in f if a[0]<=512]
    assert c.policy_selection(samples,cal)[:576]==choices[:576]

def test_exact_boundary_thresholds():
    cc={'target-0.8':{'positives':7,'total':10},**{k:{'positives':1,'total':5} for k in c.GROUPS}}
    assert c.passed(cc)
    cc['drift-transition']['positives']=2; assert not c.passed(cc)

@pytest.mark.parametrize('kind,err',[('missing','TRACE_GRID'),('duplicate','TRACE_ROW_ID'),('seed','TRACE_ROW_ID'),('candidate','TRACE_SCOPE'),('nan','TRACE_SAMPLE'),('bool','TRACE_SAMPLE'),('short','TRACE_LENGTH'),('extra','TRACE_FIELDS'),('source','TRACE_SCOPE')])
def test_bad_trace(good,kind,err):
    v=copy.deepcopy(good)
    if kind=='missing': v['rows'].pop()
    elif kind=='duplicate': v['rows'][-1]=v['rows'][0]
    elif kind=='seed': v['rows'][0]['seed']=100
    elif kind=='candidate': v['candidate']='joint'
    elif kind=='nan': v['rows'][0]['samples'][0][0]=float('nan')
    elif kind=='bool': v['rows'][0]['samples'][0][0]=True
    elif kind=='short': v['rows'][0]['samples'].pop()
    elif kind=='extra': v['diagnostic_pass']=True
    elif kind=='source': v['scientific_sha']='0'*40
    with pytest.raises(c.ContractError,match=err): c.diagnostic(v,'magnitude')

def test_strict_json():
    for raw in (b'{"x":1,"x":2}',b'{"x":NaN}',b''):
        with pytest.raises(c.ContractError): c.strict_json(raw)

def test_historical_basis_mutation(tmp_path,monkeypatch):
    r={'reason':'review_approved_stop','error':None,'grant_revoked':True,'execution_authorized':False,'work_completion':False,'result':{'path':[{'decision':'approve','proposal':{'next_hypothesis':'test'}}]}}
    m={'reason':'post_review_approved_stop','error':None,'master_revoked':True,'execution_authorized':False,'work_completion':False,'results':{'post':{'path':[{'decision':'approve'}]}}}
    for label,v in [('RESEARCH',r),('MIXED',m)]:
        stop=c.digest(v); v['stop_sha256']=stop; raw=c.canonical(v)+b'\n'; path=tmp_path/label; path.write_bytes(raw)
        monkeypatch.setattr(c,label+'_STOP',stop); monkeypatch.setattr(c,label+'_STOP_FILE',hashlib.sha256(raw).hexdigest())
    assert c.basis(tmp_path/'RESEARCH',tmp_path/'MIXED')['status']=='candidate_only'
    (tmp_path/'MIXED').write_bytes(b'{}')
    with pytest.raises(c.ContractError,match='HISTORICAL_FILE_CHANGED'): c.basis(tmp_path/'RESEARCH',tmp_path/'MIXED')

@dataclass(frozen=True)
class Readout:
    ridge_alpha:float=.001
@dataclass(frozen=True)
class Fixed:
    seed:int=0
    readout:Readout=Readout()

def test_runner_training_order_and_evaluation_isolation():
    calls=[]; configs=[]; clean_reads=[]
    class Model:
        def __init__(self,config): self.config=config; self.n=0; calls.append(self)
        def step(self,x,target):
            assert len(x)==2 and target==2.; self.n+=1
            return SimpleNamespace(prediction=self.config.readout.ridge_alpha)
    class Stream:
        def __init__(self,config): self.config=config; self.complete=False
        def iter_training(self):
            for _ in range(c.N): yield (1.,.1),2.
            self.complete=True
        @property
        def clean_targets(self):
            assert self.complete and calls[-1].n==calls[-2].n==c.N
            clean_reads.append(self.config.seed); return [0.]*c.N
    def generate(config): configs.append(config); return Stream(config)
    for phase in ('diagnostic','policy'):
        before=len(calls); n_clean=len(clean_reads)
        out=runner.collect(phase,'joint',Model,Fixed(),lambda **x: SimpleNamespace(**x),generate)
        assert len(calls)-before==24
        assert len(clean_reads)-n_clean==(0 if phase=='diagnostic' else 12)
        assert all(x.n==c.N for x in calls[before:])
        assert out['rows'][0]['samples'][0]==([.1,2.,.001] if phase=='diagnostic' else [.1,2.,.001,.1,0.])
    assert set(x.seed for x in configs)==set(c.CAL+c.DIAG+c.POLICY)
    assert sum(x.scenario=='abrupt' for x in configs)==9


def test_policy_zero_reference_does_not_prove_benefit(good,good_policy):
    bad=copy.deepcopy(good_policy)
    for row in bad['rows']:
        if row['condition']=='clean':
            for x in row['samples']: x[4]=x[2]
    r=c.policy(good,bad,'magnitude')
    assert r['result']=='policy_fail' and not r['checks']['clean/all']


def test_runner_bad_confirmation_before_source(tmp_path,monkeypatch):
    import sys
    def forbidden(*args): pytest.fail('must not read/import or execute source')
    monkeypatch.setattr(runner,'check_source',forbidden)
    monkeypatch.setattr(sys,'argv',['runner','--phase','diagnostic','--candidate','joint','--source',str(tmp_path/'source'),'--output',str(tmp_path/'trace.json'),'--confirm','invalid'])
    with pytest.raises(c.ContractError,match='EXACT_EXECUTION_CONFIRMATION_REQUIRED'): runner.main()
    assert not (tmp_path/'trace.json').exists()


def test_runner_denies_policy_without_prior(tmp_path,monkeypatch):
    import sys
    monkeypatch.setattr(runner,'check_source',lambda *x: pytest.fail('source read'))
    monkeypatch.setattr(sys,'argv',['runner','--phase','policy','--candidate','joint','--source',str(tmp_path/'source'),'--output',str(tmp_path/'trace.json'),'--confirm','invalid'])
    with pytest.raises(c.ContractError,match='PRIOR_TRACE_REQUIRED'): runner.main()


def test_runner_no_overwrite(tmp_path,monkeypatch):
    import sys
    dest=tmp_path/'trace.json'; dest.write_bytes(b'preserve')
    monkeypatch.setattr(runner,'check_source',lambda *x: pytest.fail('source read'))
    monkeypatch.setattr(sys,'argv',['runner','--phase','diagnostic','--candidate','joint','--source',str(tmp_path/'source'),'--output',str(dest),'--confirm','invalid'])
    with pytest.raises(c.ContractError,match='OUTPUT_SCOPE'): runner.main()
    assert dest.read_bytes()==b'preserve'

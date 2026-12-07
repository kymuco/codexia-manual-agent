"""Tests of the portable runner using mock ports; no scientific campaign."""
from dataclasses import dataclass
import copy
import inspect
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import dw88_experiment_compiler_v1 as e
from tools import dw88_mixed_science_v1 as s
from tools import dw88_mixed_runner_v1 as r
from test_dw88_experiment_compiler import fake_generator


@pytest.fixture(scope='module')
def plan():
    return s.check_plan(s.c.load_json(Path(__file__).parent/'fixtures/dw88_mixed/plan.json'))


@dataclass(frozen=True)
class Readout:
    ridge_alpha: float=.001


@dataclass(frozen=True)
class Fixed:
    seed: int=0
    readout: Readout=Readout()


class MockSplit:
    def __init__(self,cfg):
        self.cfg=cfg;self.pending=False;self.steps=0;self.updates=0;self.last=0.
    def predict(self,x):
        assert not self.pending
        self.pending=True;self.steps+=1
        return self.last+self.cfg.readout.ridge_alpha
    def update(self,y):
        assert self.pending
        self.last=y;self.updates+=1;self.pending=False


@pytest.fixture(scope='module')
def collected(plan):
    return r.collect(plan,Fixed(),dict,lambda kw:fake_generator(**kw),MockSplit)


def test_exact_portable_projection():
    for name in ('check_plan','finite','mixed_data','trace_rows','section','avg','ratio','score'):
        assert inspect.getsource(getattr(e,name))==inspect.getsource(getattr(s,name))
    for name in ('PROTOCOL','SCHEMA','MODES','N','SEEDS'):
        assert getattr(e,name)==getattr(s,name)


def test_plan_fixture(plan):
    assert plan['protocol_sha256']==e.PROTOCOL
    assert plan['model_steps']==49152
    assert not plan['execution_authorized']


def test_collect_exact_budget_and_replay(plan,collected):
    trace,online,verified=collected
    assert len(trace['rows'])==6
    assert verified['model_steps']==49152
    assert verified['selector_decisions']==360
    assert all(len(x['decisions'])==60 for x in online)
    assert r.verify_online(plan,trace,online)==verified
    assert e.score(plan,trace)==s.score(plan,trace)
    assert not verified['execution_authorized']


def test_strict_pair_order(plan):
    events=[]
    class Model:
        def __init__(self,name,p):self.name=name;self.p=p
        def predict(self,x):events.append(('predict',self.name,x));return self.p
        def update(self,y):events.append(('update',self.name,y))
    class Sel(r.Selector):
        def select(self):events.append(('select',));return super().select()
        def observe(self,*args):events.append(('observe',args));super().observe(*args)
    sel=Sel(plan['selector']['thresholds'])
    def target():events.append(('target',));return .7
    def emit(v):events.append(('emit',v))
    assert r.pair_step(Model('lo',.1),Model('hi',.2),sel,(.3,.4),target,emit)==[.4,.7,.1,.2]
    assert events==[('select',),('predict','lo',(.3,.4)),('predict','hi',(.3,.4)),('emit',.1),('target',),('update','lo',.7),('update','hi',.7),('observe',(.4,.7,.1))]


def test_selector_only_past_and_held(plan):
    selector=r.Selector(plan['selector']['thresholds']);history=[];actual=[]
    for t in range(4096):
        choice=selector.select();actual.append(choice)
        y=.4 if (t//512)%2 else .001
        low=.02
        selector.observe(0.,y,low);history.append([0.,y,low,999.,-999.])
    assert actual==r.c.policy_selection(history,{'candidate':'joint','thresholds':plan['selector']['thresholds']})
    assert len(selector.history)==128 and len(selector.decisions)==60


def test_selector_rejects_invalid_order(plan):
    selector=r.Selector(plan['selector']['thresholds'])
    with pytest.raises(r.c.ContractError,match='SELECTOR_OBSERVATION'):selector.observe(0.,0.,0.)
    selector.select()
    with pytest.raises(r.c.ContractError,match='SELECTOR_PENDING'):selector.select()


def test_split_pending_and_counts():
    core=SimpleNamespace(step=lambda x:x)
    events=[]
    readout=SimpleNamespace(predict=lambda f:sum(f),update=lambda f,y:events.append((f,y)))
    m=r.Split(core,readout,lambda state,mode:state,'test')
    with pytest.raises(r.c.ContractError,match='SPLIT_UPDATE_ORDER'):m.update(1.)
    assert m.predict((1.,2.))==3.
    with pytest.raises(r.c.ContractError,match='SPLIT_PENDING'):m.predict((1.,2.))
    m.update(5.)
    assert m.steps==m.updates==1 and events==[((1.,2.),5.)]


@pytest.mark.parametrize('mutator,code',[
    (lambda x:x.pop(),'ONLINE_SCOPE'),
    (lambda x:x[0].update(seed=412),'ONLINE_IDENTITY'),
    (lambda x:x.__setitem__(1,x[0]),'ONLINE_IDENTITY'),
    (lambda x:x[0]['decisions'][0].__setitem__(1,not x[0]['decisions'][0][1]),'ONLINE_DECISION_MISMATCH'),
    (lambda x:x[0].update(output_sha256='0'*64),'ONLINE_OUTPUT_MISMATCH'),
    (lambda x:x[0].update(model_steps=8193),'ONLINE_STEP_COUNT'),
])
def test_online_tamper(plan,collected,mutator,code):
    trace,online,_=collected;x=copy.deepcopy(online);mutator(x)
    with pytest.raises(r.c.ContractError,match=code):r.verify_online(plan,trace,x)


def test_cannot_execute_via_cli(monkeypatch):
    monkeypatch.setattr('sys.argv',['runner','run'])
    with pytest.raises(SystemExit) as ex:r.main()
    assert ex.value.code==2


def test_source_pin_blob():
    assert r.blob(b'hello\n')=='ce013625030ba8dba906f756967f9e9ca394464a'
    assert len(r.EXTRA_BLOBS)==5


def test_audit_seed_not_scientific():
    assert r.AUDIT_SEED not in (*r.c.CAL,*r.c.DIAG,*r.c.POLICY,*s.SEEDS)
    assert r.AUDIT_N>128


def test_facade_equivalence_audit_uses_only_fixture():
    seen=[]
    class Numeric:
        def __init__(self,cfg):
            seen.append(cfg);self.state=SimpleNamespace(samples_seen=0,activations=0.,fast_trace=0.,mid_trace=0.,slow_trace=0.);self.last=0.
        def step(self,x):
            self.state.samples_seen+=1
            self.state.activations=sum(x);self.state.fast_trace=x[0];self.state.mid_trace=x[1];self.state.slow_trace=sum(x)/2
            return self.state
        def predict(self,f):return f+self.last
        def update(self,f,y):self.last=y
        def snapshot(self):return SimpleNamespace(schema_version=1,name='mock',state={'last':self.last})
    def split(cfg):
        m=Numeric(cfg);return r.Split(m,m,lambda state,mode:state.activations,'test')
    class Facade:
        def __init__(self,cfg):self._core=self._readout=Numeric(cfg)
        @property
        def samples_seen(self):return self._core.state.samples_seen
        def step(self,x,target):
            f=self._core.step(x).activations;p=self._readout.predict(f);self._readout.update(f,target)
            return SimpleNamespace(prediction=p)
    np=SimpleNamespace(array_equal=lambda a,b:a==b)
    out=r.facade_audit(Facade,Fixed(),split,np)
    assert out['model_steps']==640 and len(seen)==4
    assert {v.seed for v in seen}=={r.AUDIT_SEED}
    assert {v.readout.ridge_alpha for v in seen}=={.001,.1}
    class Wrong(Facade):
        def step(self,x,target):return SimpleNamespace(prediction=12345.)
    with pytest.raises(r.c.ContractError,match='AUDIT_PREDICTION_EQUIVALENCE'):
        r.facade_audit(Wrong,Fixed(),split,np)


def test_source_tree_rejects_extra_or_modified_file(tmp_path,monkeypatch):
    rel='src/adaptive_reservoir/example.py';f=tmp_path/rel;f.parent.mkdir(parents=True);f.write_bytes(b'example')
    oid=r.blob(b'example')
    monkeypatch.setattr(r.old,'check_source',lambda x:tmp_path)
    monkeypatch.setattr(r.old,'BLOBS',{rel:oid});monkeypatch.setattr(r,'EXTRA_BLOBS',{})
    monkeypatch.setattr(r.subprocess,'check_output',lambda *a,**k:f'100644 blob {oid}\t{rel}\0'.encode())
    assert r.check_source(tmp_path)==(tmp_path,{rel:oid})
    extra=f.parent/'extra.py';extra.write_bytes(b'extra')
    with pytest.raises(r.c.ContractError,match='SOURCE_EXTRA_FILE'):r.check_source(tmp_path)
    extra.unlink();f.write_bytes(b'modified')
    with pytest.raises(r.c.ContractError,match='SOURCE_TREE_BLOB'):r.check_source(tmp_path)



def test_audit_candidate_exact_scope_and_no_campaign(tmp_path):
    import os
    from tools import dw88_mixed_audit_bundle_v1 as b
    stop=s.c.load_json(Path(os.environ['DW88_REVIEWED_STOP']))
    dest=tmp_path/'candidate';record=b.build(stop,dest)
    assert len(record['files'])==4 and record['implementation_fixture_model_steps']==640
    assert record['campaign_model_steps']==0 and record['execution_authorized'] is False
    for f in record['files']:
        raw=(dest/f['path']).read_bytes();assert len(raw)==f['size'] and b.sha(raw)==f['sha256']
    w=(dest/b.WORKFLOW).read_text()
    assert 'workflow_dispatch' not in w and 'pull_request_target' not in w
    assert "'runner', 'audit'" in w and 'collect(' not in w
    assert 'contents: read' in w and 'GH_TOKEN' not in w and 'persist-credentials: false' in w
    assert 'python-version: \'3.11.9\'' in w and 'numpy==1.26.4' in w
    assert all(h in w for h in b.PRIOR.values())
    for f in record['files']:
        if f['path']!=b.WORKFLOW:assert f['sha256'] in w
    assert s.c.digest({k:v for k,v in record.items() if k!='candidate_sha256'})==record['candidate_sha256']
    with pytest.raises(s.c.ContractError,match='AUDIT_CANDIDATE_EXISTS'):b.build(stop,dest)

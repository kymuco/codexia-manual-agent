"""DW8.8.2B: reviewed-plan scientific adapter, not an authority or sandbox.
Only audit/verification CLI is exposed. Campaign collection requires a later host
admission and independent implementation review. No network or dispatch here.
"""
import argparse
from dataclasses import replace
from hashlib import sha1, sha256
import json
from pathlib import Path
import subprocess
import sys

from tools import dw87e_regime_campaign_v1 as c
from tools import dw87e_regime_trace_runner_v1 as old
from tools import dw88_mixed_science_v1 as s

require = c.require
AUDIT_SEED = 880001  # implementation fixture only, never a campaign seed
AUDIT_N = 160
EXTRA_BLOBS = {
    'src/adaptive_reservoir/core/reservoir.py': 'c01269da27f108aa052b898007cdb1683f705687',
    'src/adaptive_reservoir/features/__init__.py': '0aaeb6e62b158e5a74b44fa8af1170d8d367d003',
    'src/adaptive_reservoir/features/modes.py': 'a24317f4ef80d9534f3907029949e16df540bc0e',
    'src/adaptive_reservoir/readout/factory.py': '3120e81da365ba91a3513fb1e518ae0bbc84d8e0',
    'src/adaptive_reservoir/channels/calculator.py': 'f66a7461cf272a1d478b8d1a806464352e1c5568',
}


def blob(raw):
    return sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()


def check_source(root):
    """Verify pinned source plus every tracked package file; reject extra files.
    A trusted interpreter/process is assumed, not protection from hostile OS.
    """
    root = old.check_source(root)
    prefix = 'src/adaptive_reservoir/'
    raw = subprocess.check_output(['git','-C',str(root),'ls-tree','-r','-z','HEAD','--',prefix],timeout=30)
    seen = {}
    for entry in raw.split(b'\0'):
        if not entry:
            continue
        meta, name = entry.split(b'\t',1)
        mode, kind, oid = meta.decode('ascii').split()
        name = name.decode('utf-8')
        require(mode in ('100644','100755') and kind=='blob' and name.startswith(prefix), 'SOURCE_TREE_ENTRY')
        f = root/name
        require(f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(root), 'SOURCE_TREE_PATH')
        require(not any(p.is_symlink() for p in f.parents if p != root and p.is_relative_to(root)), 'SOURCE_TREE_SYMLINK')
        require(blob(f.read_bytes()) == oid, 'SOURCE_TREE_BLOB:'+name)
        seen[name]=oid
    for name, oid in {**old.BLOBS, **EXTRA_BLOBS}.items():
        require(seen.get(name)==oid,'SOURCE_PIN:'+name)
    package=root/prefix
    for f in package.rglob('*'):
        require(not f.is_symlink(),'SOURCE_EXTRA_SYMLINK')
        if f.is_file():
            require(f.relative_to(root).as_posix() in seen,'SOURCE_EXTRA_FILE:'+f.name)
    return root, seen


def frozen_api(root):
    # No preloaded adaptive modules; no pyc creation in the frozen source.
    require(not any(k=='adaptive_reservoir' or k.startswith('adaptive_reservoir.') for k in sys.modules),'PRELOADED_SOURCE')
    sys.dont_write_bytecode=True
    facade, fixed, config, generator = old.api(root)
    from adaptive_reservoir.core.reservoir import ReservoirCore
    from adaptive_reservoir.features import extract_features
    from adaptive_reservoir.readout.factory import create_readout
    import numpy as np
    for k, mod in tuple(sys.modules.items()):
        if k=='adaptive_reservoir' or k.startswith('adaptive_reservoir.'):
            require(Path(mod.__file__).resolve().is_relative_to(root/'src/adaptive_reservoir'),'MODULE_ORIGIN:'+k)
    def split(cfg):
        core=ReservoirCore.from_config(cfg)
        features=extract_features(core.state,cfg.feature_mode)
        readout=create_readout(config=cfg.readout,feature_dim=int(features.size),dtype=cfg.dtype)
        return Split(core,readout,extract_features,cfg.feature_mode)
    return facade,fixed,config,generator,split,np


class Split:
    """Same frozen core/features/readout path, excluding facade-only diagnostics.
    One core advance, one predict and one supervised update per sample.
    No target parameter is accepted until after prediction.
    """
    def __init__(self,core,readout,extract,mode):
        self.core,self.readout,self.extract,self.mode=core,readout,extract,mode
        self.pending=None
        self.steps=0
        self.updates=0

    def predict(self,x):
        require(self.pending is None,'SPLIT_PENDING_UPDATE')
        state=self.core.step(x)
        self.steps+=1
        self.pending=self.extract(state,self.mode)
        value=float(self.readout.predict(self.pending))
        require(s.finite(value),'PREDICTION_NONFINITE')
        return value

    def update(self,y):
        require(self.pending is not None and s.finite(y),'SPLIT_UPDATE_ORDER')
        self.readout.update(self.pending,y)
        self.updates+=1
        self.pending=None


class Selector:
    """Receives only previous low-alpha observations, never schedule/seed/clean y."""
    def __init__(self,thresholds):
        self.thresholds=tuple(thresholds)
        self.history=[]
        self.high=False
        self.next_t=0
        self.open=False
        self.decisions=[]

    def select(self):
        require(not self.open,'SELECTOR_PENDING_OBSERVATION')
        t=self.next_t
        if t in c.TIMES:
            require(len(self.history)==c.WINDOW,'SELECTOR_HISTORY')
            self.high=c.classify(c.feature(self.history),self.thresholds,'joint')
            self.decisions.append([t,self.high])
        self.open=True
        return self.high

    def observe(self,delta,y,low):
        require(self.open and all(s.finite(z) for z in (delta,y,low)),'SELECTOR_OBSERVATION')
        self.history.append([delta,y,low])
        self.history=self.history[-c.WINDOW:]
        self.open=False
        self.next_t+=1


def pair_step(low,high,selector,x,target,emit):
    """Strict order: select, both predictions, emit, read target, both updates."""
    choice=selector.select()
    lo=low.predict(x)
    hi=high.predict(x)
    emit(hi if choice else lo)
    y=float(target())
    require(s.finite(y),'TARGET_NONFINITE')
    low.update(y)
    high.update(y)
    selector.observe(x[1],y,lo)
    return [x[1],y,lo,hi]


def generator_audit(config,generate,np):
    """Check frozen RNG streams/scaling on an implementation-only fixture."""
    seed=AUDIT_SEED; n=4096; h=13
    def rng(i):return np.random.Generator(np.random.PCG64(np.random.SeedSequence([seed,i])))
    phases=rng(1).uniform(0,2*np.pi,size=2)
    t=np.arange(n+h,dtype=np.float64)
    latent=np.tanh(.65*np.sin(.071*t+phases[0])+.25*np.sin(.017*t+phases[1]))
    scale=float(np.std(latent[h:h+2048]))
    idx=np.arange(h,h+n)
    clean=np.tanh(.75*latent[idx-3]+.25*latent[idx-4])
    inoise=rng(2).standard_normal(n+h); tnoise=rng(3).standard_normal(n)
    for i,y in ((0.,0.),(.8,0.),(0.,.8)):
        stream=generate(config(seed=seed,n_samples=n,drift_at=2048,delay_before=3,delay_after=12,
                               scenario='stationary',signal_kind='sinusoidal',input_noise=i,target_noise=y))
        observed=latent+i*scale*inoise
        train=clean+y*scale*tnoise
        require(stream.history_size==h and stream.reference_scale==scale,'AUDIT_GENERATOR_SCALE')
        for a,b in ((stream.latent_signal,latent),(stream.clean_targets,clean),
                    (stream.observed_signal,observed),(stream.training_targets,train),
                    (stream.inputs,np.column_stack((observed[h:],observed[h:]-observed[h-1:-1])))):
            require(np.array_equal(a,b),'AUDIT_GENERATOR_ARRAY')
    return dict(seed=seed,streams=3,samples=n,model_steps=0)


def facade_audit(facade,fixed,split,np):
    """Compare prediction and numeric state across the sliding-window rollover.
    Four short trajectories on a noncampaign fixture; no campaign results.
    """
    for alpha in c.ALPHAS:
        cfg=replace(fixed,seed=AUDIT_SEED,readout=replace(fixed.readout,ridge_alpha=alpha))
        direct=split(cfg); ref=facade(cfg)
        for t in range(AUDIT_N):
            x=(float((t%17-8)/8),float((t%7-3)/4))
            y=float((t%13-6)/7)
            pred=direct.predict(x)
            actual=ref.step(x,target=y).prediction
            require(pred==float(actual),'AUDIT_PREDICTION_EQUIVALENCE')
            direct.update(y)
            for field in ('activations','fast_trace','mid_trace','slow_trace'):
                require(np.array_equal(getattr(direct.core.state,field),getattr(ref._core.state,field)), 'AUDIT_CORE_EQUIVALENCE')
            a,b=direct.readout.snapshot(),ref._readout.snapshot()
            require((a.schema_version,a.name,a.state)==(b.schema_version,b.name,b.state),'AUDIT_READOUT_EQUIVALENCE')
            require(direct.core.state.samples_seen==ref.samples_seen==t+1,'AUDIT_STEP_COUNT')
        require(direct.steps==direct.updates==AUDIT_N,'AUDIT_UPDATE_COUNT')
    return dict(seed=AUDIT_SEED,model_steps=4*AUDIT_N,samples_per_trajectory=AUDIT_N,alphas=list(c.ALPHAS))


def audit(plan,root):
    s.check_plan(plan)
    root,tree=check_source(root)
    facade,fixed,config,generate,split,np=frozen_api(root)
    g=generator_audit(config,generate,np)
    f=facade_audit(facade,fixed,split,np)
    require(check_source(root)[1]==tree,'SOURCE_CHANGED')
    out=dict(schema='codexia.dw88.implementation-audit.v1',protocol_sha256=s.PROTOCOL,
             frozen_source=c.FROZEN,source_tree_sha256=c.digest(tree),source_files=len(tree),
             generator=g,facade=f,helper_sha256={Path(m.__file__).name:sha256(Path(m.__file__).read_bytes()).hexdigest()
                 for m in (c,old,s,sys.modules[__name__])},python='.'.join(map(str,sys.version_info[:3])),numpy=np.__version__,
             campaign_model_steps=0,execution_authorized=False,scientific_validity_verified=False,
             implementation_review_required=True)
    return dict(out,audit_sha256=c.digest(out))


def collect(plan,fixed,config,generate,split):
    """Trusted future host port: no authorization or external side effects.
    Never exposed as CLI. Full campaign only, no retries or retuning.
    """
    s.check_plan(plan); rows=[]; online=[]; total=0
    for i in range(2):
        for seed in s.SEEDS:
            xs,ys,clean=s.mixed_data(plan,i,seed,config,generate)
            low,high=[split(replace(fixed,seed=seed,readout=replace(fixed.readout,ridge_alpha=a))) for a in c.ALPHAS]
            selector=Selector(plan['selector']['thresholds']);samples=[];output=[]
            for t,x in enumerate(xs):
                row=pair_step(low,high,selector,x,lambda:ys[t],output.append)
                samples.append(row)
            require(low.steps==low.updates==high.steps==high.updates==s.N,'MODEL_STEP_COUNT')
            total+=low.steps+high.steps
            for row,truth in zip(samples,clean,strict=True): row.append(truth)
            rows.append(dict(schedule=i,seed=seed,samples=samples))
            online.append(dict(schedule=i,seed=seed,decisions=selector.decisions,
                               output_sha256=c.digest(output),model_steps=2*s.N))
    require(total==plan['model_steps'],'MODEL_STEP_BUDGET')
    trace=dict(schema=s.SCHEMA,protocol_sha256=s.PROTOCOL,rows=rows)
    verification=verify_online(plan,trace,online)
    return trace,online,verification


def verify_online(plan,trace,online):
    rows=s.trace_rows(plan,trace)
    require(type(online) is list and len(online)==6,'ONLINE_SCOPE')
    found=set(); total=0
    for item in online:
        require(type(item) is dict and set(item)=={'schedule','seed','decisions','output_sha256','model_steps'},'ONLINE_ROW')
        i,seed=item['schedule'],item['seed']
        require(type(i) is int and type(seed) is int and (i,seed) in rows and (i,seed) not in found,'ONLINE_IDENTITY')
        found.add((i,seed));samples=rows[i,seed]
        selected=c.policy_selection(samples,{'candidate':'joint','thresholds':plan['selector']['thresholds']})
        expected=[[t,selected[t]] for t in c.TIMES]
        require(c.canonical(item['decisions'])==c.canonical(expected),'ONLINE_DECISION_MISMATCH')
        output=[v[3 if selected[t] else 2] for t,v in enumerate(samples)]
        require(item['output_sha256']==c.digest(output),'ONLINE_OUTPUT_MISMATCH')
        require(type(item['model_steps']) is int and item['model_steps']==8192,'ONLINE_STEP_COUNT')
        total+=item['model_steps']
    require(total==49152,'ONLINE_BUDGET')
    return dict(model_steps=total,selector_decisions=360,online_sha256=c.digest(online),
                trace_sha256=c.digest(trace),execution_authorized=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('audit','verify'))
    p.add_argument('--plan',required=True,type=Path)
    p.add_argument('--source',type=Path);p.add_argument('--trace',type=Path);p.add_argument('--online',type=Path)
    a=p.parse_args();plan=s.check_plan(c.load_json(a.plan))
    if a.action=='audit':
        require(a.source is not None and a.trace is None and a.online is None,'AUDIT_SCOPE')
        print(json.dumps(audit(plan,a.source),indent=2));print('DW88_IMPLEMENTATION_AUDIT_PASS; CAMPAIGN_MODEL_STEPS=0; NO_AUTHORITY')
    else:
        require(a.source is None and a.trace is not None and a.online is not None,'VERIFY_SCOPE')
        trace=c.load_json(a.trace);online=c.load_json(a.online)
        print(json.dumps(dict(online=verify_online(plan,trace,online),score=s.score(plan,trace)),indent=2))
        print('DW88_TRACE_VERIFIED; NO_AUTHORITY')


if __name__=='__main__': main()

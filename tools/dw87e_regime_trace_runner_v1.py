"""Trusted scientific trace collector candidate for separately reviewed workflow.
No API calls, model-generated Python or authority issuance. Not a sandbox.
Not invoked by installation/preflight. Use only an approved frozen checkout.
"""
import argparse
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
from hashlib import sha1, sha256
from tools import dw87e_regime_campaign_v1 as c

BLOBS={
    'src/adaptive_reservoir/benchmarks/temporal_drift_noise.py':'00318a63c31343085744d003b732a1b491f86690',
    'src/adaptive_reservoir/benchmarks/tdnr_experiment.py':'9fb93ccb2fd1ca38c3805cf51626a914ea5a408f',
    'src/adaptive_reservoir/core/adaptive_reservoir.py':'86b3fe79e73421106ee33cc156d0f7c8b54d00ad',
    'src/adaptive_reservoir/readout/sliding_ridge.py':'8fb7d248c71073c87fea98ed318bc95667bab91a',
}

def check_source(root):
    root=Path(root).resolve(strict=True)
    def git(*args): return subprocess.check_output(['git','-C',str(root),*args],timeout=30)
    c.require(Path(git('rev-parse','--show-toplevel').decode().strip()).resolve()==root,'SOURCE_ROOT')
    c.require(git('rev-parse','HEAD').decode().strip()==c.FROZEN,'SOURCE_SHA')
    c.require(not git('status','--porcelain','--untracked-files=all'),'DIRTY_SOURCE')
    for path,expected in BLOBS.items():
        f=root/path; data=f.read_bytes()
        c.require(f.is_file() and not f.is_symlink() and sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()==expected,'SOURCE_BLOB:'+path)
    return root

def api(root):
    c.require(sys.version_info[:3]==(3,11,9),'PYTHON_VERSION')
    import numpy as np
    c.require(np.__version__=='1.26.4','NUMPY_VERSION')
    src=(root/'src').resolve(); sys.path.insert(0,str(src))
    import adaptive_reservoir as ar
    from adaptive_reservoir.benchmarks import tdnr_experiment as ex, temporal_drift_noise as stream
    for mod in (ar,ex,stream):
        c.require(Path(mod.__file__).resolve().is_relative_to(src),'MODULE_ORIGIN')
    fixed=ex.FIXED_RESERVOIR
    c.require((fixed.n_cells,fixed.input_dim,fixed.topology,fixed.feature_mode,fixed.dtype,fixed.readout.name,fixed.readout.ridge_alpha,fixed.readout.window_size,fixed.readout.update_interval)==(96,2,'ring_shortcuts','multi_raw','float64','sliding_ridge',.001,128,1),'FROZEN_RESERVOIR_CONFIG')
    return ar.AdaptiveReservoir, fixed, stream.TemporalDriftNoiseConfig, stream.generate_temporal_drift_noise_stream

def collect(phase,candidate,model_factory,fixed,config_factory,generate):
    """Collect parallel control predictions; never pass clean labels to models.
    Injection is for offline tests/trusted deployment, not an admission API.
    """
    c.require(phase in ('diagnostic','policy') and candidate in c.CANDIDATES,'COLLECTION_SCOPE')
    rows=[]; settings=c.contract()['conditions']
    seeds=c.CAL+c.DIAG if phase=='diagnostic' else c.POLICY
    for seed in seeds:
        for condition in c.CONDITIONS:
            config=config_factory(seed=seed,n_samples=c.N,drift_at=c.DRIFT,delay_before=3,delay_after=12,signal_kind='sinusoidal',**settings[condition])
            stream=generate(config)
            low=model_factory(replace(fixed,seed=seed,readout=replace(fixed.readout,ridge_alpha=c.ALPHAS[0])))
            high=model_factory(replace(fixed,seed=seed,readout=replace(fixed.readout,ridge_alpha=c.ALPHAS[1]))) if phase=='policy' else None
            samples=[]
            for x,y in stream.iter_training():
                x=tuple(float(z) for z in x); y=float(y)
                c.require(len(x)==2,'INPUT_DIM')
                # Exact frozen facade predicts before supervised update.
                row=[x[1],y,float(low.step(x,target=y).prediction)]
                if high is not None: row.append(float(high.step(x,target=y).prediction))
                samples.append(row)
                c.require(len(samples)<=c.N,'COLLECTION_OVERFLOW')
            c.require(len(samples)==c.N,'COLLECTION_LENGTH')
            if high is not None:
                clean=stream.clean_targets
                c.require(len(clean)==c.N,'CLEAN_LENGTH')
                for row,y in zip(samples,clean): row.append(float(y))
            rows.append(dict(seed=seed,condition=condition,samples=samples))
    out=dict(schema=c.SCHEMA,protocol_sha256=c.protocol_sha(),phase=phase,candidate=candidate,scientific_sha=c.FROZEN,rows=rows)
    c.validate_trace(out,phase,candidate)
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--phase',choices=('diagnostic','policy'),required=True); p.add_argument('--candidate',choices=c.CANDIDATES,required=True)
    p.add_argument('--source',type=Path,required=True); p.add_argument('--output',type=Path,required=True)
    p.add_argument('--diagnostic-trace',type=Path); p.add_argument('--confirm',required=True)
    a=p.parse_args(); output=a.output.resolve()
    c.require(not output.exists() and not output.is_relative_to(a.source.resolve()),'OUTPUT_SCOPE')
    diag=None; prior='none'
    if a.phase=='policy':
        c.require(a.diagnostic_trace is not None,'PRIOR_TRACE_REQUIRED'); diag=c.load_json(a.diagnostic_trace)
        d=c.diagnostic(diag,a.candidate); c.require(d['result']=='diagnostic_pass','DIAGNOSTIC_GATE_CLOSED'); prior=d['result_sha256']
    else: c.require(a.diagnostic_trace is None,'UNEXPECTED_PRIOR_TRACE')
    c.require(a.confirm=='RUN-AR-DIAG-01:'+a.phase+':'+a.candidate+':'+c.protocol_sha()+':'+prior,'EXACT_EXECUTION_CONFIRMATION_REQUIRED')
    root=check_source(a.source)
    trace=collect(a.phase,a.candidate,*api(root)); check_source(root)
    data=c.canonical(trace)+b'\n'; c.require(len(data)<=c.MAX_TRACE_BYTES,'TRACE_SIZE')
    with output.open('xb') as f: f.write(data)
    result=c.diagnostic(trace,a.candidate) if a.phase=='diagnostic' else c.policy(diag,trace,a.candidate)
    print('TRACE_SHA256='+sha256(data).hexdigest()); print('RESULT_SHA256='+result['result_sha256']); print('RESULT='+result['result'])

if __name__=='__main__': main()

"""Parameterized collection and replay for the short-episode candidate.
Uses the existing audited split model and causal selector unchanged. No CLI,
no live dispatch or authorization. Trusted caller must enforce source pins,
independent implementation review and approved experiment budget.
"""
from dataclasses import replace
from math import isfinite
from tools import dw89_short_protocol_v1 as s
from tools import dw88_mixed_runner_v1 as old_runner
from tools import dw88_mixed_science_v1 as old_science
from tools import dw87e_regime_campaign_v1 as c
from tools.dw89_program_v1 import require
N=s.N
MODES=s.MODES
finite=old_science.finite

def mixed_data(plan, schedule, seed, config_factory, generate):
    """Compose the frozen full-length stationary streams by masks; no training.

    The clean prefix includes generator history. At boundaries recompute delta
    from the actual previous mixed observation, never splice precomputed deltas.
    Return observed training inputs and targets separately from clean truth.
    The supplied ports must be the reviewed frozen generator in a live caller.
    """
    s.check_plan(plan)
    require(type(schedule) is int and schedule in (0, 1) and type(seed) is int and
            seed in plan['seeds'], 'DATA_SCOPE')
    kw = dict(seed=seed, n_samples=N, drift_at=2048, delay_before=3,
              delay_after=12, scenario='stationary', signal_kind='sinusoidal')
    streams = [generate(config_factory(**kw, input_noise=i, target_noise=y))
               for i, y in ((0., 0.), (.8, 0.), (0., .8))]
    base, inp, target = streams
    h = base.history_size
    require(type(h) is int and h == 13, 'GENERATOR_HISTORY')
    def values(a, length):
        v = [float(z) for z in a]
        require(len(v) == length and all(finite(z) for z in v), 'GENERATOR_ARRAY')
        return v
    latent = values(base.latent_signal, h + N)
    clean = values(base.clean_targets, N)
    for stream in streams:
        require(stream.history_size == h and values(stream.latent_signal, h+N) == latent and
                values(stream.clean_targets, N) == clean and stream.reference_scale == base.reference_scale,
                'GENERATOR_ALIGNMENT')
    observed = [values(s.observed_signal, h+N) for s in streams]
    training = [values(s.training_targets, N) for s in streams]
    require(observed[0] == observed[2] == latent and training[0] == training[1] == clean and
            isfinite(float(base.reference_scale)) and base.reference_scale > 0,
            'GENERATOR_COMPONENT_ISOLATION')
    xs, ys = [], []
    prev = latent[h-1]
    for seg in plan['schedules'][schedule]:
        idx = MODES.index(seg['mode'])
        for t in range(seg['start'], seg['end']):
            cur = observed[idx][h+t]
            xs.append((cur, cur-prev)); ys.append(training[idx][t]); prev = cur
    require(len(xs) == len(ys) == N, 'DATA_LENGTH')
    return xs, ys, clean


def collect(plan,fixed,config,generate,split):
    """Trusted future host port: no authorization or external side effects.
    Never exposed as CLI. Full campaign only, no retries or retuning.
    """
    s.check_plan(plan); rows=[]; online=[]; total=0
    for i in range(2):
        for seed in plan['seeds']:
            xs,ys,clean=mixed_data(plan,i,seed,config,generate)
            low,high=[split(replace(fixed,seed=seed,readout=replace(fixed.readout,ridge_alpha=a))) for a in c.ALPHAS]
            selector=old_runner.Selector(plan['selector']['thresholds']);samples=[];output=[]
            for t,x in enumerate(xs):
                row=old_runner.pair_step(low,high,selector,x,lambda:ys[t],output.append)
                samples.append(row)
            require(low.steps==low.updates==high.steps==high.updates==s.N,'MODEL_STEP_COUNT')
            total+=low.steps+high.steps
            for row,truth in zip(samples,clean,strict=True): row.append(truth)
            rows.append(dict(schedule=i,seed=seed,samples=samples))
            online.append(dict(schedule=i,seed=seed,decisions=selector.decisions,
                               output_sha256=c.digest(output),model_steps=2*s.N))
    require(total==plan['model_steps'],'MODEL_STEP_BUDGET')
    trace=dict(schema='codexia.dw89.short-trace.v1',protocol_sha256=plan['protocol_sha256'],rows=rows)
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


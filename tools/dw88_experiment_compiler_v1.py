"""DW8.8.2A: exact reviewed protocol admission, mixed-data adapter and trace scorer.
Planning/evaluation only. No model construction, training, dispatch or publication CLI.
Injected generator is trusted application code, not an execution authority or sandbox.
"""
import argparse
import json
from math import fsum, isfinite
from pathlib import Path

from tools import dw87e_regime_campaign_v1 as c
from tools import dw88_revision_repair_v1 as repair

STOP = 'b3713671e195057da167c845e7c9ce052489fd6dcc2fcd2305be34ae16733d16'
PROTOCOL = '18d73069b7d79c0b0c640457571fe1b1abf91c4b0a7c01bae5d851dd271cdd28'
REPAIR = '0c348f6f1367acf24443d7b207aa16e2f74ac0121fdb2c3bb363cda274b0d6ae'
RESPONSE = 'e79d15678737343aab078b7b3e351ade9daeec642dbf6109f0d0d3b0047faa99'
SCHEMA = 'codexia.dw88.mixed-trace.v1'
MODES = ('clean', 'input-0.8', 'target-0.8')
N = 4096
SEEDS = (409, 410, 411)
require = c.require


def accepted(stop):
    """Authenticate the exact historical export against pinned digests, not a live grant."""
    require(type(stop) is dict and stop.get('stop_sha256') == STOP and
            c.digest({k: v for k, v in stop.items() if k != 'stop_sha256'}) == STOP,
            'REVIEWED_STOP_CHANGED')
    require(stop['reason'] == 'reviewed_protocol' and stop['error'] is None and
            stop['native']['revoked'] is True and stop['native']['send_admissions'] == 1 and
            stop['max_dispatches'] == 0 and stop['execution_authorized'] is False,
            'REVIEWED_STOP_SCOPE')
    r = stop['result']; x = r['repair']; t = r['receipt']['turn']
    require(repair.repair(x['request'], x['original_response_text']) == x and
            x['repair_sha256'] == REPAIR, 'REPAIR_CHANGED')
    require(repair.n.sha(t['response_text']) == t['response_sha256'] == RESPONSE and
            repair.Provider(x).review(t['response_text']) == r['review'] and
            r['review']['decision'] == 'approve' and r['admitted_for_execution'] is False,
            'REVIEW_CHANGED')
    return check_plan(x['compiled_protocol'])


def check_plan(p):
    require(type(p) is dict and p.get('protocol_sha256') == PROTOCOL and
            c.digest({k: v for k, v in p.items() if k != 'protocol_sha256'}) == PROTOCOL,
            'PROTOCOL_CHANGED')
    require(p['model_steps'] == 49152 and p['execution_authorized'] is False and
            p['scientific_validity_verified'] is False and p['seeds'] == list(SEEDS),
            'PROTOCOL_SCOPE')
    return p


def finite(x):
    return type(x) in (int, float) and isfinite(x)


def mixed_data(plan, schedule, seed, config_factory, generate):
    """Compose the frozen full-length stationary streams by masks; no training.

    The clean prefix includes generator history. At boundaries recompute delta
    from the actual previous mixed observation, never splice precomputed deltas.
    Return observed training inputs and targets separately from clean truth.
    The supplied ports must be the reviewed frozen generator in a live caller.
    """
    check_plan(plan)
    require(type(schedule) is int and schedule in (0, 1) and type(seed) is int and
            seed in SEEDS, 'DATA_SCOPE')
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
    for s in streams:
        require(s.history_size == h and values(s.latent_signal, h+N) == latent and
                values(s.clean_targets, N) == clean and s.reference_scale == base.reference_scale,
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


def trace_rows(plan, trace):
    check_plan(plan)
    require(type(trace) is dict and set(trace) == {'schema', 'protocol_sha256', 'rows'} and
            trace['schema'] == SCHEMA and trace['protocol_sha256'] == PROTOCOL and
            type(trace['rows']) is list and len(trace['rows']) == 6, 'TRACE_SCOPE')
    out = {}
    for row in trace['rows']:
        require(type(row) is dict and set(row) == {'schedule', 'seed', 'samples'}, 'TRACE_ROW')
        i, seed = row['schedule'], row['seed']
        require(type(i) is int and i in (0,1) and type(seed) is int and seed in SEEDS and
                (i,seed) not in out, 'TRACE_IDENTITY')
        samples = row['samples']
        require(type(samples) is list and len(samples) == N, 'TRACE_LENGTH')
        for v in samples:
            require(type(v) is list and len(v) == 5 and all(finite(z) for z in v), 'TRACE_SAMPLE')
        out[i,seed] = samples
    return out


def section(samples, selected, intervals):
    # Score sample ranges, not only selector decision times. No interval weighting
    # across different seeds: within-seed concatenate first, then average seeds.
    ix = [t for a,b in intervals for t in range(a,b)]
    require(bool(ix), 'MAE_DENOMINATOR')
    truth = [samples[t][4] for t in ix]
    return {name: c.errors([samples[t][col if col else (3 if selected[t] else 2)]
                            for t in ix], truth)['mae']
            for name,col in (('low',2),('high',3),('adaptive',0))}


def avg(rows):
    require(len(rows) == 3, 'SEED_DENOMINATOR')
    return {k: fsum(r[k] for r in rows)/3 for k in ('low','high','adaptive')}


def ratio(v, comparator, limit):
    return v[comparator] > 0 and v['adaptive'] <= limit*v[comparator]


def score(plan, trace):
    """Replay exact frozen classifier; trace arithmetic is not source provenance."""
    rows = trace_rows(plan, trace)
    cal = {'candidate':'joint','thresholds':plan['selector']['thresholds']}
    g = plan['gate']; per_seed=[]; aggregates=[]; boundaries=[]; checks={}
    for i, schedule in enumerate(plan['schedules']):
        directions = sorted({(a['mode'],b['mode']) for a,b in zip(schedule,schedule[1:])})
        by_mode = {m:[] for m in MODES}; by_direction = {d:[] for d in directions}
        recovered = [[] for _ in schedule[1:]]
        for seed in SEEDS:
            samples = rows[i,seed]; selected = c.policy_selection(samples, cal)
            steady=[]; transition=[]; segments=[]
            for m in MODES:
                ranges=[(s['steady_start'],s['end']) for s in schedule if s['mode']==m]
                ts=[t for a,b in ranges for t in range(a,b,c.STRIDE)]
                require(bool(ts),'DECISION_DENOMINATOR')
                v=dict(mode=m, positives=sum(selected[t] for t in ts),total=len(ts),
                       mae=section(samples,selected,ranges))
                by_mode[m].append(v); steady.append(v)
            for d in directions:
                ranges=[(b['start'],b['start']+192) for a,b in zip(schedule,schedule[1:])
                        if (a['mode'],b['mode'])==d]
                v=dict(direction=list(d),mae=section(samples,selected,ranges))
                by_direction[d].append(v); transition.append(v)
            for j,s in enumerate(schedule[1:]):
                b=s['start']; correct=s['mode']=='target-0.8'
                ts=list(range(b,s['end'],c.STRIDE)); good=[selected[t]==correct for t in ts]
                first=next((t-b for t,ok in zip(ts,good) if ok),None)
                sustained=next((t-b for q,t in enumerate(ts) if all(good[q:])),None)
                offsets=[selected[b+k]==correct for k in (192,256)]
                v=dict(seed=seed,boundary=b,from_mode=schedule[j]['mode'],to_mode=s['mode'],
                       correct_offsets=offsets,both_correct=all(offsets),first_correct=first,
                       sustained_recovery=sustained,
                       transition_mae=section(samples,selected,[(b,b+192)]),
                       steady_mae=section(samples,selected,[(s['steady_start'],s['end'])]),
                       steady_positives=sum(selected[t] for t in range(s['steady_start'],s['end'],c.STRIDE)),
                       steady_total=len(range(s['steady_start'],s['end'],c.STRIDE)))
                recovered[j].append(v); segments.append(v)
            per_seed.append(dict(schedule=i,seed=seed,steady=steady,transition=transition,boundaries=segments))
        for m, rr in by_mode.items():
            rate=fsum(v['positives']/v['total'] for v in rr)/3
            a=avg([v['mae'] for v in rr]); key=f'{i}/steady/{m}'
            target=m=='target-0.8'
            checks[key+'/rate']=rate>=g['target_recall_min'] if target else rate<=g['negative_fpr_max']
            checks[key+'/low']=ratio(a,'low',g['target_mae_low_ratio_max'] if target else g['negative_mae_low_ratio_max'])
            if target:
                checks[key+'/high']=ratio(a,'high',g['target_mae_high_ratio_max'])
                checks[key+'/seed_improvement']=sum(v['mae']['adaptive']<v['mae']['low'] for v in rr)>=g['target_seed_improvement_min']
            aggregates.append(dict(schedule=i,mode=m,rate=rate,mae=a))
        for d, rr in by_direction.items():
            a=avg([v['mae'] for v in rr]); checks[f'{i}/transition/{d[0]}/{d[1]}']=ratio(a,'low',g['transition_mae_low_ratio_max'])
            aggregates.append(dict(schedule=i,direction=list(d),mae=a))
        for rr in recovered:
            count=sum(v['both_correct'] for v in rr); b=rr[0]['boundary']
            checks[f'{i}/boundary/{b}']=count>=g['recovery_seed_min_per_boundary']
            boundaries.append(dict(schedule=i,boundary=b,both_correct_seeds=count,per_seed=rr))
    out=dict(schema='codexia.dw88.mixed-score.v1',protocol_sha256=PROTOCOL,
             trace_sha256=c.digest(trace),per_seed=per_seed,aggregates=aggregates,boundaries=boundaries,
             checks=checks,result='hypothesis_pass' if all(checks.values()) else 'hypothesis_fail',
             execution_authorized=False,publication_authorized=False,scientific_validity_verified=False,
             work_completion=False)
    return dict(out,result_sha256=c.digest(out))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('preflight',)); p.add_argument('--reviewed-stop',required=True,type=Path)
    a=p.parse_args(); plan=accepted(c.load_json(a.reviewed_stop))
    print(json.dumps(dict(protocol_sha256=PROTOCOL,reviewed_stop_sha256=STOP,
                          schedules=plan['schedules'],seeds=plan['seeds'],
                          model_steps=plan['model_steps'],execution_authorized=False,
                          implementation_review_required=True),indent=2))
    print('DW88_EXPERIMENT_COMPILER_PREFLIGHT_PASS; NO_MODEL_SENDS; NO_TRAINING; NO_DISPATCH; NO_AUTHORITY')


if __name__=='__main__':
    main()

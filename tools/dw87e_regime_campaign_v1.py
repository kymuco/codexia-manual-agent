"""AR-DIAG-01 candidate contract, causal reference scoring, no execution authority.
Pure stdlib, independent of Codexia, numpy and the remote research model.
Trace arithmetic does not authenticate remote execution. All inputs are data.
"""
from hashlib import sha256
from itertools import product
from math import isfinite, sqrt, fsum
from statistics import median
from pathlib import Path
import argparse
import json

SCHEMA = 'codexia.ar-diag-01.v1'
FROZEN = 'fc4823b96e3c8c065952485a5765a01a67ce3001'
MAIN = 'c3b163a51383e222241bc417bf58ab98cd863c5c'
REPO = 'kymuco/adaptive-reservoir'
N = 4096
DRIFT = 2048
WARMUP = 256
WINDOW = 128
STRIDE = 64
TIMES = tuple(range(WARMUP, N, STRIDE))
CAL = (400, 401, 402)
DIAG = (403, 404, 405)
POLICY = (406, 407, 408)
CONDITIONS = ('clean', 'input-0.8', 'target-0.8', 'drift')
GROUPS = ('clean', 'input-0.8', 'drift-transition', 'drift-other')
CANDIDATES = ('magnitude', 'joint')
QUANTILES = (25, 50, 75, 90, 95)
ALPHAS = (0.001, 0.1)
MAX_TRACE_BYTES = 16_000_000
RESEARCH_STOP_FILE = '62a49a8d2c0758ca816fdcf51b5136d74b22792a217f2fee139155fd8b0e5136'
MIXED_STOP_FILE = '7ee5f4c015e03923a2226f2257d72f05196cb68e1df4b96ba05cadb398ac7be6'
RESEARCH_STOP = '206b7395c414ec146d72d41a17619cb87e2d40004446bc543447163519dccb01'
MIXED_STOP = '42ffa4026feac46ea53e8c817754e069761ace1f6a1a8603963cc07154926134'

class ContractError(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise ContractError(code)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def digest(value):
    return sha256(canonical(value)).hexdigest()


def strict_json(raw):
    def unique(pairs):
        value = {}
        for k, v in pairs:
            require(k not in value, 'DUPLICATE_KEY')
            value[k] = v
        return value
    def invalid(_):
        raise ContractError('NONFINITE_JSON')
    require(type(raw) is bytes and 0 < len(raw) <= MAX_TRACE_BYTES, 'TRACE_SIZE')
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=unique, parse_constant=invalid)
    except (ValueError, RecursionError) as exc:
        raise ContractError('INVALID_JSON') from exc


def load_json(path):
    with Path(path).open('rb') as f:
        return strict_json(f.read(MAX_TRACE_BYTES+1))


def contract():
    return dict(schema=SCHEMA, repository=REPO, observed_main=MAIN, frozen_scientific_sha=FROZEN,
                python='3.11.9', numpy='1.26.4', n=N, drift_at=DRIFT, delay_before=3, delay_after=12,
                signal_kind='sinusoidal', calibration_seeds=list(CAL), diagnostic_seeds=list(DIAG), policy_seeds=list(POLICY),
                conditions={k:dict(scenario='abrupt' if k=='drift' else 'stationary', input_noise=0.8 if k=='input-0.8' else 0.0, target_noise=0.8 if k=='target-0.8' else 0.0) for k in CONDITIONS},
                rng='frozen temporal_drift_noise.py: PCG64(SeedSequence([seed,component])); components 1,2,3; no new RNG',
                model='FIXED_RESERVOIR from frozen tdnr_experiment; seed replaced by dataset seed; alpha only changed', alphas=list(ALPHAS),
                warmup=WARMUP, window=WINDOW, stride=STRIDE, decision_times=list(TIMES),
                features=['median(abs(observed_target-low_prediction))','median(abs(observed_input_delta))','abs(Pearson lag1 of signed residual); zero if zero denominator'],
                candidates=list(CANDIDATES), quantiles_percent=list(QUANTILES),
                calibration='Choose ONE candidate before traces. Pooled calibration only; nearest-rank quantiles. Magnitude: feature0>=q0; joint: feature0>=q0 and feature1<=q1 and feature2<=q2. Feasible recall>=7/10, each group FPR<=1/5. Lex objective: max TP, min max FP rate, min sum FP rates, lex quantile indices. No retuning after evaluation.',
                negative_groups=list(GROUPS), drift_transition='first two decision points strictly after drift, t=2112,2176; all other drift decisions in drift-other; target-only stationary positive',
                diagnostic_gate='same recall and per-group FPR thresholds on diagnostic seeds; infeasible calibration stops; no evaluation-based reselection',
                policy='Both fixed-alpha reservoirs update on every observed sample. Decide before sample t using only prior low-alpha trace [t-128,t); choose high if frozen diagnostic positive else low. Hold until next decision, initially low. No hidden labels, current target, clean targets or seed passed to classifier; no hysteresis.',
                policy_gate='MAE on [256,4096): target <=0.80*low and <=1.10*high; each clean/input/drift <=1.10*low; drift [2048,2176) <=1.10*low; target strictly improves on at least 2 of 3 seeds. Equal seed weights. Zero reference fails positive acceptance. RMSE descriptive only.',
                max_model_steps={'diagnostic':len(CAL+DIAG)*len(CONDITIONS)*N,'policy':len(POLICY)*len(CONDITIONS)*N*2},
                max_trace_bytes=MAX_TRACE_BYTES, max_diagnostic_runs=1, max_policy_runs=1, max_candidates=1,
                holdout=False, tdnr02b=False, execution_authorized=False, scientific_validity_verified=False)


def protocol_sha():
    return digest(contract())


def validate_trace(value, phase, candidate):
    require(type(candidate) is str and candidate in CANDIDATES, 'CANDIDATE')
    require(phase in ('diagnostic','policy'), 'PHASE')
    require(type(value) is dict and set(value)=={'schema','protocol_sha256','phase','candidate','scientific_sha','rows'}, 'TRACE_FIELDS')
    require(value['schema']==SCHEMA and value['protocol_sha256']==protocol_sha() and value['phase']==phase and value['candidate']==candidate and value['scientific_sha']==FROZEN, 'TRACE_SCOPE')
    seeds=CAL+DIAG if phase=='diagnostic' else POLICY
    expected={(s,k) for s in seeds for k in CONDITIONS}
    rows=value['rows']; require(type(rows) is list and len(rows)==len(expected), 'TRACE_GRID')
    out={}; width=3 if phase=='diagnostic' else 5
    for row in rows:
        require(type(row) is dict and set(row)=={'seed','condition','samples'}, 'TRACE_ROW')
        s,k=row['seed'],row['condition']
        require(type(s) is int and type(k) is str and (s,k) in expected and (s,k) not in out, 'TRACE_ROW_ID')
        samples=row['samples']; require(type(samples) is list and len(samples)==N, 'TRACE_LENGTH')
        for x in samples:
            require(type(x) is list and len(x)==width and all(type(v) in (float,int) and abs(v)<=1e6 and isfinite(v) for v in x), 'TRACE_SAMPLE')
        out[s,k]=samples
    require(set(out)==expected, 'TRACE_GRID')
    return out


def feature(history):
    """Exactly W previous triples [input_delta, observed_target, low_prediction]."""
    require(len(history)==WINDOW, 'FEATURE_HISTORY')
    residual=[x[1]-x[2] for x in history]
    a,b=residual[:-1],residual[1:]
    ma,mb=fsum(a)/len(a),fsum(b)/len(b)
    a=[v-ma for v in a]; b=[v-mb for v in b]
    den=sqrt(fsum(v*v for v in a)*fsum(v*v for v in b))
    lag=0.0 if den==0 else min(1.0,abs(fsum(x*y for x,y in zip(a,b))/den))
    return (median(abs(x) for x in residual),median(abs(x[0]) for x in history),lag)


def features(samples):
    # No current sample at t is included. Policy trace's high/clean columns are discarded.
    return [(t,feature([x[:3] for x in samples[t-WINDOW:t]])) for t in TIMES]


def group(condition,t):
    if condition=='drift':
        return 'drift-transition' if DRIFT<t<=DRIFT+WINDOW else 'drift-other'
    return condition


def pool(rows,seeds):
    return [(s,group(k,t),f) for s in seeds for k in CONDITIONS for t,f in features(rows[s,k])]


def classify(f,thresholds,candidate):
    return f[0]>=thresholds[0] and (candidate=='magnitude' or (f[1]<=thresholds[1] and f[2]<=thresholds[2]))


def counts(pool_,thresholds,candidate):
    res={k:[0,0] for k in ('target-0.8',*GROUPS)}
    for _,g,f in pool_:
        res[g][1]+=1
        res[g][0]+=int(classify(f,thresholds,candidate))
    require(all(v[1]>0 for v in res.values()),'DIAGNOSTIC_DENOMINATOR')
    return {k:dict(positives=v[0],total=v[1]) for k,v in res.items()}


def passed(c):
    t=c['target-0.8']
    return 10*t['positives']>=7*t['total'] and all(5*c[k]['positives']<=c[k]['total'] for k in GROUPS)


def fit(cal,candidate):
    from fractions import Fraction
    width=1 if candidate=='magnitude' else 3
    q=[]
    for i in range(width):
        ordered=sorted(f[i] for _,_,f in cal)
        q.append([ordered[(len(ordered)*p+99)//100-1] for p in QUANTILES])
    best=None
    for ix in product(range(len(QUANTILES)),repeat=width):
        th=tuple(q[i][j] for i,j in enumerate(ix)); cc=counts(cal,th,candidate)
        if not passed(cc): continue
        fpr=[Fraction(cc[k]['positives'],cc[k]['total']) for k in GROUPS]
        key=(-cc['target-0.8']['positives'],max(fpr),sum(fpr),ix)
        if best is None or key<best[0]: best=(key,dict(candidate=candidate,quantiles=[QUANTILES[j] for j in ix],thresholds=list(th),calibration_counts=cc))
    return None if best is None else best[1]


def diagnostic(value,candidate):
    rows=validate_trace(value,'diagnostic',candidate)
    calibration=fit(pool(rows,CAL),candidate)
    evaluated=None if calibration is None else counts(pool(rows,DIAG),calibration['thresholds'],candidate)
    result='no_calibration_rule' if calibration is None else 'diagnostic_pass' if passed(evaluated) else 'diagnostic_fail'
    out=dict(schema=SCHEMA,phase='diagnostic',protocol_sha256=protocol_sha(),candidate=candidate,trace_sha256=digest(value),calibration=calibration,evaluation_counts=evaluated,result=result,
             next_action='eligible_policy_cycle' if result=='diagnostic_pass' else 'stop_calibration_failure' if calibration is None else 'stop_negative',
             execution_authorized=False,publication_authorized=False,scientific_validity_verified=False,work_completion=False)
    return {**out,'result_sha256':digest(out)}


def policy_selection(samples,cal):
    th,candidate=cal['thresholds'],cal['candidate']; selected=[]; high=False
    ts=set(TIMES)
    for t in range(N):
        if t in ts: high=classify(feature([x[:3] for x in samples[t-WINDOW:t]]),th,candidate)
        selected.append(high)
    return selected


def errors(xs,ys):
    require(len(xs)==len(ys)>0,'SCORE_LENGTH')
    d=[abs(a-b) for a,b in zip(xs,ys)]
    return dict(mae=fsum(d)/len(d),rmse=sqrt(fsum(v*v for v in d)/len(d)))


def policy(diagnostic_trace,policy_trace,candidate):
    d=diagnostic(diagnostic_trace,candidate)
    require(d['result']=='diagnostic_pass','DIAGNOSTIC_GATE_CLOSED')
    rows=validate_trace(policy_trace,'policy',candidate); scores=[]
    for (s,k),samples in sorted(rows.items()):
        selected=policy_selection(samples,d['calibration'])
        for name,start,end in [('all',WARMUP,N)]+([('early_drift',DRIFT,DRIFT+WINDOW)] if k=='drift' else []):
            section=samples[start:end]; choices=selected[start:end]; truth=[x[4] for x in section]
            scores.append(dict(seed=s,condition=k,window=name,high_count=sum(choices),low=errors([x[2] for x in section],truth),high=errors([x[3] for x in section],truth),adaptive=errors([x[3] if high else x[2] for x,high in zip(section,choices)],truth)))
    checks={}
    for k,w in [(k,'all') for k in CONDITIONS]+[('drift','early_drift')]:
        rr=[r for r in scores if r['condition']==k and r['window']==w]
        avg={x:fsum(r[x]['mae'] for r in rr)/len(rr) for x in ('low','high','adaptive')}
        limit=.8 if k=='target-0.8' else 1.1
        checks[k+'/'+w]=avg['low']>0 and avg['adaptive']<=limit*avg['low'] and (k!='target-0.8' or (avg['high']>0 and avg['adaptive']<=1.1*avg['high']))
    checks['target_seed_improvement']=sum(r['adaptive']['mae']<r['low']['mae'] for r in scores if r['condition']=='target-0.8')>=2
    out=dict(schema=SCHEMA,phase='policy',protocol_sha256=protocol_sha(),candidate=candidate,trace_sha256=digest(policy_trace),diagnostic_result_sha256=d['result_sha256'],scores=scores,checks=checks,result='policy_pass' if all(checks.values()) else 'policy_fail',next_action='stop_review',execution_authorized=False,publication_authorized=False,scientific_validity_verified=False,work_completion=False)
    return {**out,'result_sha256':digest(out)}


def basis(research_stop,mixed_stop):
    values=[]
    for path,file_sha,stop_sha,reason,revoked in [(research_stop,RESEARCH_STOP_FILE,RESEARCH_STOP,'review_approved_stop','grant_revoked'),(mixed_stop,MIXED_STOP_FILE,MIXED_STOP,'post_review_approved_stop','master_revoked')]:
        with Path(path).open('rb') as f: raw=f.read(MAX_TRACE_BYTES+1)
        require(sha256(raw).hexdigest()==file_sha,'HISTORICAL_FILE_CHANGED')
        v=strict_json(raw)
        require(v['stop_sha256']==stop_sha and digest({k:x for k,x in v.items() if k!='stop_sha256'})==stop_sha and v['reason']==reason and v['error'] is None and v[revoked] is True and v['execution_authorized'] is False and v['work_completion'] is False,'HISTORICAL_STOP_CHANGED')
        values.append(v)
    r,m=values; last=r['result']['path'][-1]
    require(last['decision']=='approve' and m['results']['post']['path'][-1]['decision']=='approve','HISTORICAL_REVIEW_CHANGED')
    out=dict(schema=SCHEMA,protocol_sha256=protocol_sha(),research_stop_sha256=RESEARCH_STOP,smoke_stop_sha256=MIXED_STOP,research_next_hypothesis=last['proposal']['next_hypothesis'],status='candidate_only',authority='none; exact historical exports, not local ledger or current permission',execution_authorized=False,work_completion=False)
    return {**out,'basis_sha256':digest(out)}


def main():
    p=argparse.ArgumentParser(); sub=p.add_subparsers(dest='command',required=True)
    a=sub.add_parser('preflight'); a.add_argument('--research-stop',required=True); a.add_argument('--mixed-stop',required=True)
    for cmd in ('diagnostic','policy'):
        a=sub.add_parser(cmd); a.add_argument('--candidate',choices=CANDIDATES,required=True); a.add_argument('--diagnostic-trace',required=True)
        if cmd=='policy': a.add_argument('--policy-trace',required=True)
    args=p.parse_args()
    if args.command=='preflight':
        print(json.dumps(dict(basis=basis(args.research_stop,args.mixed_stop),contract=contract(),protocol_sha256=protocol_sha()),indent=2)); print('DW87E_REGIME_CAMPAIGN_PREFLIGHT_PASS; MODEL_SENDS=0; GITHUB_WRITES=0; EXPERIMENT_DISPATCHES=0; EXECUTION_AUTHORIZED=NO')
    else:
        d=load_json(args.diagnostic_trace)
        print(json.dumps(diagnostic(d,args.candidate) if args.command=='diagnostic' else policy(d,load_json(args.policy_trace),args.candidate),indent=2))

if __name__=='__main__': main()

"""Local verification projection of the frozen DW8.9 scientific contract.

Historical remote sources are kept intact for deployment AST and hash checks.
No model training, dispatch or authority is implemented in this module.
"""
from hashlib import sha256
from math import fsum, isfinite, sqrt
from statistics import median
import json

FROZEN = 'fc4823b96e3c8c065952485a5765a01a67ce3001'
N = 4096
WARMUP = 256
WINDOW = 128
STRIDE = 64
TIMES = tuple(range(WARMUP, N, STRIDE))
MODES = ('clean', 'input-0.8', 'target-0.8')

class ContractError(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise ContractError(code)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def digest(value):
    return sha256(canonical(value)).hexdigest()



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



def classify(f,thresholds,candidate):
    return f[0]>=thresholds[0] and (candidate=='magnitude' or (f[1]<=thresholds[1] and f[2]<=thresholds[2]))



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



def finite(x):
    return type(x) in (int, float) and isfinite(x)



def section(samples, selected, intervals):
    # Score sample ranges, not only selector decision times. No interval weighting
    # across different seeds: within-seed concatenate first, then average seeds.
    ix = [t for a,b in intervals for t in range(a,b)]
    require(bool(ix), 'MAE_DENOMINATOR')
    truth = [samples[t][4] for t in ix]
    return {name: errors([samples[t][col if col else (3 if selected[t] else 2)]
                            for t in ix], truth)['mae']
            for name,col in (('low',2),('high',3),('adaptive',0))}


def avg(rows):
    require(len(rows) == 3, 'SEED_DENOMINATOR')
    return {k: fsum(r[k] for r in rows)/3 for k in ('low','high','adaptive')}


def ratio(v, comparator, limit):
    return v[comparator] > 0 and v['adaptive'] <= limit*v[comparator]




"""Candidate parameterized short-episode capability, NOT audited or executable.
It makes short-segment scoring explicit before any new scientific observation.
No training, dispatch, publication, or authority in this module.
"""
from math import fsum
from copy import deepcopy
from codexia_manual_agent.standalone_host import research_science as c
from codexia_manual_agent.standalone_host import research_science as old
from codexia_manual_agent.standalone_host.program_authority import require, hex64

SCHEMA='codexia.dw89.short-episode-protocol.v1'
N=4096
MODES=old.MODES
TARGET='target-0.8'
THRESHOLDS=[0.003479057439011196,0.02794966294833584,0.2836547077782265]
GATES=dict(target_full_mae_low_max=.8,negative_steady_mae_low_max=1.1,negative_fpr_max=.2,transition_mae_low_max=1.1,recovery_offsets=[128,192],recovery_seed_min=2,target_seed_improvement_min=2)
CONTRACT=('Exploratory preservation of full-episode target MAE advantage at durations 256 and 384; '
          'group by schedule, preceding mode and duration, equal seed weights. Compare fixed-low and report fixed-high. '
          'Negative steady intervals start at 256 initially, otherwise +192; transition intervals first 192 samples; '
          'recovery checks +128 and +192 inside each destination episode, same seeds. '
          'Target steady scores descriptive only; no pooling short and long or changing gates after observation. '
          'A failure of preservation is evidence against preservation, not proof that duration caused the failure. '
          'No causal duration contrast established; paired schedules and synthetic generator are limited.')

# A structured candidate, not a scientific proposal approved by Controller.
def compile_proposal(proposal, *, predecessor, cycle):
    require(hex64(predecessor) and type(cycle) is int and 0<=cycle<20,'CONTINUATION_SCOPE')
    require(type(proposal) is dict and set(proposal)=={'schedules','hypothesis'},'SHORT_PROPOSAL_FIELDS')
    require(type(proposal['hypothesis']) is str and 0<len(proposal['hypothesis'].strip())<=1600,'SHORT_HYPOTHESIS')
    schedules=proposal['schedules'];require(type(schedules) is list and len(schedules)==2,'SHORT_SCHEDULES')
    out=[]; combos=[]
    for sched in schedules:
        require(type(sched) is list and 4<=len(sched)<=6,'SHORT_SEGMENTS')
        start=0; prev=None; segments=[]; lengths=[]
        for j,seg in enumerate(sched):
            require(type(seg) is dict and set(seg)=={'mode','samples'},'SHORT_SEGMENT_FIELDS')
            mode,n=seg['mode'],seg['samples'];require(mode in MODES and mode!=prev and type(n) is int and n%64==0,'SHORT_SEGMENT')
            require((j!=0 and n in (256,384)) if mode==TARGET else n>=512,'SHORT_DURATION')
            if mode==TARGET:
                require(prev in ('clean','input-0.8'),'SHORT_TARGET_PREDECESSOR');combos.append((prev,n));lengths.append(n)
            require(j!=0 or mode=='clean','SHORT_INITIAL_MODE')
            segments.append(dict(mode=mode,start=start,end=start+n,steady_start=start+(256 if j==0 else 192)))
            start+=n;prev=mode
        require(start==N and sorted(lengths)==[256,384] and {x['mode'] for x in segments}==set(MODES),'SHORT_SCHEDULE_COVERAGE')
        out.append(segments)
    require(sorted(combos)==sorted([(m,n) for m in ('clean','input-0.8') for n in (256,384)]),'SHORT_CONTRAST_COVERAGE')
    body=dict(schema=SCHEMA,predecessor_sha256=predecessor,cycle=cycle,proposal=deepcopy(proposal),schedules=out,seeds=list(range(412+3*cycle,415+3*cycle)),model_steps=49152,frozen_source=c.FROZEN,selector=dict(candidate='joint',thresholds=list(THRESHOLDS),window=128,stride=64,warmup=256,alphas=[.001,.1]),gates=deepcopy(GATES),scoring=CONTRACT,holdout=False,execution_authorized=False,implementation_review_required=True)
    return dict(body,protocol_sha256=c.digest(body))

def check_plan(plan):
    require(type(plan) is dict,'SHORT_PLAN_TYPE')
    require(c.canonical(plan)==c.canonical(compile_proposal(plan['proposal'],predecessor=plan['predecessor_sha256'],cycle=plan['cycle'])),'SHORT_PLAN_CHANGED')
    return plan

def trace_rows(plan,trace):
    """Validate the exact new trace grid."""
    check_plan(plan); require(type(trace) is dict and set(trace)=={'schema','protocol_sha256','rows'} and trace['schema']=='codexia.dw89.short-trace.v1' and trace['protocol_sha256']==plan['protocol_sha256'],'SHORT_TRACE_SCOPE')
    require(type(trace['rows']) is list and len(trace['rows'])==6,'SHORT_TRACE_ROWS')
    rows={}
    for row in trace['rows']:
        require(type(row) is dict and set(row)=={'schedule','seed','samples'},'SHORT_TRACE_ROW')
        i,seed=row['schedule'],row['seed'];require(type(i) is int and i in (0,1) and type(seed) is int and seed in plan['seeds'] and (i,seed) not in rows,'SHORT_TRACE_IDENTITY')
        data=row['samples'];require(type(data) is list and len(data)==N and all(type(x) is list and len(x)==5 and all(old.finite(y) for y in x) for x in data),'SHORT_TRACE_SAMPLES');rows[i,seed]=data
    return rows

def score(plan,trace):
    """Score a supplied trace; provenance requires a separate trusted adapter."""
    return _score(plan,trace,c.policy_selection)


def _score(plan,trace,select):
    rows=trace_rows(plan,trace)
    checks={};details=[];aggregates=[];g=plan['gates']
    def aggregate(name,records,limit,seed_gate=False):
        means=old.avg([v['mae'] for v in records]);checks[name+'/low']=old.ratio(means,'low',limit)
        if seed_gate:checks[name+'/seed_improvement']=sum(v['mae']['adaptive']<v['mae']['low'] for v in records)>=g['target_seed_improvement_min']
        aggregates.append(dict(key=name,mae=means,per_seed=records))
    for i,sched in enumerate(plan['schedules']):
        grouped={};recovery={}
        for seed in plan['seeds']:
            data=rows[i,seed];selected=select(data,dict(candidate='joint',thresholds=THRESHOLDS));segments=[]
            for j,seg in enumerate(sched):
                b,e,m=seg['start'],seg['end'],seg['mode'];ss=seg['steady_start'];prev=sched[j-1]['mode'] if j else None
                require(ss<e,'SHORT_STEADY_DENOMINATOR')
                full=old.section(data,selected,[(b,e)]);steady=old.section(data,selected,[(ss,e)]);times=list(range(ss,e,64));rate=sum(selected[t] for t in times)/len(times)
                d=dict(seed=seed,boundary=b,mode=m,predecessor=prev,duration=e-b,full_mae=full,steady_mae=steady,steady_rate=rate)
                if m==TARGET:
                    key=f'{i}/target/{prev}/{e-b}';grouped.setdefault(key,[]).append(dict(seed=seed,mae=full))
                if j:
                    trans=old.section(data,selected,[(b,b+192)]);good=[selected[t]==(m==TARGET) for t in range(b,e,64)];offsets=[selected[b+x]==(m==TARGET) for x in g['recovery_offsets']]
                    d.update(transition_mae=trans,correct_offsets=offsets,sustained_recovery=next((k*64 for k in range(len(good)) if all(good[k:])),None))
                    recovery.setdefault(b,[]).append(all(offsets))
                    grouped.setdefault(f'{i}/transition/{b}/{prev}/{m}',[]).append(dict(seed=seed,mae=trans))
                segments.append(d)
            for mode in ('clean','input-0.8'):
                ranges=[(x['steady_start'],x['end']) for x in sched if x['mode']==mode];times=[t for b,e in ranges for t in range(b,e,64)]
                require(bool(times),'SHORT_NEGATIVE_DENOMINATOR');grouped.setdefault(f'{i}/negative/{mode}',[]).append(dict(seed=seed,mae=old.section(data,selected,ranges),fpr=sum(selected[t] for t in times)/len(times)))
            details.append(dict(schedule=i,seed=seed,segments=segments))
        for key,rr in sorted(grouped.items()):
            if '/target/' in key:aggregate(key,rr,g['target_full_mae_low_max'],True)
            elif '/negative/' in key:
                aggregate(key,rr,g['negative_steady_mae_low_max']);checks[key+'/fpr']=fsum(x['fpr'] for x in rr)/3<=g['negative_fpr_max']
            else:aggregate(key,rr,g['transition_mae_low_max'])
        for b,rr in recovery.items():checks[f'{i}/recovery/{b}']=sum(rr)>=g['recovery_seed_min']
    body=dict(schema='codexia.dw89.short-score.v1',protocol_sha256=plan['protocol_sha256'],trace_sha256=c.digest(trace),assessment='hypothesis_pass' if all(checks.values()) else 'hypothesis_fail',checks=checks,aggregates=aggregates,per_seed=details,execution_authorized=False,scientific_validity_verified=False)
    return dict(body,result_sha256=c.digest(body))

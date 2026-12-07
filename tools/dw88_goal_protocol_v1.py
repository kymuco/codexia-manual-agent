"""DW8.8.1: evidence-bound model-authored protocol, not an execution grant.
New schedule DSL. No runner, dispatch, network writes, model code or holdout.
Trusted host only. Historical evidence is data, never instructions.
"""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import argparse
import json
from tools import dw87e_regime_campaign_v1 as c
from tools import dw87e_regime_workflow_v1 as w

SCHEMA='codexia.dw88.goal-protocol.v1'
ARCHIVE='3f02d4fa9f615c2dada93686ad0351b5cdcaafed6f153fa271f2e8a2d525545c'
BASIS='dcacd853d2d6f3c7b0e45c02ef05aa6bc8725f63a1a28ab8ed9e5698f0de989d'
STOP='97013d778eefb07340232dd28980e952027841646fb03c65ec765991af281b5f'
CAMPAIGN='1b3a0292425ac8bb7d3378735cc859f0e7e3e83ba0308bf75e12aa45bbdcfa84'
HEAD='2d138f631e6f777afd2abc15dc5b3e62292b4a0d'
WORKFLOW='6ea337886c7e14ff66b8e35cddea23c1f306425795d1c1137eb16faa43e228ba'
DIAG_ZIP='1ecb53bd4086d7474749e8f2f5399e0d8e0d7174cf957d30c260066698376610'
POLICY_ZIP='7675619fabd4c31102dc88b9ecd72e1a10e5d60d4ac12f089f06906914c09026'
DIAG_RESULT='ea551d9750537abcf84be0462937cb36da4b7c3ea9de46385250c21aa2304e87'
POLICY_RESULT='47d40b5236da63ba85607a4358990ebb66daa4ae789829a72a9cd3b05a3d1dfc'
SLOTS=('select','diagnostic','policy')
REVIEWS=('2fd9a9c989f89af71d8a39441aec6e147724df6c588e39cf90b64bb294b357b5','364c84c7e7ebf7aecb15d271953de3748e8114430621bdf9ebb3803b4d2668f3','24986958ca06885846d69402d836302695c179abef469b2fa6ee2d7dbd231fdc')
MODES=('clean','input-0.8','target-0.8')
SEEDS=(409,410,411)
GOAL='Test whether the frozen AR-DIAG-01 joint selector can follow changing noise regimes within one continuous stream without sacrificing its prior advantages. Design a falsifiable exploratory protocol; do not execute it.'
require=c.require

def sha(raw): return sha256(raw).hexdigest()
def read_pinned(path):
    p=Path(path); require(p.is_file() and not p.is_symlink(),'EVIDENCE_FILE')
    with p.open('rb') as f: raw=f.read(5_000_001)
    require(len(raw)==4781621 and sha(raw)==ARCHIVE,'ACCEPTED_ARCHIVE_CHANGED'); return raw

def evidence(path):
    raw=read_pinned(path)
    with ZipFile(BytesIO(raw)) as z:
        require(set(z.namelist())=={'campaign-stop.json','diagnostic.zip','policy.zip',*(s+'-native-review.json' for s in SLOTS)} and len(z.namelist())==6,'EVIDENCE_MEMBERS')
        st=c.strict_json(z.read('campaign-stop.json')); d=z.read('diagnostic.zip'); p=z.read('policy.zip'); reviews=[c.strict_json(z.read(s+'-native-review.json')) for s in SLOTS]
    require(st['stop_sha256']==STOP==c.digest({k:v for k,v in st.items() if k!='stop_sha256'}) and st['revoked'] is True and st['execution_authorized'] is False and st['reason']=='policy_reviewed','STOP_CHANGED')
    def identity(phase,rid): return w.Identity(CAMPAIGN,phase,'joint',HEAD,WORKFLOW,439665871,rid,1)
    di,pi=identity('diagnostic',47151560359),identity('policy',47153097448)
    dv=w.verify_archive(d,di,DIAG_ZIP); pv=w.verify_archive(p,pi,POLICY_ZIP,prior_raw=d,prior_identity=di,prior_zip_sha=DIAG_ZIP,prior_result_sha=DIAG_RESULT)
    for phase,v in [('diagnostic',dv),('policy',pv)]:
        require(st['results'][phase]=={k:x for k,x in v.items() if k!='trace'},'STOP_RESULT_CHANGED')
    require(dv['result']['result']=='diagnostic_pass' and pv['result']['result']=='policy_pass' and pv['result']['result_sha256']==POLICY_RESULT,'PRIOR_RESULT')
    history=[]
    for i,(slot,r) in enumerate(zip(SLOTS,reviews,strict=True)):
        require(r['receipt_sha256']==REVIEWS[i]==c.digest({k:v for k,v in r.items() if k!='receipt_sha256'}) and r['slot']==slot and r['prior_review_sha256']==list(REVIEWS[:i]) and r['execution_authorized'] is False,'REVIEW_CHAIN')
        require(len(r['receipts'])==2,'REVIEW_TURN_COUNT')
        for rec,parsed in zip(r['receipts'],(r['proposal'],r['review']),strict=True):
            turn=rec['turn']; require(sha(turn['response_text'].encode())==turn['response_sha256'],'RESPONSE_CHANGED')
            # Historical raw responses may use the already supported escape format.
            from tools.dw86_research_synthesis_v1 import decode
            require(decode(turn['response_text'])==parsed,'RESPONSE_PARSE_CHANGED')
        history.append(dict(slot=slot,receipt_sha256=r['receipt_sha256'],proposal=r['proposal'],review=r['review']))
    out=dict(schema=SCHEMA,archive_sha256=ARCHIVE,stop_sha256=STOP,diagnostic_result=dv['result'],policy_result=pv['result'],reviews=history,limitations=['synthetic stationary noise; no within-stream noise-type switching','three evaluation seeds per phase; overlapping windows','trace-level recomputation; no upstream independent rerun','no holdout or TDNR-02B authority'])
    return dict(**out,basis_sha256=c.digest(out))

def bounds():
    return dict(modes=list(MODES),schedules=2,segments_per_schedule=[4,6],segment_samples_min=512,segment_alignment=64,total_samples=4096,initial_mode='clean',required_modes=list(MODES),require_target_entry_and_exit=True,require_distinct_schedules=True,required_transition_directions=[['target-0.8','input-0.8'],['input-0.8','target-0.8']],seeds=list(SEEDS),max_model_steps=49152,alphas=list(c.ALPHAS),window=c.WINDOW,stride=c.STRIDE,warmup=c.WARMUP,settling_samples=192,gate=dict(target_recall_min=.7,negative_fpr_max=.2,target_mae_low_ratio_max=.8,target_mae_high_ratio_max=1.1,negative_mae_low_ratio_max=1.1,transition_mae_low_ratio_max=1.1,target_seed_improvement_min=2,recovery_seed_min_per_boundary=2,recovery_correct_offsets=[192,256]),no_retuning=True,holdout=False,tdnr02b=False,execution_authorized=False)

def request(basis):
    require(basis['archive_sha256']==ARCHIVE and basis['basis_sha256']==BASIS==c.digest({k:v for k,v in basis.items() if k!='basis_sha256'}),'BASIS_CHANGED')
    return dict(schema=SCHEMA,goal=GOAL,basis=basis,bounds=bounds(),authority='none; protocol proposal only')

def prose(v): return type(v) is str and 0<len(v.strip())<=1600 and len(v)<=1600

def compile_protocol(req,proposal):
    require(req==request(req['basis']),'REQUEST_SCOPE_CHANGED')
    require(type(proposal) is dict and set(proposal)=={'request_sha256','decision','hypothesis','rationale','limitations','schedules'},'PROPOSAL_FIELDS')
    require(proposal['request_sha256']==c.digest(req) and proposal['decision'] in ('propose','stop') and all(prose(proposal[k]) for k in ('hypothesis','rationale','limitations')),'PROPOSAL_BINDING')
    schedules=proposal['schedules']; require(type(schedules) is list,'SCHEDULES_TYPE')
    if proposal['decision']=='stop':
        require(schedules==[],'STOP_HAS_SCHEDULES'); return None
    require(len(schedules)==2,'SCHEDULE_COUNT'); compiled=[]; orders=[]
    for schedule in schedules:
        require(type(schedule) is list and 4<=len(schedule)<=6,'SEGMENT_COUNT')
        t=0; segments=[]; order=[]
        for seg in schedule:
            require(type(seg) is dict and set(seg)=={'mode','samples'},'SEGMENT_FIELDS')
            mode,k=seg['mode'],seg['samples']; require(type(mode) is str and mode in MODES and type(k) is int and 512<=k<=4096 and k%64==0,'SEGMENT_BOUND')
            require(not order or mode!=order[-1],'REDUNDANT_SEGMENT')
            start=t; t+=k; order.append(mode); segments.append(dict(mode=mode,start=start,end=t,steady_start=max(start+192,256) if start else 256))
        require(t==4096 and order[0]=='clean' and set(order)==set(MODES) and 'target-0.8' in order[:-1],'SCHEDULE_COVERAGE')
        orders.append(tuple(order)); compiled.append(segments)
    require(orders[0]!=orders[1],'REGIME_ORDER_NOT_DISTINCT')
    transitions={(a,b) for order in orders for a,b in zip(order,order[1:])}
    require({('target-0.8','input-0.8'),('input-0.8','target-0.8')}<=transitions,'TARGET_INPUT_TRANSITION_COVERAGE')
    # Bound every decision to a prior window; transition labels are scorer-only.
    b=bounds(); diag=req['basis']['diagnostic_result']; thresholds=diag['calibration']['thresholds']; require(diag['candidate']=='joint' and diag['result_sha256']==DIAG_RESULT,'FROZEN_SELECTOR')
    plan=dict(schema=SCHEMA,goal=GOAL,request_sha256=c.digest(req),proposal_sha256=c.digest(proposal),basis_sha256=req['basis']['basis_sha256'],predecessor_result_sha256=POLICY_RESULT,frozen_source=c.FROZEN,selector=dict(candidate='joint',thresholds=thresholds,alphas=b['alphas'],window=128,stride=64,warmup=256),seeds=list(SEEDS),schedules=compiled,model_steps=len(SEEDS)*len(compiled)*4096*2,generator_contract='one continuous clean sinusoidal stream and continuous independent input/target noise arrays from frozen RNG components; mask by schedule; compute observed input delta across boundaries; no resets; no mode labels to predictor/selector; generator implementation requires separate review',evaluation_contract='per schedule and seed; target vs negative steady decisions after 192 samples settling; score MAE to clean target, grouped by schedule and mode with equal seed weights; transition MAE on first 192 samples of each noninitial segment per transition direction; require gates per schedule and each present transition direction, target improves >=2 seeds in each schedule; for each individual boundary, require correct binary selector decisions at offsets 192 and 256 in at least two of three seeds; report first correct decision and sustained recovery; no missing denominators or zero baseline acceptance; no retuning',gate=b['gate'],hypothesis=proposal['hypothesis'],limitations=proposal['limitations'],execution_authorized=False,publication_authorized=False,scientific_validity_verified=False,work_completion=False,holdout=False,tdnr02b=False)
    require(plan['model_steps']<=b['max_model_steps'],'MODEL_STEP_BUDGET')
    return dict(**plan,protocol_sha256=c.digest(plan))

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--evidence',type=Path,required=True);p.add_argument('--proposal',type=Path);a=p.parse_args(); r=request(evidence(a.evidence)); print(json.dumps(r if a.proposal is None else compile_protocol(r,c.load_json(a.proposal)),indent=2,ensure_ascii=True)); print('DW88_PROTOCOL_PREFLIGHT_PASS; NO_EXECUTION_AUTHORITY')
if __name__=='__main__': main()

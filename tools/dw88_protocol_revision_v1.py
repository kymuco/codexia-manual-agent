"""DW8.8.1R: bind the rejected review and clarify the existing two-model policy.
Planning only: no scientific execution or GitHub writes.
"""
from pathlib import Path
from tools import dw88_goal_protocol_v1 as old
from tools import dw87e_regime_campaign_v1 as c
from tools.dw86_research_synthesis_v1 import decode

SCHEMA='codexia.dw88.protocol-revision.v1'
ARCHIVE=old.ARCHIVE
REJECTED='94e23898fc79bcee2a589c3378fc49a4e4a915783605bbf3658f07ce6100c623'
GOAL=old.GOAL
require=c.require
prose=old.prose

def rejected(path):
    p=Path(path); require(p.is_file() and not p.is_symlink(),'REJECTED_STOP_FILE')
    with p.open('rb') as f: raw=f.read(262145)
    require(len(raw)<=262144,'REJECTED_STOP_SIZE')
    return validate_rejected(c.strict_json(raw))

def validate_rejected(v):
    require(v['stop_sha256']==REJECTED==c.digest({k:x for k,x in v.items() if k!='stop_sha256'}),'REJECTED_STOP_CHANGED')
    require(v['reason']=='review_rejected' and v['error'] is None and v['native']['revoked'] is True and v['native']['send_admissions']==2 and v['execution_authorized'] is False and v['max_dispatches']==0,'REJECTED_STOP_SCOPE')
    r=v['result']; require(r['review']['decision']=='reject' and r['admitted_for_execution'] is False and len(r['receipts'])==2,'REJECTED_REVIEW')
    for rec, parsed in zip(r['receipts'],(r['proposal'],r['review']),strict=True):
        t=rec['turn']; require(old.sha(t['response_text'].encode())==t['response_sha256'] and decode(t['response_text'])==parsed,'REJECTED_RESPONSE')
    require(r['review']['worker_sha256']==r['receipts'][0]['turn']['response_sha256'] and r['review']['protocol_sha256']==r['compiled_protocol']['protocol_sha256'],'REJECTED_BINDING')
    return v

def semantics():
    return dict(
        predecessor_policy=c.contract()['policy'],
        accounting=dict(schedules=2,seeds=3,samples=4096,trained_trajectories=['fixed_low','fixed_high'],adaptive='stateless output selection; never a third trained reservoir',steps=49152,selector_decisions=360,extra_model_steps=0),
        causal_order=['At decision t in range(256,4096,64), compute frozen joint features exclusively from low-trace samples [t-128,t). Initially low; hold between decisions.','Select alpha output before reading current observed target; obtain current x and both pre-update predictions from models trained only on samples <t.','Return selected pre-update prediction; then update BOTH models with identical observed x,y at t. Append x delta, observed y, low prediction to history only after prediction. No selected output feeds either model.','Clean target and regime labels are scorer-only. Never pass seed, label, clean target or current observed target to selector. Frozen facade predict-before-supervised-update must be verified before execution.'],
        generator='Use frozen sinusoidal stationary clean source, delay 3, PCG64 SeedSequence([seed,component]) components 1,2,3 as frozen; draw full-length independent input and target noise arrays using frozen scaling. Mask by schedule without reset; recompute observed input delta across boundaries. Same seed pairs the two schedules (not independent replicates). Verify actual generator bytes and RNG behavior before execution.',
        recovery='Binary target versus non-target, not a three-class classifier. At boundary b, require correct held selector at b+192 and b+256 in at least two of the same three seeds. Report first correct decision from b onward and sustained recovery as earliest decision offset from which all decisions through segment end are correct; null if none. Sustained recovery is descriptive, not a new acceptance gate.',
        scoring='Steady decisions at t>=steady_start and t<end. MAE to clean target on corresponding steady sample intervals; per schedule and mode, pool all same-mode steady segments within each seed, then equal seed weights. Transition MAE on [b,b+192), group by ordered direction within each schedule and seed, then equal seed weights. Target improvement on >=2 seeds per schedule. All original gates retained. Report per-boundary and per-seed counts and MAE; no zero denominator acceptance.',
        implementation_review_required=True)

def read_pinned(path,prior):
    old.read_pinned(path); return rejected(prior)

def evidence(path,prior):
    return dict(accepted=old.evidence(path),rejected=rejected(prior))

def request(basis):
    require(set(basis)=={'accepted','rejected'},'REVISION_BASIS_FIELDS'); original=old.request(basis['accepted']); stop=validate_rejected(basis['rejected'])
    require(stop['request_sha256']==c.digest(original) and old.compile_protocol(original,stop['result']['proposal'])==stop['result']['compiled_protocol'],'REJECTED_PROTOCOL_CHANGED')
    return dict(schema=SCHEMA,goal=GOAL,basis=basis,bounds=old.bounds(),semantics=semantics(),authority='none; revision proposal only; predecessor rejected and never executable')

def compile_protocol(req,proposal):
    require(req==request(req['basis']),'REVISION_REQUEST_CHANGED')
    require(type(proposal) is dict and proposal.get('request_sha256')==c.digest(req),'REVISION_PROPOSAL_BINDING')
    original=old.request(req['basis']['accepted']); p=dict(proposal,request_sha256=c.digest(original)); plan=old.compile_protocol(original,p)
    if plan is None: return None
    plan.pop('protocol_sha256'); plan.update(schema=SCHEMA,request_sha256=c.digest(req),proposal_sha256=c.digest(proposal),rejected_stop_sha256=REJECTED,semantics=semantics(),generator_contract=semantics()['generator'],evaluation_contract=semantics()['scoring']+' '+semantics()['recovery'])
    require(plan['model_steps']==semantics()['accounting']['steps']==49152,'REVISION_BUDGET')
    return dict(**plan,protocol_sha256=c.digest(plan))

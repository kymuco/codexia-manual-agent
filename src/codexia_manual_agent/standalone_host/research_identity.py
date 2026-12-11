"""Exact research scope and evidence summary contracts, without live adapters."""
from codexia_manual_agent.standalone_host import program_authority as j, git_preparation as prep
from codexia_manual_agent.standalone_host import research_protocol as science
from codexia_manual_agent.standalone_host.development_ports import branch_for

MAX_ZIP = 17_000_000
def positive_int(v): return type(v) is int and 0 < v < 10**20

check=j.require
MODEL_STEPS=49152
DEPLOYMENT_FIELDS={'head','workflow_id','workflow_sha256','audit_sha256'}

def deployment_identity(value):
    check(type(value) is dict and DEPLOYMENT_FIELDS<=set(value),'RESEARCH_DEPLOYMENT')
    out={k:value[k] for k in DEPLOYMENT_FIELDS}
    check(prep.hex40(out['head']) and positive_int(out['workflow_id']) and j.hex64(out['workflow_sha256']) and j.hex64(out['audit_sha256']),'RESEARCH_DEPLOYMENT_IDENTITY')
    return out

def request_identity(params,scope):
    check(type(params) is dict and set(params)=={'work_id','profile_sha256','plan','trace_sha256'} and j.hex64(params['profile_sha256']) and j.hex64(params['trace_sha256']),'RESEARCH_REQUEST_FIELDS')
    branch_for(params['work_id']);plan=science.check_plan(params['plan']);check(plan['cycle'] in (0,1),'RESEARCH_CYCLE')
    check(deployment_identity(scope)==scope,'RESEARCH_DEPLOYMENT_SCOPE')
    return j.digest(dict(request=params,deployment=scope))

def expected_identity(params,scope,rid):
    check(positive_int(rid),'RESEARCH_RUN_ID')
    return dict(campaign_id=request_identity(params,scope),head=scope['head'],run_id=rid,attempt=1,audit_sha256=scope['audit_sha256'],workflow_sha256=scope['workflow_sha256'])



def verify_summary(params,scope,value):
    check(type(value) is dict and set(value)=={'schema','identity','artifact','protocol_sha256','result_sha256','assessment','checks','aggregates','replay','model_steps','scientific_validity_verified','execution_authorized'},'RESEARCH_SUMMARY_FIELDS')
    ident=value['identity'];check(value['schema']=='codexia.dw92b.research-verified.v1' and ident==expected_identity(params,scope,ident['run_id']) and value['protocol_sha256']==params['plan']['protocol_sha256'] and j.hex64(value['result_sha256']) and value['assessment'] in ('hypothesis_pass','hypothesis_fail'),'RESEARCH_SUMMARY_BINDING')
    meta=value['artifact'];check(type(meta) is dict and set(meta)=={'id','sha256','size'} and positive_int(meta['id']) and j.hex64(meta['sha256']) and type(meta['size']) is int and 0<meta['size']<=MAX_ZIP,'RESEARCH_SUMMARY_ARTIFACT')
    checks=value['checks'];check(type(checks) is dict and len(checks)==16+sum(2*(len(x)-1) for x in params['plan']['schedules']) and all(type(x) is bool for x in checks.values()) and (value['assessment']=='hypothesis_pass')==all(checks.values()),'RESEARCH_SUMMARY_GATES')
    check(value['model_steps']==MODEL_STEPS and value['replay']['model_steps']==MODEL_STEPS and value['scientific_validity_verified'] is False and value['execution_authorized'] is False and type(value['aggregates']) is list and len(j.canonical(value).encode())<=36000,'RESEARCH_SUMMARY_SCOPE');return value



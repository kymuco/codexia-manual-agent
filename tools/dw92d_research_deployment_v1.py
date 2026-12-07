"""Read-only verifier of the already admitted PR76 deployment.
Reuses the original DW89 verifier and the pinned run-identity correction.
The publication and template are historical inputs, never model proposals.
"""
from pathlib import Path
from tools import dw89_deployment_v1 as d, dw89_program_v1 as j

HEAD='0576d99d74c064a03628054de45316b6d7427718'
MERGE='3704c48c57a2fa9335719a899173cf77a9407838'
PLAN='d6bc6eef06779fcc55cc98069af788ce0d3e1b35bb47480f37364bfaaf5b52e2'
TEMPLATE_SHA='d249eb36d65d1b778bf638e8320c42dba7e7cbf26cdd626e705281267f00d7ee'
AUDIT_ID=440807650
CI_ID=289112897
AUDIT_RUN=47324679862
CI_RUN=47324679622
AUDIT_META=dict(id=15835327471,sha256='e8660e530c51e7527a3943210bd5536880908a2f4da44c604b9d3f89bfb36634',size=1079)
REPO=d.w.REPO
FIXTURES=Path(__file__).resolve().parent/'fixtures'
require=j.require


def publication():
    from tools import dw85_standalone_driver_v1 as rt
    p=rt.read_json(FIXTURES/'dw89-publication-pr76.json')
    require(set(p)=={'plan','plan_sha256','head','pr'} and p['pr']==76 and p['head']==HEAD and p['plan_sha256']==PLAN==j.digest(p['plan']),'RESEARCH_PUBLICATION_PIN')
    require(d.sha((FIXTURES/'dw89-short.yml').read_bytes())==TEMPLATE_SHA,'RESEARCH_TEMPLATE_PIN')
    return p


def pins_for(pub):
    return {**d.PRIOR,**{path:row['sha256'] for path,row in pub['plan']['files'].items() if path!=d.WORKFLOW}}


def validate(value):
    pub=publication();pins=pins_for(pub);wf=d.workflow(pins)
    require(d.sha(wf)==pub['plan']['files'][d.WORKFLOW]['sha256'] and d.blob(wf)==pub['plan']['files'][d.WORKFLOW]['blob'],'RESEARCH_WORKFLOW_PIN')
    expected=dict(head=MERGE,workflow_id=AUDIT_ID,workflow_sha256=d.sha(wf),tree=pub['plan']['tree'],pins=pins,pr=76,audit_run=AUDIT_RUN,ci_run=CI_RUN,audit_archive=AUDIT_META)
    require(type(value) is dict and set(value)==set(expected)|{'audit_sha256'} and {k:value[k] for k in expected}==expected and j.hex64(value['audit_sha256']),'RESEARCH_DEPLOYMENT_PIN')
    return value


def check_definition(api,path,wid,name):
    wf=api.get('/actions/workflows/'+str(wid));require(wf['id']==wid and wf['path']==path and wf['name']==name and wf['state']=='active','WORKFLOW_DEFINITION_CHANGED')


def check_exact_run(row,path,wid,rid,title,name):
    require(row['id']==rid and row['workflow_id']==wid and row['path'] in (path,path+'@refs/pull/76/merge') and row['display_title']==title and row['name']==name,'RUN_METADATA_CHANGED')
    d.check_run(row,HEAD,'pull_request')


def audit_evidence(api,pub,files,pins):
    require(pub==publication(),'RESEARCH_PUBLICATION_PIN')
    ci_path='.github/workflows/ci.yml'
    check_definition(api,d.WORKFLOW,AUDIT_ID,'DW89 short episode capability');check_definition(api,ci_path,CI_ID,'CI')
    rows=d.runs(api,HEAD,'pull_request')
    audit=[r for r in rows if r['workflow_id']==AUDIT_ID or r['path'].split('@')[0]==d.WORKFLOW]
    ci=[r for r in rows if r['workflow_id']==CI_ID or r['path'].split('@')[0]==ci_path]
    require(len(audit)==len(ci)==1,'AUDIT_OR_CI_MISSING')
    audit_title='DW89 Short '+HEAD;ci_title='DW89 short episode capability and audit'
    check_exact_run(audit[0],d.WORKFLOW,AUDIT_ID,AUDIT_RUN,audit_title,audit_title)
    check_exact_run(ci[0],ci_path,CI_ID,CI_RUN,ci_title,'CI')
    d.check_jobs(api,CI_RUN,{f'Python {x}':('Run Ruff','Run tests') for x in ('3.10','3.11','3.12')});d.check_jobs(api,AUDIT_RUN,{'short':d.STEPS})
    meta=d.artifact(api,AUDIT_RUN,'dw89-short-audit',HEAD,d.BRANCH);require(meta==AUDIT_META,'AUDIT_ARTIFACT_CHANGED')
    raw=d.fetch_archive(api,meta);value=d.audit_value(raw,pins,d.sha(files[d.WORKFLOW]))
    require(d.artifact(api,AUDIT_RUN,'dw89-short-audit',HEAD,d.BRANCH)==meta,'AUDIT_CHANGED')
    check_exact_run(api.run(AUDIT_RUN),d.WORKFLOW,AUDIT_ID,AUDIT_RUN,audit_title,audit_title)
    check_exact_run(api.run(CI_RUN),ci_path,CI_ID,CI_RUN,ci_title,'CI')
    return dict(audit_run=AUDIT_RUN,ci_run=CI_RUN,audit_archive=meta,audit_sha256=value['audit_sha256'])


def verified(api):
    require(type(api) is d.API,'RESEARCH_LIVE_API');pub=publication()
    d.check_identity(api);repo=api.get('');require(repo.get('private') is False and repo.get('archived') is False,'RESEARCH_PUBLIC_MAIN_REQUIRED');pr=api.get('/pulls/76');d.pr_shape(pr,pub);head=api.head()
    require(head==MERGE and pr['merged'] is True and pr['state']=='closed' and pr['merge_commit_sha']==head,'MERGE_NOT_EXACT')
    commit=api.get('/git/commits/'+head);require(commit['sha']==head and [x['sha'] for x in commit['parents']]==[d.BASE,HEAD] and commit['tree']['sha']==pub['plan']['tree'],'MERGE_TREE')
    files,pins=d.publication_files(api,pub,head);require(pins==pins_for(pub),'RESEARCH_PINS_CHANGED')
    evidence=audit_evidence(api,pub,files,pins);require(api.head()==head,'DEPLOYMENT_CHANGED')
    return validate(dict(head=head,workflow_id=AUDIT_ID,workflow_sha256=d.sha(files[d.WORKFLOW]),tree=pub['plan']['tree'],pins=pins,pr=76,**evidence))


def api_for(*,offline=False):
    if offline:
        class Denied:
            def open(self,*args,**kwargs):raise j.Blocked('HOST_RECOVERY_EXTERNAL_EFFECT_DENIED')
        api=d.API('offline-not-a-credential');api.opener=Denied();return api
    from tools.dw87e_campaign_runtime_v1 import token_from_gh
    return d.API(token_from_gh())


def main():
    import argparse,json
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['preflight']);parser.parse_args()
    value=verified(api_for());print(json.dumps(dict(deployment=value,model_sends=0,github_writes=0,remote_dispatches=0),indent=2));print('DW92D_RESEARCH_READ_ONLY_PREFLIGHT_PASS')


if __name__=='__main__':main()

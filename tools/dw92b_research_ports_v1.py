"""DW89 research execution primitives for canonical Work. Trusted host only.
No Program lifecycle. One dispatch intent per exact campaign; no POST retry.
The new canonical host admits fixture transport only until live acceptance.
"""
import base64
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import stat
import time
from urllib.parse import urlencode
from urllib.request import Request

from tools import dw89_program_v1 as j, dw89_short_protocol_v1 as science, dw89_remote_entry_v1 as entry, dw89_deployment_v1 as deployment, dw88_research_remote_v1 as previous, dw87e_regime_workflow_v1 as workflow, dw87e_regime_campaign_v1 as campaign, dw92b_preparation_ports_v1 as prep

from codexia_manual_agent.standalone_host.research_identity import (
    check, MODEL_STEPS, DEPLOYMENT_FIELDS, deployment_identity, request_identity, expected_identity, verify_summary,
)

from codexia_manual_agent.standalone_host.research_ports import (
    verify_run, verify_jobs, verify_artifact, verify_archive, Port,
)

class Dw89Transport:
    """Existing audited deployment/API, new typed dispatch boundary. Not enabled in
    the fixture-only canonical Host. Operator must use a new approved live path.
    """
    def __init__(self,api,publication,full_deployment):
        check(type(api) is deployment.API,'RESEARCH_LIVE_API');self.api=api;self.publication=publication;self.full_deployment=full_deployment;self.scope=deployment_identity(full_deployment)
    def preflight(self):
        actual=deployment.deployed(self.api,self.publication);check(actual==self.full_deployment,'RESEARCH_LIVE_DEPLOYMENT_CHANGED');return self.scope
    def matching(self,cid,created):
        check(j.hex64(cid) and type(created) is int,'RESEARCH_MATCH_SCOPE');q=urlencode(dict(event='workflow_dispatch',branch='main',head_sha=self.scope['head'],created='>='+datetime.fromtimestamp(created-5,timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),per_page=100));data=self.api.get('/actions/workflows/'+str(self.scope['workflow_id'])+'/runs?'+q);check(data['total_count']==len(data['workflow_runs'])<=100,'RESEARCH_RUN_LIST');return [x for x in data['workflow_runs'] if x['display_title']=='DW89 Short '+cid]
    def dispatch_once(self,cid,plan,expires):
        check(j.hex64(cid) and type(expires) is int and plan['cycle'] in (0,1),'RESEARCH_LIVE_DISPATCH_SCOPE');science.check_plan(plan);p=self.scope
        inp=dict(campaign_id=cid,expected_head=p['head'],expires=str(expires),plan_b64=base64.b64encode(campaign.canonical(plan)).decode('ascii'),audit_sha256=p['audit_sha256'],confirmation=entry.confirmation(cid,p['head'],expires,plan,p['audit_sha256']))
        req=Request('https://api.github.com/repos/'+workflow.REPO+'/actions/workflows/'+str(p['workflow_id'])+'/dispatches',data=campaign.canonical(dict(ref='main',inputs=inp)),headers={'Authorization':'Bearer '+self.api.token,'Accept':'application/vnd.github+json','Content-Type':'application/json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'codexia-dw92b'},method='POST')
        with self.api.opener.open(req,timeout=45) as response:status=response.status;raw=response.read(100001)
        check(status in (200,201,204) and len(raw)<=100000,'RESEARCH_DISPATCH_RESPONSE')
        if status==204:check(not raw,'RESEARCH_DISPATCH_BODY');return None
        value=campaign.strict_json(raw);rid=value.get('workflow_run_id',value.get('id'));check(workflow.positive_int(rid),'RESEARCH_DISPATCH_RUN_ID');return rid
    def run(self,rid):return self.api.run(rid)
    def jobs(self,rid):return self.api.get('/actions/runs/'+str(rid)+'/jobs?per_page=100')
    def artifacts(self,rid):return self.api.artifacts(rid)
    def archive(self,aid):return self.api.archive(aid)


class PinnedDw89Transport(Dw89Transport):
    """Explicit canonical live adapter for PR76; old generic adapter unchanged."""
    def __init__(self,api,full_deployment):
        from tools import dw92d_research_deployment_v1 as pinned
        super().__init__(api,pinned.publication(),pinned.validate(full_deployment))
    def preflight(self):
        from tools import dw92d_research_deployment_v1 as pinned
        actual=pinned.verified(self.api)
        check(actual==self.full_deployment,'RESEARCH_LIVE_DEPLOYMENT_CHANGED');return self.scope

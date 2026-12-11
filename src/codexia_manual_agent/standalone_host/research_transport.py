"""Bounded DW89 typed dispatch transport, distinct from authority admission."""
import base64
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request

from codexia_manual_agent.standalone_host import program_authority as j
from codexia_manual_agent.standalone_host import research_protocol as science
from codexia_manual_agent.standalone_host import research_science as c
from codexia_manual_agent.standalone_host import research_evidence as evidence
from codexia_manual_agent.standalone_host import research_remote_contract as remote
from codexia_manual_agent.standalone_host import research_deployment as pinned
from codexia_manual_agent.standalone_host.research_identity import check, positive_int, deployment_identity

def confirmation(cid, head, expires, plan, audit_sha):
    return ':'.join(('RUN-DW89', cid, head, str(expires), plan['protocol_sha256'], audit_sha))



class ResearchTransport:
    """Shared typed operations; concrete trusted adapter verifies deployment."""
    def matching(self,cid,created):
        check(j.hex64(cid) and type(created) is int,'RESEARCH_MATCH_SCOPE');q=urlencode(dict(event='workflow_dispatch',branch='main',head_sha=self.scope['head'],created='>='+datetime.fromtimestamp(created-5,timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),per_page=100));data=self.api.get('/actions/workflows/'+str(self.scope['workflow_id'])+'/runs?'+q);check(data['total_count']==len(data['workflow_runs'])<=100,'RESEARCH_RUN_LIST');return [x for x in data['workflow_runs'] if x['display_title']=='DW89 Short '+cid]
    def dispatch_once(self,cid,plan,expires):
        check(j.hex64(cid) and type(expires) is int and plan['cycle'] in (0,1),'RESEARCH_LIVE_DISPATCH_SCOPE');science.check_plan(plan);p=self.scope
        inp=dict(campaign_id=cid,expected_head=p['head'],expires=str(expires),plan_b64=base64.b64encode(c.canonical(plan)).decode('ascii'),audit_sha256=p['audit_sha256'],confirmation=confirmation(cid,p['head'],expires,plan,p['audit_sha256']))
        req=Request('https://api.github.com/repos/'+remote.REPO+'/actions/workflows/'+str(p['workflow_id'])+'/dispatches',data=c.canonical(dict(ref='main',inputs=inp)),headers={'Authorization':'Bearer '+self.api.token,'Accept':'application/vnd.github+json','Content-Type':'application/json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'codexia-dw92b'},method='POST')
        with self.api.opener.open(req,timeout=45) as response:status=response.status;raw=response.read(100001)
        check(status in (200,201,204) and len(raw)<=100000,'RESEARCH_DISPATCH_RESPONSE')
        if status==204:check(not raw,'RESEARCH_DISPATCH_BODY');return None
        value=evidence.strict_json(raw);rid=value.get('workflow_run_id',value.get('id'));check(positive_int(rid),'RESEARCH_DISPATCH_RUN_ID');return rid
    def run(self,rid):return self.api.run(rid)
    def jobs(self,rid):return self.api.get('/actions/runs/'+str(rid)+'/jobs?per_page=100')
    def artifacts(self,rid):return self.api.artifacts(rid)
    def archive(self,aid):return self.api.archive(aid)


class PinnedDw89Transport(ResearchTransport):
    """Only the exact PR76 deployment is admissible on the product route."""
    def __init__(self,api,full_deployment):
        check(type(api) is pinned.API,'RESEARCH_LIVE_API')
        self.api=api
        self.full_deployment=pinned.validate(full_deployment)
        self.scope=deployment_identity(self.full_deployment)

    def preflight(self):
        actual=pinned.verified(self.api)
        check(actual==self.full_deployment,'RESEARCH_LIVE_DEPLOYMENT_CHANGED')
        return self.scope

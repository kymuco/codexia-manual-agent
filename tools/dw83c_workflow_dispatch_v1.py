"""One exact workflow_dispatch with durable intent and acknowledged run recovery.

Host supplies an independently approved grant. No scheduling, rerun, artifact
claim, or automatic recovery of an unacknowledged POST. One Work owner assumed.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import quote

from codexia_manual_agent.capability_core import (
    CapabilityBinding, CapabilityHostBridge, CapabilityHostRequest,
    CapabilityNeedState, CapabilityOutcome, project_capability_handoff,
    project_capability_need,
)
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from tools import dw6_github_pr_gate_v1 as gate

HOST_ID = 'standalone.github-workflow-dispatch-v1'
OPERATION = 'dispatch-workflow'
BINDING = CapabilityBinding.create(capability_id='github-workflow-dispatch',
    version='1.0.0', contract_digest=gate._sha256('DW83C1: one exact workflow_dispatch; returned run ID; verify identity; no replay or completion'))


def require(ok, reason):
    if not ok:
        raise gate.GateStop(reason)


@dataclass(frozen=True)
class DispatchGrant:
    work_id: str
    need_digest: str
    repository: str
    actor: str
    workflow_id: int
    workflow_path: str
    workflow_sha256: str
    ref: str
    head_sha: str
    inputs_json: str
    store_path: str
    expires_unix: int

    def __post_init__(self):
        gate._valid(self.work_id, gate.UUID_RE, 'work_id')
        gate._valid(self.need_digest, gate.SHA256_RE, 'need_digest')
        gate._endpoint(self.repository, 'actions/workflows')
        require(type(self.actor) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}', self.actor), 'INVALID_ACTOR')
        require(type(self.workflow_id) is int and self.workflow_id > 0, 'INVALID_WORKFLOW_ID')
        require(type(self.workflow_path) is str and re.fullmatch(r'\.github/workflows/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,120}\.ya?ml', self.workflow_path), 'INVALID_WORKFLOW_PATH')
        gate._valid(self.workflow_sha256, gate.SHA256_RE, 'workflow_sha256')
        gate._valid(self.ref, gate.BRANCH_RE, 'ref')
        require('..' not in self.ref and '//' not in self.ref and not self.ref.endswith(('/', '.', '.lock')) and all(not p.startswith('.') for p in self.ref.split('/')), 'INVALID_REF')
        gate._valid(self.head_sha, gate.SHA_RE, 'head_sha')
        require(type(self.inputs_json) is str and len(self.inputs_json.encode('utf-8')) <= 8192, 'INVALID_INPUTS')
        inputs = json.loads(self.inputs_json)
        require(type(inputs) is dict and len(inputs) <= 10 and all(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]{0,63}', k) and type(v) is str for k,v in inputs.items()) and gate._json(inputs) == self.inputs_json, 'INVALID_INPUTS')
        require(type(self.store_path) is str and Path(self.store_path).is_absolute(), 'INVALID_STORE_PATH')
        require(type(self.expires_unix) is int and self.expires_unix > 0, 'INVALID_EXPIRY')

    @property
    def parameters(self):
        return {k: getattr(self,k) for k in ('repository','actor','workflow_id','workflow_path','workflow_sha256','ref','head_sha','inputs_json')}

    @property
    def payload(self):
        return {'ref':self.ref, 'inputs':json.loads(self.inputs_json)}

    @property
    def digest(self):
        return gate._sha256(gate._json({'schema':'codexia.dw83c1.dispatch-grant.v1','max_dispatches':1,'host_id':HOST_ID,**asdict(self)}))


class GitHubDispatchApi:
    """Reuse the DW7.13 gh protocol, explicitly pin API version and host.

    Only trusted port calls this transport; all endpoints are constructed there.
    No subprocess retry, shell, or credential extraction.
    """
    def __init__(self, grant: DispatchGrant):
        require(isinstance(grant, DispatchGrant), 'INVALID_TRANSPORT_SCOPE')
        self.grant = grant
        self.post_called = False
        repo = 'repos/' + grant.repository
        workflow = repo + f'/actions/workflows/{grant.workflow_id}'
        self.reads = {'user', repo, workflow,
                      repo+'/contents/'+quote(grant.workflow_path,safe='/')+'?ref='+grant.head_sha,
                      repo+'/git/ref/heads/'+quote(grant.ref,safe='/')}
        self.run_pattern = re.compile(re.escape(repo+'/actions/runs/')+r'[1-9][0-9]*')
        self.dispatch_endpoint = workflow+'/dispatches'

    def call(self, method, endpoint, body=None):
        require((method == 'GET' and body is None and (endpoint in self.reads or self.run_pattern.fullmatch(endpoint))) or
                (method == 'POST' and not self.post_called and endpoint == self.dispatch_endpoint and body == self.grant.payload), 'DISPATCH_API_DENIED')
        if method == 'POST':
            self.post_called = True
        argv = ['gh','api','--hostname','github.com','--method',method,'--header','Accept: application/vnd.github+json','--header','X-GitHub-Api-Version: 2026-03-10']
        if body is not None:
            argv += ['--input','-']
        p = subprocess.run(argv+[endpoint], input=None if body is None else gate._json(body), capture_output=True, text=True, encoding='utf-8', timeout=60, check=False)
        require(p.returncode == 0, 'DISPATCH_API_FAILED_OR_UNCONFIRMED')
        result = json.loads(p.stdout)
        require(type(result) is dict, 'DISPATCH_API_RESPONSE_INVALID')
        return result


class GitHubWorkflowDispatchPort:
    host_id = HOST_ID

    def __init__(self, *, store: SqliteWorkStore, grant: DispatchGrant, approved_digest: str, api):
        require(isinstance(store, SqliteWorkStore) and isinstance(grant, DispatchGrant) and approved_digest == grant.digest, 'EXACT_HOST_APPROVAL_REQUIRED')
        self.store, self.grant, self.api = store, grant, api
        self.approved_digest = approved_digest
        self.store_path = str(store.path.resolve(strict=True))
        require(self.store_path == grant.store_path, 'DISPATCH_STORE_CHANGED')
        self.journal = Path(self.store_path + '.github-workflow-dispatch-v1')

    def _request(self, request, *, pending):
        require(isinstance(request, CapabilityHostRequest), 'INVALID_HOST_REQUEST')
        n,h,g = request.need.need, request.handoff,self.grant
        require(g.digest == self.approved_digest and n.work_id == g.work_id and n.need_digest == g.need_digest and n.binding == BINDING and n.operation == OPERATION and dict(n.parameters) == g.parameters and h.host_id == self.host_id, 'DISPATCH_SCOPE_MISMATCH')
        events = self.store.events(n.work_id)
        canonical = project_capability_need(events,n.need_id)
        require(canonical.need == n and project_capability_handoff(events,n.need_id) == h, 'DISPATCH_CANONICAL_BINDING_CHANGED')
        if pending:
            snap = self.store.snapshot(n.work_id)
            require(canonical.state is CapabilityNeedState.PENDING and snap.state is WorkState.ACTIVE and snap.revision == h.start_revision+1 and snap.last_event_digest == h.to_event().event_digest, 'DISPATCH_FRONTIER_CHANGED')
        return canonical

    def _paths(self, request):
        stem = self.journal / request.handoff.handoff_id
        return tuple(stem.with_suffix(s) for s in ('.admitted.json','.ack.json','.outcome.json'))

    def _identity(self, request):
        return {'schema':'codexia.dw83c1.dispatch.v1','grant':asdict(self.grant),'grant_digest':self.grant.digest,'handoff_digest':request.handoff.handoff_digest}

    def _get(self,suffix):
        return self.api.call('GET',gate._endpoint(self.grant.repository,suffix))

    def _preflight(self,request):
        g=self.grant
        self._request(request,pending=True)
        require(time.time() < g.expires_unix,'DISPATCH_GRANT_EXPIRED')
        require(self.api.call('GET','user').get('login')==g.actor,'DISPATCH_ACTOR_CHANGED')
        repo=self.api.call('GET','repos/'+g.repository)
        require(repo.get('full_name')==g.repository and repo.get('archived') is False,'DISPATCH_REPOSITORY_CHANGED')
        wf=self._get(f'actions/workflows/{g.workflow_id}')
        require(wf.get('id')==g.workflow_id and wf.get('state')=='active' and wf.get('path')==g.workflow_path,'DISPATCH_WORKFLOW_CHANGED')
        f=self._get('contents/'+quote(g.workflow_path,safe='/')+'?ref='+g.head_sha)
        require(f.get('encoding')=='base64' and f.get('path')==g.workflow_path and hashlib.sha256(base64.b64decode(''.join(f['content'].split()),validate=True)).hexdigest()==g.workflow_sha256,'DISPATCH_WORKFLOW_BYTES_CHANGED')
        require(self._get('git/ref/heads/'+quote(g.ref,safe='/')).get('object',{}).get('sha')==g.head_sha,'DISPATCH_HEAD_CHANGED')
        self._request(request,pending=True)
        require(time.time() < g.expires_unix,'DISPATCH_GRANT_EXPIRED')

    def _ack_id(self,ack,identity):
        require(type(ack) is dict and ack.get('identity')==identity,'DISPATCH_ACK_IDENTITY_CHANGED')
        rid=ack.get('run_id')
        require(type(rid) is int and rid>0,'DISPATCH_RUN_ID_INVALID')
        return rid

    def _verify_run(self,request,rid):
        g=self.grant
        self._request(request,pending=True)
        run=self._get(f'actions/runs/{rid}')
        require(all(run.get(k)==v for k,v in {'id':rid,'workflow_id':g.workflow_id,'head_sha':g.head_sha,'head_branch':g.ref,'event':'workflow_dispatch','run_attempt':1}.items()) and run.get('actor',{}).get('login')==g.actor and run.get('repository',{}).get('full_name')==g.repository and run.get('head_repository',{}).get('full_name')==g.repository,'DISPATCH_RUN_IDENTITY_CHANGED')
        self._request(request,pending=True)

    def _outcome(self,request,identity,rid):
        return CapabilityOutcome.succeeded(request.need,attempt_id='github-workflow-dispatch:'+request.handoff.handoff_id,attempt_digest=gate._sha256(gate._json(identity)),observation={'kind':'workflow-dispatch','scope':self.grant.parameters,'run_id':rid,'run_attempt':1,'run_identity_verified':True,'execution_verified':False,'completion_authorized':False})

    def submit(self,request):
        self._request(request,pending=True)
        admitted,ack_path,result_path=self._paths(request)
        require(not any(p.exists() for p in (admitted,ack_path,result_path)),'DISPATCH_ALREADY_ADMITTED_NO_REPLAY')
        self._preflight(request)
        identity=self._identity(request)
        gate._write_new(admitted,identity) # exclusive durable fence before POST
        self._request(request,pending=True)
        require(time.time()<self.grant.expires_unix,'DISPATCH_GRANT_EXPIRED')
        response=self.api.call('POST',gate._endpoint(self.grant.repository,f'actions/workflows/{self.grant.workflow_id}/dispatches'),self.grant.payload)
        ack={'identity':identity,'run_id':response.get('workflow_run_id')}
        rid=self._ack_id(ack,identity)
        gate._write_new(ack_path,ack) # preserve exact returned ID before readback
        self._verify_run(request,rid)
        require(json.loads(admitted.read_bytes())==identity and self._ack_id(json.loads(ack_path.read_bytes()),identity)==rid,'DISPATCH_JOURNAL_CHANGED')
        outcome=self._outcome(request,identity,rid)
        gate._write_new(result_path,{'identity':identity,'outcome':outcome.to_dict()})
        return outcome

    def recover(self,request):
        """GET only if ACK exists and local outcome is missing. Never resend."""
        canonical=self._request(request,pending=False)
        admitted,ack_path,result_path=self._paths(request)
        identity=self._identity(request)
        require(admitted.is_file() and json.loads(admitted.read_bytes())==identity,'DISPATCH_ADMISSION_MISSING_OR_CHANGED')
        require(ack_path.is_file(),'DISPATCH_UNACKNOWLEDGED_NO_REPLAY')
        rid=self._ack_id(json.loads(ack_path.read_bytes()),identity)
        if result_path.exists():
            saved=json.loads(result_path.read_bytes())
            require(saved.get('identity')==identity,'DISPATCH_RECEIPT_IDENTITY_CHANGED')
            outcome=CapabilityOutcome.from_dict(saved['outcome'])
            expected=self._outcome(request,identity,rid)
            require(outcome.attempt_id==expected.attempt_id and outcome.attempt_digest==expected.attempt_digest and outcome.need_digest==expected.need_digest and outcome.status==expected.status and outcome.observation==expected.observation,'DISPATCH_OUTCOME_BINDING_CHANGED')
        else:
            require(canonical.outcome is None,'DISPATCH_CANONICAL_RECEIPT_MISSING')
            self._verify_run(request,rid)
            require(json.loads(admitted.read_bytes())==identity and self._ack_id(json.loads(ack_path.read_bytes()),identity)==rid,'DISPATCH_JOURNAL_CHANGED')
            outcome=self._outcome(request,identity,rid)
            gate._write_new(result_path,{'identity':identity,'outcome':outcome.to_dict()})
        if canonical.outcome is not None:
            require(canonical.outcome==outcome,'DISPATCH_CANONICAL_OUTCOME_CONFLICT')
            return canonical
        self._request(request,pending=True)
        return CapabilityHostBridge(self.store).record_outcome(outcome,host_id=self.host_id)

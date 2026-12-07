"""Bounded GET-only observation of an exact canonical workflow dispatch.

One observation per Need. No polling loop, rerun, artifact or completion claim.
Host supplies scope; one Work progression owner and trusted local files assumed.
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from codexia_manual_agent.capability_core import (
    CapabilityBinding, CapabilityHostBridge, CapabilityHostRequest,
    CapabilityNeedState, CapabilityOutcome, project_capability_handoff,
    project_capability_need,
)
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from tools import dw6_github_pr_gate_v1 as gate
from tools import dw83c_workflow_dispatch_v1 as dispatch

HOST_ID = 'standalone.github-run-observation-v1'
OPERATION = 'observe-workflow-run'
BINDING = CapabilityBinding.create(capability_id='github-run-observation',
    version='1.0.0', contract_digest=gate._sha256('DW83C2: canonical dispatch; exact run attempt; bounded GET; durable snapshot; no replay or completion'))

PENDING = {'requested', 'waiting', 'pending', 'queued', 'in_progress'}
CONCLUSIONS = {'success', 'failure', 'cancelled', 'timed_out', 'action_required', 'neutral', 'skipped', 'stale', 'startup_failure'}


def require(ok, reason):
    if not ok:
        raise gate.GateStop(reason)


@dataclass(frozen=True)
class RunObservationScope:
    work_id: str
    need_digest: str
    dispatch_need_id: str
    dispatch_outcome_id: str
    dispatch_outcome_digest: str
    repository: str
    run_id: int
    run_attempt: int
    store_path: str

    def __post_init__(self):
        for k in ('work_id', 'dispatch_need_id', 'dispatch_outcome_id'):
            gate._valid(getattr(self,k), gate.UUID_RE,k)
        for k in ('need_digest','dispatch_outcome_digest'):
            gate._valid(getattr(self,k),gate.SHA256_RE,k)
        gate._endpoint(self.repository,'actions/runs')
        require(type(self.run_id) is int and self.run_id > 0 and type(self.run_attempt) is int and self.run_attempt == 1,'INVALID_RUN_IDENTITY')
        require(type(self.store_path) is str and Path(self.store_path).is_absolute(),'INVALID_STORE_PATH')

    @property
    def parameters(self):
        return {k:v for k,v in asdict(self).items() if k not in {'work_id','need_digest','store_path'}}

    @property
    def run_endpoint(self):
        return gate._endpoint(self.repository,f'actions/runs/{self.run_id}')

    @property
    def jobs_endpoint(self):
        return self.run_endpoint+f'/attempts/{self.run_attempt}/jobs?per_page=100'


class GitHubRunObservationApi:
    """A narrow transport, not a general GitHub API client."""
    def __init__(self, scope):
        require(isinstance(scope,RunObservationScope),'INVALID_OBSERVATION_SCOPE')
        self.scope=scope

    def call(self, method, endpoint, body=None):
        require(method=='GET' and body is None and endpoint in {self.scope.run_endpoint,self.scope.jobs_endpoint},'RUN_OBSERVATION_API_DENIED')
        p=subprocess.run(['gh','api','--hostname','github.com','--method','GET',
            '--header','Accept: application/vnd.github+json','--header','X-GitHub-Api-Version: 2026-03-10',endpoint],
            capture_output=True,text=True,encoding='utf-8',timeout=60,check=False)
        require(p.returncode==0,'RUN_OBSERVATION_GET_FAILED')
        value=json.loads(p.stdout)
        require(type(value) is dict,'RUN_OBSERVATION_RESPONSE_INVALID')
        return value


class GitHubRunObservationPort:
    host_id=HOST_ID

    def __init__(self, *, store, scope, api):
        require(isinstance(store,SqliteWorkStore) and isinstance(scope,RunObservationScope),'INVALID_HOST_CONFIGURATION')
        self.store,self.scope,self.api=store,scope,api
        require(str(store.path.resolve(strict=True))==scope.store_path,'OBSERVATION_STORE_CHANGED')
        self.journal=Path(scope.store_path+'.github-run-observation-v1')

    def _source(self, events, need):
        s=self.scope
        source=project_capability_need(events,s.dispatch_need_id)
        o=source.outcome
        h=project_capability_handoff(events,s.dispatch_need_id)
        require(source.state is CapabilityNeedState.SUCCEEDED and o is not None and h is not None and h.host_id==dispatch.HOST_ID
            and source.need.binding==dispatch.BINDING and source.need.operation==dispatch.OPERATION
            and source.need.workflow_run_id==need.workflow_run_id
            and o.outcome_id==s.dispatch_outcome_id and o.outcome_digest==s.dispatch_outcome_digest,'DISPATCH_SOURCE_CHANGED')
        obs=o.observation
        require(obs.get('kind')=='workflow-dispatch' and dict(obs.get('scope',{}))==dict(source.need.parameters)
            and obs.get('run_identity_verified') is True and obs.get('execution_verified') is False
            and obs.get('completion_authorized') is False and obs.get('run_id')==s.run_id
            and obs.get('run_attempt')==s.run_attempt and source.need.parameters.get('repository')==s.repository,'DISPATCH_SOURCE_SCOPE_CHANGED')
        return dict(source.need.parameters)

    def _request(self, request, *, pending):
        require(isinstance(request,CapabilityHostRequest),'INVALID_HOST_REQUEST')
        n,h,s=request.need.need,request.handoff,self.scope
        require(n.work_id==s.work_id and n.need_digest==s.need_digest and n.binding==BINDING
            and n.operation==OPERATION and dict(n.parameters)==s.parameters and h.host_id==HOST_ID,'OBSERVATION_SCOPE_MISMATCH')
        events=self.store.events(n.work_id)
        current=project_capability_need(events,n.need_id)
        require(current.need==n and project_capability_handoff(events,n.need_id)==h,'OBSERVATION_CANONICAL_BINDING_CHANGED')
        source=self._source(events,n)
        if pending:
            snap=self.store.snapshot(n.work_id)
            require(current.state is CapabilityNeedState.PENDING and snap.state is WorkState.ACTIVE
                and snap.revision==h.start_revision+1 and snap.last_event_digest==h.to_event().event_digest,'OBSERVATION_FRONTIER_CHANGED')
        return current,source

    def _paths(self,request):
        stem=self.journal/request.handoff.handoff_id
        return stem.with_suffix('.admitted.json'),stem.with_suffix('.outcome.json')

    def _identity(self,request):
        return {'schema':'codexia.dw83c2.run-observation.v1','scope':asdict(self.scope),'handoff_digest':request.handoff.handoff_digest}

    def _run(self,value,source):
        s=self.scope
        require(type(value) is dict and all(value.get(k)==v for k,v in {'id':s.run_id,'workflow_id':source['workflow_id'],
            'head_sha':source['head_sha'],'head_branch':source['ref'],'event':'workflow_dispatch','run_attempt':s.run_attempt}.items())
            and value.get('actor',{}).get('login')==source['actor'] and value.get('repository',{}).get('full_name')==s.repository
            and value.get('head_repository',{}).get('full_name')==s.repository,'OBSERVED_RUN_IDENTITY_CHANGED')
        status,conclusion=value.get('status'),value.get('conclusion')
        require(type(status) is str and ((status in PENDING and conclusion is None) or
            (status=='completed' and type(conclusion) is str and conclusion in CONCLUSIONS)),'RUN_STATE_UNRECOGNIZED')
        return {'status':status,'conclusion':conclusion}

    def _jobs(self,value,source):
        s=self.scope
        require(type(value) is dict and type(value.get('jobs')) is list and type(value.get('total_count')) is int
            and value['total_count']==len(value['jobs'])<=100,'RUN_JOB_LIST_INCOMPLETE')
        jobs=[]; seen=set()
        for j in value['jobs']:
            require(type(j) is dict and type(j.get('id')) is int and j['id']>0 and j['id'] not in seen
                and j.get('run_id')==s.run_id and ('run_attempt' not in j or j['run_attempt']==s.run_attempt)
                and j.get('head_sha')==source['head_sha'], 'RUN_JOB_IDENTITY_CHANGED')
            require(type(j.get('name')) is str and 0<len(j['name'])<=1024 and j.get('status')=='completed'
                and type(j.get('conclusion')) is str and j['conclusion'] in CONCLUSIONS,'RUN_JOB_STATE_UNRECOGNIZED')
            seen.add(j['id'])
            jobs.append({k:j[k] for k in ('id','name','status','conclusion')})
        return sorted(jobs,key=lambda j:j['id'])

    def submit(self,request):
        _,source=self._request(request,pending=True)
        admitted,result=self._paths(request)
        require(not result.exists(),'OBSERVATION_ALREADY_RECORDED')
        identity=self._identity(request)
        gate._write_new(admitted,identity)
        def get(endpoint):
            self._request(request,pending=True)
            require(endpoint in {self.scope.run_endpoint,self.scope.jobs_endpoint},'RUN_OBSERVATION_API_DENIED')
            return self.api.call('GET',endpoint)
        state=self._run(get(self.scope.run_endpoint),source)
        terminal=state['status']=='completed'
        jobs=[]
        if terminal:
            jobs=self._jobs(get(self.scope.jobs_endpoint),source)
            require(state['conclusion']!='success' or any(j['conclusion']=='success' for j in jobs),'SUCCESSFUL_RUN_JOBS_MISSING')
            require(self._run(get(self.scope.run_endpoint),source)==state,'RUN_STATE_CHANGED_DURING_OBSERVATION')
        self._request(request,pending=True)
        require(json.loads(admitted.read_bytes())==identity,'OBSERVATION_ADMISSION_CHANGED')
        obs={'kind':'workflow-run-observation','scope':self.scope.parameters,'dispatch_scope':source,
            'run':state,'terminal':terminal,'jobs':jobs,'jobs_observed':terminal,'remote_get_calls':3 if terminal else 1,
            'artifacts_verified':False,'completion_authorized':False}
        outcome=CapabilityOutcome.succeeded(request.need,attempt_id='github-run-observation:'+request.handoff.handoff_id,
            attempt_digest=gate._sha256(gate._json(identity)),observation=obs)
        gate._write_new(result,{'identity':identity,'outcome':outcome.to_dict()})
        return outcome

    def recover(self,request):
        """Recover saved observation only; no GET, no new observation."""
        current,source=self._request(request,pending=False)
        admitted,result=self._paths(request); identity=self._identity(request)
        require(admitted.is_file() and json.loads(admitted.read_bytes())==identity,'OBSERVATION_ADMISSION_MISSING_OR_CHANGED')
        require(result.is_file(),'OBSERVATION_RECEIPT_MISSING')
        saved=json.loads(result.read_bytes())
        require(saved.get('identity')==identity,'OBSERVATION_RECEIPT_CHANGED')
        o=CapabilityOutcome.from_dict(saved['outcome']); obs=o.observation
        require(o.attempt_id=='github-run-observation:'+request.handoff.handoff_id
            and o.attempt_digest==gate._sha256(gate._json(identity)) and o.need_digest==request.need.need.need_digest
            and o.status.value=='succeeded' and obs.get('kind')=='workflow-run-observation'
            and dict(obs.get('scope',{}))==self.scope.parameters and dict(obs.get('dispatch_scope',{}))==source
            and obs.get('artifacts_verified') is False and obs.get('completion_authorized') is False,'OBSERVATION_OUTCOME_BINDING_CHANGED')
        if current.outcome is not None:
            require(current.outcome==o,'OBSERVATION_CANONICAL_OUTCOME_CONFLICT')
            return current
        self._request(request,pending=True)
        return CapabilityHostBridge(self.store).record_outcome(o,host_id=HOST_ID)

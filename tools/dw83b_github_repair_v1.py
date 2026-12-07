"""One explicitly approved existing-draft repair, through Gen2, not DW6 drive."""
from __future__ import annotations

import base64
import hashlib
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import quote

from codexia_manual_agent.capability_core import (
    CapabilityBinding, CapabilityHostBridge, CapabilityHostRequest, CapabilityNeedState,
    CapabilityOutcome, project_capability_need, project_capability_handoff,
)
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from tools import dw6_ci_repair_v1 as repair, dw6_github_pr_gate_v1 as gate
from tools import dw6_autochat_v1 as a
from tools import dw83b_github_ci_observation_v1 as ci

HOST_ID = 'standalone.github-ci-repair-v1'
OPERATION = 'repair-draft-pr'
BINDING = CapabilityBinding.create(capability_id='github-ci-repair', version='1.0.0',
    contract_digest=gate._sha256('DW83B3: failed CI; exact single approved repair plan; existing draft files only; no replay'))


def require(ok, reason):
    if not ok:
        raise gate.GateStop(reason)


def source(directory, source_plan_sha256, repository, pr_number):
    plan = gate._read_plan(directory, source_plan_sha256)
    p, r, _ = gate._state_paths(directory, source_plan_sha256)
    raw = (p.read_bytes(), r.read_bytes())
    receipt = json.loads(raw[1])
    require(plan['repo'] == repository and plan['branch'] != plan['base_branch']
            and plan['branch'].startswith('codexia/') and receipt.get('phase') == 'draft_pr_created'
            and receipt.get('plan_sha256') == source_plan_sha256
            and receipt.get('pr_number') == pr_number and receipt.get('url') ==
            f'https://github.com/{repository}/pull/{pr_number}', 'REPAIR_SOURCE_MISMATCH')
    require(gate._bounded_files({'files':[{'path': f['path'], 'content':f['content']}
            for f in plan['files']]}, None, tuple(plan['allowed_prefixes'])) == plan['files'],
            'REPAIR_SOURCE_PATHS_INVALID')
    require(p.read_bytes() == raw[0] and gate._read_plan(directory, source_plan_sha256) == plan,
            'REPAIR_SOURCE_PLAN_CHANGED')
    return plan, raw


def legacy_state(plan, pr_number, head_sha, ci_outcome_id):
    grant = {'repo':plan['repo'], 'pr_number':pr_number, 'branch':plan['branch'],
             'base_branch':plan['base_branch'], 'allowed_paths':[f['path'] for f in plan['files']],
             'source_plan_sha256':plan['plan_sha256'], 'head_sha':head_sha,
             'ci_outcome_id':ci_outcome_id, 'max_repairs':1}
    return {'grant':grant, 'grant_sha256':a._sha(a._canonical(grant)), 'active_head_sha':head_sha}


def prepare_repair_plan(*, directory, repository, source_plan_sha256, pr_number, head_sha,
                        ci_outcome_id, worker_text, worker_id, controller_id, api):
    """Read-only preview. Trusted host supplies verified Worker and Controller identities.

    Not a grant; no cognition, file writes or remote mutations. Caller must
    review the returned exact plan before issuing the single-turn grant.
    """
    gate._valid(head_sha, gate.SHA_RE, 'head_sha')
    for ident in (ci_outcome_id, worker_id, controller_id):
        gate._valid(ident, gate.UUID_RE, 'message_or_outcome_id')
    require(type(pr_number) is int and pr_number > 0, 'REPAIR_PR_INVALID')
    plan, _ = source(directory, source_plan_sha256, repository, pr_number)
    result = repair._edit_plan(state=legacy_state(plan, pr_number, head_sha, ci_outcome_id),
        directory=directory, worker_text=worker_text, worker_id=worker_id,
        controller_id=controller_id, api=_ReadApi(api, repository))
    validate_effective_plan(result)
    return result


def validate_effective_plan(plan):
    require(all(f["after_content"] and f["before_sha256"] != f["after_sha256"] for f in plan["files"]),
            "REPAIR_EMPTY_OR_NOOP_FILE")


class _ReadApi:
    def __init__(self, api, repo, fence=lambda: None):
        self.api, self.repo, self.fence = api, repo, fence

    def call(self, method, endpoint, body=None, *, not_found=False):
        require(method == 'GET' and body is None and endpoint.startswith('repos/' + self.repo + '/'),
                'REPAIR_READ_ONLY')
        self.fence()
        return self.api.call(method, endpoint, body, not_found=not_found)


@dataclass(frozen=True)
class RepairGrant:
    work_id: str
    need_digest: str
    repository: str
    source_plan_sha256: str
    repair_plan_sha256: str
    pr_number: int
    head_sha: str
    ci_need_id: str
    ci_outcome_id: str
    store_path: str
    gate_directory: str
    expires_unix: int

    def __post_init__(self):
        for x in (self.work_id, self.ci_need_id, self.ci_outcome_id):
            gate._valid(x, gate.UUID_RE, 'uuid')
        for x in (self.need_digest, self.source_plan_sha256, self.repair_plan_sha256):
            gate._valid(x, gate.SHA256_RE, 'digest')
        gate._endpoint(self.repository, 'pulls')
        gate._valid(self.head_sha, gate.SHA_RE, 'head_sha')
        require(type(self.pr_number) is int and self.pr_number > 0 and
                type(self.expires_unix) is int and self.expires_unix > 0, 'REPAIR_GRANT_INVALID')
        require(all(type(p) is str and Path(p).is_absolute() for p in
                    (self.store_path, self.gate_directory)), 'REPAIR_HOST_PATH_INVALID')

    @property
    def parameters(self):
        return {k:v for k,v in asdict(self).items() if k not in
                {'work_id','need_digest','store_path','gate_directory','expires_unix'}}

    @property
    def digest(self):
        return gate._sha256(gate._json({'schema':'codexia.dw83b3.repair-grant.v1',
              'max_repairs':1, 'host_id':HOST_ID, **asdict(self)}))


class _RepairApi(_ReadApi):
    def __init__(self, api, plan, fence, admit, base_sha):
        super().__init__(api, plan['repo'], fence)
        self.plan, self.admit, self.index = plan, admit, 0
        self.head = plan['head_sha']
        self.base_sha = base_sha
        self.expected = [(gate._endpoint(plan['repo'], 'contents/' + quote(f['path'], safe='/')),
            {'message':f"fix: CI validation for {f['path']} [Codexia]", 'branch':plan['branch'],
             'sha':f['before_blob_sha'], 'content':base64.b64encode(f['after_content'].encode()).decode('ascii')})
            for f in plan['files']]

    def call(self, method, endpoint, body=None, *, not_found=False):
        if method == 'GET':
            return super().call(method, endpoint, body, not_found=not_found)
        require(method == 'PUT' and not not_found and self.index < len(self.expected)
                and (endpoint, body) == self.expected[self.index], 'REPAIR_WRITE_DENIED')
        self.fence()
        pr = repair._pr(_ReadApi(self.api,self.repo,self.fence),self.repo,self.plan['pr_number'],
                        self.plan['branch'],self.plan['base_branch'],self.head)
        require(pr.get('number') == self.plan['pr_number'] and pr['base'].get('sha') == self.base_sha
                and all(pr[k].get('repo',{}).get('full_name','').casefold() == self.repo.casefold()
                        for k in ('head','base')), 'REPAIR_PR_SCOPE_CHANGED_BEFORE_WRITE')
        self.fence()
        if self.index == 0:
            self.admit()
            self.fence()
        self.index += 1
        response = self.api.call(method, endpoint, body)
        self.head = gate._valid(response['commit']['sha'],gate.SHA_RE,'commit_sha')
        return response


class GitHubCIRepairPort:
    host_id = HOST_ID

    def __init__(self, *, store, grant, approved_digest, worker_text, worker_id, controller_id, api):
        require(isinstance(store, SqliteWorkStore) and isinstance(grant, RepairGrant)
                and approved_digest == grant.digest, 'EXACT_HOST_APPROVAL_REQUIRED')
        self.store, self.grant, self.api = store, grant, api
        self.worker_text, self.worker_id, self.controller_id = worker_text, worker_id, controller_id
        self.directory = Path(grant.gate_directory).resolve(strict=True)
        require(str(store.path.resolve(strict=True)) == grant.store_path and
                str(self.directory) == grant.gate_directory, 'REPAIR_HOST_PATH_CHANGED')
        self.journal = Path(grant.store_path + '.github-ci-repair-v1')

    def _request(self, request, *, pending):
        require(isinstance(request, CapabilityHostRequest), 'INVALID_HOST_REQUEST')
        n, h, g = request.need.need, request.handoff, self.grant
        require(n.work_id == g.work_id and n.need_digest == g.need_digest and n.binding == BINDING
                and n.operation == OPERATION and dict(n.parameters) == g.parameters
                and h.host_id == self.host_id, 'REPAIR_SCOPE_MISMATCH')
        events = self.store.events(n.work_id)
        canonical = project_capability_need(events, n.need_id)
        require(canonical.need == n and project_capability_handoff(events, n.need_id) == h,
                'REPAIR_CANONICAL_BINDING_CHANGED')
        previous = project_capability_need(events, g.ci_need_id)
        o = previous.outcome
        require(previous.need.binding == ci.BINDING and previous.need.operation == ci.OPERATION
                and previous.need.workflow_run_id == n.workflow_run_id and o is not None
                and previous.state is CapabilityNeedState.SUCCEEDED and o.outcome_id == g.ci_outcome_id
                and o.observation.get('kind') == 'ci-observation' and
                dict(o.observation.get('scope', {})) == {'repository':g.repository,
                'plan_sha256':g.source_plan_sha256, 'pr_number':g.pr_number, 'head_sha':g.head_sha},
                'REPAIR_CI_EVIDENCE_MISMATCH')
        observed = o.to_dict()['observation']['ci']
        require(observed.get('status') == 'CI_FAILED' and observed.get('head_sha') == g.head_sha
                and observed.get('pr_number') == g.pr_number and observed.get('workflow_runs')
                and all(r['status'] == 'completed' for r in observed['workflow_runs'])
                and any(r['conclusion'] == 'failure' for r in observed['workflow_runs'])
                and observed.get('failed_steps'), 'REPAIR_REQUIRES_FAILED_CI')
        if pending:
            snap = self.store.snapshot(n.work_id)
            require(canonical.state is CapabilityNeedState.PENDING and snap.state is WorkState.ACTIVE
                    and snap.revision == h.start_revision + 1 and snap.last_event_digest == h.to_event().event_digest,
                    'REPAIR_FRONTIER_CHANGED')
        return canonical, observed

    def _source(self):
        g = self.grant
        plan, raw = source(self.directory,g.source_plan_sha256,g.repository,g.pr_number)
        previous = project_capability_need(self.store.events(g.work_id),g.ci_need_id).outcome
        require(previous is not None and previous.outcome_id == g.ci_outcome_id and
                previous.observation.get("gate_plan_file_sha256") == hashlib.sha256(raw[0]).hexdigest() and
                previous.observation.get("gate_publication_receipt_sha256") == hashlib.sha256(raw[1]).hexdigest(),
                "REPAIR_CI_SOURCE_DIGEST_CHANGED")
        return plan, raw

    def _identity(self, request):
        return {'schema':'codexia.dw83b3.repair.v1', 'grant':asdict(self.grant),
                'grant_digest':self.grant.digest, 'handoff_digest':request.handoff.handoff_digest}

    def _paths(self, request):
        stem = self.journal / request.handoff.handoff_id
        return tuple(stem.with_suffix(s) for s in ('.admitted.json','.effect.json','.outcome.json'))

    def _legacy_paths(self):
        digest = self.grant.repair_plan_sha256
        return (repair._plan_path(self.journal, digest),
                self.journal / 'ci_repair' / 'receipts' / (digest+'.json'),
                self.journal / 'ci_repair' / 'receipts' / (digest+'.lock'))

    def _effect(self, request):
        _, _, lock = self._legacy_paths()
        return {'identity':self._identity(request), 'lock_sha256':hashlib.sha256(lock.read_bytes()).hexdigest()}

    def _readback(self, request, *, reconcile_acknowledged=False):
        g = self.grant
        admitted, effect, _ = self._paths(request)
        plan_path, receipt_path, lock_path = self._legacy_paths()
        identity = self._identity(request)
        require(json.loads(admitted.read_bytes()) == identity and
                json.loads(effect.read_bytes()) == self._effect(request), 'REPAIR_EFFECT_FENCE_CHANGED')
        raw = tuple(p.read_bytes() for p in (plan_path,receipt_path,lock_path,effect))
        plan = repair._read_plan(self.journal, g.repair_plan_sha256)
        receipt = json.loads(raw[1]); source_plan, source_raw = self._source()
        require(json.loads(raw[2]) == {'phase':'admitted','plan_sha256':g.repair_plan_sha256}
                and receipt.get('plan_sha256') == g.repair_plan_sha256, 'REPAIR_RECEIPT_NOT_FINAL')
        # The legacy writer may acknowledge every PUT and still fail its final
        # PR GET. Preserve that ambiguous journal; only reconcile a complete
        # acknowledged ledger through the same independent readback below.
        ambiguous = receipt.get('phase') == 'blocked_ambiguous'
        writes = receipt.get('writes')
        require(type(writes) is list and len(writes) == len(plan['files']) > 0,
                'REPAIR_RECEIPT_NOT_FINAL')
        if ambiguous:
            require(reconcile_acknowledged and set(receipt) == {'phase','plan_sha256','writes'},
                    'REPAIR_RECEIPT_NOT_FINAL')
            candidate_head = writes[-1].get('commit') if type(writes[-1]) is dict else None
        else:
            require(receipt.get('phase') == 'completed' and receipt.get('pr_number') == g.pr_number,
                    'REPAIR_RECEIPT_NOT_FINAL')
            candidate_head = receipt.get('head_sha')
        require(plan['head_sha'] == g.head_sha and plan['repo'] == g.repository and plan['pr_number'] == g.pr_number
                and plan['branch'] == source_plan['branch'] and plan['base_branch'] == source_plan['base_branch']
                and plan['grant_sha256'] == legacy_state(source_plan,g.pr_number,g.head_sha,g.ci_outcome_id)['grant_sha256']
                and plan['worker_sha256'] == a._sha(self.worker_text) and plan['worker_message_id'] == self.worker_id
                and plan['controller_message_id'] == self.controller_id, 
                'REPAIR_PLAN_CHANGED')
        head = gate._valid(candidate_head,gate.SHA_RE,'head_sha')
        require(all(type(w) is dict and set(w) == {'path','commit','blob'} for w in writes) and
                writes[-1]['commit'] == head and head != g.head_sha, 'REPAIR_RECEIPT_WRITES_INVALID')
        def fence():
            self._request(request,pending=True)
            require(tuple(p.read_bytes() for p in (plan_path,receipt_path,lock_path,effect)) == raw and
                    self._source()[1] == source_raw,
                    'REPAIR_READBACK_SOURCE_CHANGED')
        api = _ReadApi(self.api,g.repository,fence)
        def get(suffix):
            return api.call('GET',gate._endpoint(g.repository,suffix))
        def pr_check():
            pr = repair._pr(api,g.repository,g.pr_number,plan['branch'],plan['base_branch'],head)
            require(pr.get('number') == g.pr_number and pr['base'].get('sha') == source_plan['base_sha']
                    and all(pr[k].get('repo',{}).get('full_name','').casefold() == g.repository.casefold()
                            for k in ('head','base')), 'REPAIR_PR_READBACK_MISMATCH')
        pr_check()
        repair._verify_exact_pr_file_set(api,g.repository,g.pr_number,plan['branch'],plan['base_branch'],
                                        {f['path'] for f in source_plan['files']})
        parent = g.head_sha
        edited = {}
        for w,f in zip(writes,plan['files'],strict=True):
            blob = repair._sha_blob(f['after_content'].encode())
            require(w['path'] == f['path'] and w['blob'] == blob and f['path'] not in edited,
                    'REPAIR_WRITE_RECEIPT_MISMATCH')
            commit = gate._valid(w['commit'],gate.SHA_RE,'commit')
            parents = get('git/commits/'+commit).get('parents')
            require(type(parents) is list and len(parents) == 1 and parents[0].get('sha') == parent,
                    'REPAIR_COMMIT_PARENT_MISMATCH')
            edited[f['path']] = blob
            parent = commit
        # Compare exact old/new commits, not merely mutable branch content.
        comparison = get(f'compare/{g.head_sha}...{head}')
        require(comparison.get('status') == 'ahead' and comparison.get('base_commit',{}).get('sha') == g.head_sha
                and comparison.get('merge_base_commit',{}).get('sha') == g.head_sha,
                'REPAIR_COMPARE_BINDING_INVALID')
        changed = comparison.get('files')
        require(type(changed) is list and len(changed) == len(edited) and
                all(f.get('status') == 'modified' and f.get('filename') in edited for f in changed)
                and {f['filename']:f['sha'] for f in changed} == edited, 'REPAIR_COMPARE_FILES_MISMATCH')
        for path,blob in edited.items():
            _,actual = repair._get_file(api,g.repository,plan['branch'],path)
            require(actual == blob,'REPAIR_REMOTE_BLOB_CHANGED')
        pr_check(); fence()
        return CapabilityOutcome.succeeded(request.need,attempt_id='github-ci-repair:'+request.handoff.handoff_id,
            attempt_digest=gate._sha256(gate._json(identity)),observation={'kind':'ci-repair', 'scope':g.parameters,
                'pr_number':g.pr_number,'branch':plan['branch'],'head_sha':head,
                'files':[{'path':p,'blob':b} for p,b in sorted(edited.items())],
                'repair_receipt_sha256':hashlib.sha256(raw[1]).hexdigest(),
                **({'repair_receipt_phase':'blocked_ambiguous',
                    'reconciliation':'complete_acknowledged_ledger_verified_by_readback'} if ambiguous else {}),
                'ci_verified':False,'completion_authorized':False})

    def submit(self, request):
        _, observed = self._request(request,pending=True); g=self.grant
        require(time.time() < g.expires_unix,'REPAIR_GRANT_EXPIRED')
        source_plan, raw = self._source()
        admitted,effect,result = self._paths(request); plan_path,receipt,lock=self._legacy_paths()
        require(not any(p.exists() for p in (admitted,effect,result,plan_path,receipt,lock)), 'REPAIR_ALREADY_ADMITTED')
        identity=self._identity(request)
        gate._write_new(admitted,identity)
        def fence():
            self._request(request,pending=True)
            require(time.time() < g.expires_unix,'REPAIR_GRANT_EXPIRED')
            require(json.loads(admitted.read_bytes()) == identity and
                    self._source()[1] == raw,
                    'REPAIR_ADMISSION_CHANGED')
        read_api=_ReadApi(self.api,g.repository,fence)
        scope=ci.ObservationScope(work_id=g.work_id,need_digest=g.need_digest,repository=g.repository,
             plan_sha256=g.source_plan_sha256,pr_number=g.pr_number,head_sha=g.head_sha)
        # Recheck CI immediately before preparing the approved plan; no stale failed run authorization.
        live=gate.check(state_dir=self.directory,plan_sha256=g.source_plan_sha256,
                        api=ci._ReadOnlyApi(self.api,scope,source_plan,fence))
        require(live == observed,'REPAIR_CI_CHANGED')
        state=legacy_state(source_plan,g.pr_number,g.head_sha,g.ci_outcome_id)
        plan=repair._edit_plan(state=state,directory=self.journal,worker_text=self.worker_text,
                               worker_id=self.worker_id,controller_id=self.controller_id,api=read_api)
        validate_effective_plan(plan)
        require(plan['plan_sha256'] == g.repair_plan_sha256,'REPAIR_APPROVED_PLAN_CHANGED')
        pr=repair._pr(read_api,g.repository,g.pr_number,plan['branch'],plan['base_branch'],g.head_sha)
        require(pr.get('number') == g.pr_number and pr['base'].get('sha') == source_plan['base_sha']
                and all(pr[k].get('repo',{}).get('full_name','').casefold() == g.repository.casefold()
                        for k in ('head','base')), 'REPAIR_PR_SCOPE_CHANGED')
        gate._write_new(plan_path,plan)
        def final_fence():
            fence()
            require(repair._read_plan(self.journal,g.repair_plan_sha256)==plan,'REPAIR_PLAN_CHANGED')
        def admit():
            final_fence()
            require(json.loads(lock.read_bytes()) == {'phase':'admitted','plan_sha256':g.repair_plan_sha256}
                    and json.loads(receipt.read_bytes()) == {'phase':'admitted','plan_sha256':g.repair_plan_sha256,'writes':[]},
                    'REPAIR_FIRST_WRITE_FRONTIER_INVALID')
            gate._write_new(effect,self._effect(request))
        api=_RepairApi(self.api,plan,final_fence,admit,source_plan['base_sha'])
        repair._publish(state={**state,'pending_plan_sha256':g.repair_plan_sha256,'last_worker_id':self.worker_id,
                              'expected_controller_id':self.controller_id},directory=self.journal,api=api)
        require(api.index==len(plan['files']),'REPAIR_WRITE_SEQUENCE_INCOMPLETE')
        outcome=self._readback(request)
        gate._write_new(result,{'identity':identity,'outcome':outcome.to_dict()})
        return outcome

    def recover(self,request):
        canonical,_=self._request(request,pending=False)
        admitted,effect,result=self._paths(request); identity=self._identity(request)
        require(json.loads(admitted.read_bytes())==identity and json.loads(effect.read_bytes())==self._effect(request),
                'REPAIR_EFFECT_FENCE_CHANGED')
        if result.exists():
            saved=json.loads(result.read_bytes()); require(saved.get('identity')==identity,'REPAIR_OUTCOME_IDENTITY_CHANGED')
            outcome=CapabilityOutcome.from_dict(saved['outcome'])
        else:
            require(canonical.outcome is None,'REPAIR_OUTCOME_MISSING')
            outcome=self._readback(request,reconcile_acknowledged=True)
            gate._write_new(result,{'identity':identity,'outcome':outcome.to_dict()})
        require(outcome.attempt_id=='github-ci-repair:'+request.handoff.handoff_id and
                outcome.attempt_digest==gate._sha256(gate._json(identity)) and
                outcome.need_digest==request.need.need.need_digest and outcome.observation.get('kind')=='ci-repair'
                and dict(outcome.observation.get('scope',{}))==self.grant.parameters and
                outcome.observation.get('ci_verified') is False and outcome.observation.get('completion_authorized') is False,
                'REPAIR_OUTCOME_BINDING_CHANGED')
        if canonical.outcome is not None:
            require(canonical.outcome==outcome,'REPAIR_CANONICAL_OUTCOME_CONFLICT')
            return canonical
        self._request(request,pending=True)
        return CapabilityHostBridge(self.store).record_outcome(outcome,host_id=self.host_id)

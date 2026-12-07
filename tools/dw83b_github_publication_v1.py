"""DW8.3B.2: exact, one-plan draft publication through the existing DW6 gate."""
from __future__ import annotations

import base64
import hashlib
import json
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

HOST_ID = 'standalone.github-draft-publication-v1'
OPERATION = 'publish-draft-pr'
BINDING = CapabilityBinding.create(capability_id='github-draft-publication',
    version='1.0.0', contract_digest=gate._sha256('DW83B2: exact approved plan; one draft PR; new files only; no replay; readback'))


def require(ok, reason):
    if not ok:
        raise gate.GateStop(reason)


def blob_sha(content):
    data = content.encode('utf-8')
    return hashlib.sha1(f'blob {len(data)}\0'.encode('ascii') + data).hexdigest()


@dataclass(frozen=True)
class PublicationGrant:
    work_id: str
    need_digest: str
    repository: str
    plan_sha256: str
    base_branch: str
    base_sha: str
    store_path: str
    gate_directory: str
    expires_unix: int

    def __post_init__(self):
        gate._valid(self.work_id, gate.UUID_RE, 'work_id')
        gate._valid(self.need_digest, gate.SHA256_RE, 'need_digest')
        gate._endpoint(self.repository, 'pulls')
        gate._valid(self.plan_sha256, gate.SHA256_RE, 'plan_digest')
        gate._valid(self.base_branch, gate.BRANCH_RE, 'base_branch')
        gate._valid(self.base_sha, gate.SHA_RE, 'base_sha')
        require(type(self.expires_unix) is int and self.expires_unix > 0, 'INVALID_EXPIRY')
        require(all(type(p) is str and Path(p).is_absolute() for p in
                    (self.store_path, self.gate_directory)), 'ABSOLUTE_HOST_PATH_REQUIRED')

    @property
    def parameters(self):
        return {k: getattr(self, k) for k in ('repository', 'plan_sha256', 'base_branch', 'base_sha')}

    @property
    def digest(self):
        return gate._sha256(gate._json({'schema':'codexia.dw83b2.publication-grant.v1',
              'max_publications':1, 'host_id':HOST_ID, **asdict(self)}))


class _PublicationApi:
    """Fence each call made by the existing gate to the approved exact plan."""
    def __init__(self, api, plan, check, admit_first_write):
        self.api, self.check = api, check
        self.admit_first_write = admit_first_write
        repo, branch = plan['repo'], plan['branch']
        endpoint = lambda suffix: gate._endpoint(repo, suffix)
        self.reads = [(endpoint('git/ref/heads/' + plan['base_branch']), False),
                      (endpoint('git/ref/heads/' + branch), True)] + [
            (endpoint('contents/' + quote(f['path'], safe='/') + '?ref=' +
                      quote(plan['base_branch'], safe='')), True) for f in plan['files']]
        self.writes = [('POST', endpoint('git/refs'),
                       {'ref':'refs/heads/' + branch, 'sha':plan['base_sha']})] + [
            ('PUT', endpoint('contents/' + quote(f['path'], safe='/')),
             {'message':f"feat: add {f['path']} [Codexia]", 'branch':branch,
              'content':base64.b64encode(f['content'].encode('utf-8')).decode('ascii')})
            for f in plan['files']] + [('POST', endpoint('pulls'),
            {'title':plan['title'], 'body':plan['body'], 'head':branch,
             'base':plan['base_branch'], 'draft':True})]
        self.index = 0
        self.branch_endpoint = endpoint('git/ref/heads/' + branch)
        self.expected_head = plan['base_sha']

    def call(self, method, endpoint, body=None, *, not_found=False):
        if method == 'GET':
            require((endpoint, not_found) in self.reads and body is None and self.index == 0,
                    'PUBLICATION_READ_DENIED')
        else:
            require(not not_found and self.index < len(self.writes) and
                    (method, endpoint, body) == self.writes[self.index], 'PUBLICATION_WRITE_DENIED')
        self.check()
        if method == 'GET':
            return self.api.call(method, endpoint, body, not_found=not_found)
        if self.index > 0:
            remote = self.api.call('GET', self.branch_endpoint)
            require(isinstance(remote, dict) and remote.get('object', {}).get('sha') == self.expected_head,
                    'PUBLICATION_BRANCH_HEAD_CHANGED')
            self.check()
        if self.index == 0:
            self.admit_first_write()
            self.check()
        self.index += 1  # never retry even if transport fails
        result = self.api.call(method, endpoint, body, not_found=not_found)
        if method == 'PUT':
            self.expected_head = gate._valid(result['commit']['sha'], gate.SHA_RE, 'commit_sha')
        return result


class GitHubDraftPublicationPort:
    """Trusted host supplies a reviewed plan and explicitly approved digest.

    The digest is a binding, not proof of human identity. No grant from model
    text, no automatic plan preparation, and no promotion of old pilot authority.
    """
    host_id = HOST_ID

    def __init__(self, *, store: SqliteWorkStore, grant: PublicationGrant, approved_digest: str, api):
        require(isinstance(store, SqliteWorkStore) and isinstance(grant, PublicationGrant)
                and approved_digest == grant.digest, 'EXACT_HOST_APPROVAL_REQUIRED')
        self.store, self.grant, self.api = store, grant, api
        self.store_path = str(store.path.resolve(strict=True))
        self.directory = Path(grant.gate_directory).resolve(strict=True)
        require(self.store_path == grant.store_path and str(self.directory) == grant.gate_directory,
                'PUBLICATION_HOST_PATH_CHANGED')
        self.journal = Path(self.store_path + '.github-draft-publication-v1')

    def _request(self, request, *, pending):
        require(isinstance(request, CapabilityHostRequest), 'INVALID_HOST_REQUEST')
        n, h, g = request.need.need, request.handoff, self.grant
        require(n.work_id == g.work_id and n.need_digest == g.need_digest and n.binding == BINDING
                and n.operation == OPERATION and dict(n.parameters) == g.parameters
                and h.host_id == self.host_id, 'PUBLICATION_SCOPE_MISMATCH')
        events = self.store.events(n.work_id)
        canonical = project_capability_need(events, n.need_id)
        require(canonical.need == n and project_capability_handoff(events, n.need_id) == h,
                'PUBLICATION_CANONICAL_BINDING_CHANGED')
        if pending:
            snap = self.store.snapshot(n.work_id)
            require(canonical.state is CapabilityNeedState.PENDING and snap.state is WorkState.ACTIVE
                    and snap.revision == h.start_revision + 1 and snap.last_event_digest == h.to_event().event_digest,
                    'PUBLICATION_FRONTIER_CHANGED')
        return canonical

    def _paths(self, request):
        stem = self.journal / request.handoff.handoff_id
        return stem.with_suffix('.admitted.json'), stem.with_suffix('.outcome.json')

    def _identity(self, request):
        return {'schema':'codexia.dw83b2.publication.v1', 'grant':asdict(self.grant),
                'grant_digest':self.grant.digest, 'handoff_digest':request.handoff.handoff_digest}

    def _effect_path(self, request):
        return self.journal / (request.handoff.handoff_id + '.effect.json')

    def _effect_identity(self, request, lock_bytes):
        return {'identity':self._identity(request),
                'gate_lock_sha256':hashlib.sha256(lock_bytes).hexdigest(),
                'first_write_admitted':True}

    def _require_effect(self, request):
        _, _, lock_path = gate._state_paths(self.directory, self.grant.plan_sha256)
        lock_bytes = lock_path.read_bytes()
        require(json.loads(self._effect_path(request).read_bytes()) ==
                self._effect_identity(request, lock_bytes), 'PUBLICATION_EFFECT_FENCE_CHANGED')

    def _plan(self):
        g = self.grant
        plan = gate._read_plan(self.directory, g.plan_sha256)
        require(plan['schema'] == gate.SCHEMA and plan['repo'] == g.repository and plan['base_branch'] == g.base_branch
                and plan['base_sha'] == g.base_sha and plan['branch'] != g.base_branch,
                'PUBLICATION_PLAN_SCOPE_CHANGED')
        files = gate._bounded_files({'files': [{'path': f['path'], 'content': f['content']}
                      for f in plan['files']]}, None, tuple(plan['allowed_prefixes']))
        require(files == plan['files'], 'PUBLICATION_PLAN_FILES_CHANGED')
        return plan

    def _readback(self, request, plan):
        """Observe only a complete gate receipt. Partial/ambiguous receipt stops."""
        g = self.grant
        plan_path, receipt_path, lock_path = gate._state_paths(self.directory, g.plan_sha256)
        raw = (plan_path.read_bytes(), receipt_path.read_bytes(), lock_path.read_bytes())
        self._require_effect(request)
        receipt = json.loads(raw[1])
        require(json.loads(raw[2]) == {'plan_sha256':g.plan_sha256,'status':'admitted'}, 'GATE_LOCK_INVALID')
        require(receipt.get('phase') == 'draft_pr_created' and receipt.get('plan_sha256') == g.plan_sha256,
                'PUBLICATION_RECEIPT_NOT_FINAL')
        number = receipt.get('pr_number')
        require(type(number) is int and number > 0 and receipt.get('url') ==
                f'https://github.com/{g.repository}/pull/{number}', 'PUBLICATION_RECEIPT_PR_INVALID')
        log = receipt.get('remote_writes')
        require(type(log) is list and len(log) == len(plan['files']) + 2 and
                log[0] == {'kind':'branch','name':plan['branch']} and
                log[-1] == {'kind':'draft_pr','number':number}, 'PUBLICATION_RECEIPT_LOG_INVALID')
        for item, f in zip(log[1:-1], plan['files'], strict=True):
            require(type(item) is dict and set(item) == {'kind','path','commit','blob'} and
                    item['kind'] == 'file' and item['path'] == f['path'] and
                    item['blob'] == blob_sha(f['content']), 'PUBLICATION_RECEIPT_FILE_INVALID')
            gate._valid(item['commit'], gate.SHA_RE, 'commit_sha')
        head = log[-2]['commit']
        def frontier():
            self._request(request, pending=True)
            require(self._plan() == plan and (plan_path.read_bytes(), receipt_path.read_bytes(),
                    lock_path.read_bytes()) == raw, 'PUBLICATION_READBACK_SOURCE_CHANGED')
        def get(suffix):
            frontier()
            return self.api.call('GET', gate._endpoint(g.repository, suffix))
        def check_pr():
            pr = get(f'pulls/{number}')
            require(type(pr) is dict and pr.get('number') == number and pr.get('state') == 'open'
                    and pr.get('draft') is True and pr.get('merged_at') is None
                    and pr.get('changed_files') == len(plan['files'])
                    and pr.get('head', {}).get('ref') == plan['branch']
                    and pr['head'].get('sha') == head and pr.get('base', {}).get('ref') == g.base_branch
                    and pr['base'].get('sha') == g.base_sha
                    and all(pr.get(k, {}).get('repo', {}).get('full_name', '').casefold() ==
                            g.repository.casefold() for k in ('head','base')), 'PUBLICATION_PR_READBACK_MISMATCH')
        check_pr()
        comparison = get(f'compare/{g.base_sha}...{head}')
        require(type(comparison) is dict and comparison.get('status') == 'ahead'
                and comparison.get('base_commit', {}).get('sha') == g.base_sha
                and comparison.get('merge_base_commit', {}).get('sha') == g.base_sha,
                'PUBLICATION_COMPARE_BINDING_INVALID')
        files = comparison.get('files')
        require(type(files) is list and len(files) == len(plan['files']), 'PUBLICATION_FILE_LIST_INVALID')
        expected = {f['path']:blob_sha(f['content']) for f in plan['files']}
        seen = {}
        for f in files:
            require(type(f) is dict and f.get('status') == 'added' and f.get('filename') in expected
                    and f['filename'] not in seen and f.get('sha') == expected[f['filename']],
                    'PUBLICATION_FILE_READBACK_MISMATCH')
            seen[f['filename']] = f['sha']
        require(seen == expected, 'PUBLICATION_FILES_CHANGED')
        branch = get('git/ref/heads/' + plan['branch'])
        require(branch.get('object', {}).get('sha') == head, 'PUBLICATION_BRANCH_MOVED')
        check_pr()
        frontier()
        identity = self._identity(request)
        return CapabilityOutcome.succeeded(request.need, attempt_id='github-draft-publication:' + request.handoff.handoff_id,
            attempt_digest=gate._sha256(gate._json(identity)), observation={
                'kind':'draft-publication', 'scope':g.parameters, 'pr_number':number,
                'url':receipt['url'], 'branch':plan['branch'], 'head_sha':head,
                'files':[{'path':p,'blob':b} for p,b in sorted(seen.items())],
                'gate_receipt_sha256':hashlib.sha256(raw[1]).hexdigest(),
                'ci_verified':False, 'completion_authorized':False})

    def submit(self, request):
        self._request(request, pending=True)
        require(time.time() < self.grant.expires_unix, 'PUBLICATION_GRANT_EXPIRED')
        plan = self._plan()
        path, receipt, lock = gate._state_paths(self.directory, self.grant.plan_sha256)
        require(not receipt.exists() and not lock.exists(), 'GATE_ALREADY_ADMITTED')
        raw = path.read_bytes()
        admitted, result_path = self._paths(request)
        require(not result_path.exists(), 'PUBLICATION_OUTCOME_EXISTS')
        identity = self._identity(request)
        gate._write_new(admitted, identity)
        def fence():
            self._request(request, pending=True)
            require(time.time() < self.grant.expires_unix, 'PUBLICATION_GRANT_EXPIRED')
            require(self._plan() == plan and path.read_bytes() == raw and
                    json.loads(admitted.read_bytes()) == identity, 'PUBLICATION_ADMISSION_CHANGED')
        def admit_first_write():
            fence()
            lock_bytes = lock.read_bytes()
            require(json.loads(lock_bytes) == {'plan_sha256':self.grant.plan_sha256,'status':'admitted'}
                    and json.loads(receipt.read_bytes()) == {'plan_sha256':self.grant.plan_sha256,
                    'phase':'admitted','remote_writes':[]}, 'GATE_FIRST_WRITE_FRONTIER_INVALID')
            gate._write_new(self._effect_path(request), self._effect_identity(request, lock_bytes))
        api = _PublicationApi(self.api, plan, fence, admit_first_write)
        # Legacy string is an internal gate adapter, NOT a new human approval.
        gate.publish(state_dir=self.directory, plan_sha256=self.grant.plan_sha256,
                     api=api, authorization='PUBLISH ' + self.grant.plan_sha256[:12])
        require(api.index == len(api.writes), 'PUBLICATION_WRITE_SEQUENCE_INCOMPLETE')
        outcome = self._readback(request, plan)
        gate._write_new(result_path, {'identity':identity, 'outcome':outcome.to_dict()})
        return outcome

    def recover(self, request):
        canonical = self._request(request, pending=False)
        admitted, result_path = self._paths(request)
        identity = self._identity(request)
        require(json.loads(admitted.read_bytes()) == identity, 'PUBLICATION_ADMISSION_CHANGED')
        self._require_effect(request)
        if result_path.exists():
            saved = json.loads(result_path.read_bytes())
            require(saved.get('identity') == identity, 'PUBLICATION_OUTCOME_IDENTITY_CHANGED')
            outcome = CapabilityOutcome.from_dict(saved['outcome'])
        else:
            require(canonical.outcome is None, 'PUBLICATION_RECEIPT_MISSING')
            self._request(request, pending=True)
            outcome = self._readback(request, self._plan())
            gate._write_new(result_path, {'identity':identity, 'outcome':outcome.to_dict()})
        require(outcome.attempt_id == 'github-draft-publication:' + request.handoff.handoff_id
                and outcome.attempt_digest == gate._sha256(gate._json(identity))
                and outcome.need_digest == request.need.need.need_digest
                and outcome.observation.get('kind') == 'draft-publication'
                and dict(outcome.observation.get('scope', {})) == self.grant.parameters
                and outcome.observation.get('ci_verified') is False
                and outcome.observation.get('completion_authorized') is False, 'PUBLICATION_OUTCOME_BINDING_CHANGED')
        if canonical.outcome is not None:
            require(canonical.outcome == outcome, 'PUBLICATION_CANONICAL_OUTCOME_CONFLICT')
            return canonical
        self._request(request, pending=True)
        return CapabilityHostBridge(self.store).record_outcome(outcome, host_id=self.host_id)

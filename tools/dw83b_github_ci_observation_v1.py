"""DW8.3B.1: read-only exact-head CI observation via existing GitHub gate.

Trusted host supplies exact Need scope and local gate directory. A successful
observation is not authorization, a required-check verdict, or WorkCompletion.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from codexia_manual_agent.capability_core import (
    CapabilityBinding, CapabilityHostBridge, CapabilityHostRequest,
    CapabilityNeedState, CapabilityOutcome, project_capability_handoff,
    project_capability_need,
)
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from tools import dw6_github_pr_gate_v1 as gate

HOST_ID = "standalone.github-ci-observation-v1"
OPERATION = "observe-ci"
BINDING = CapabilityBinding.create(
    capability_id="github-ci-observation", version="1.0.0",
    contract_digest=gate._sha256("DW83B1: exact gate plan, draft PR, head; GET only; observed CI snapshot, not required checks"),
)


def require(ok, reason):
    if not ok:
        raise gate.GateStop(reason)


@dataclass(frozen=True)
class ObservationScope:
    work_id: str
    need_digest: str
    repository: str
    plan_sha256: str
    pr_number: int
    head_sha: str

    def __post_init__(self):
        gate._valid(self.work_id, gate.UUID_RE, "work_id")
        gate._valid(self.need_digest, gate.SHA256_RE, "need_digest")
        gate._endpoint(self.repository, "pulls")
        gate._valid(self.plan_sha256, gate.SHA256_RE, "plan_sha256")
        gate._valid(self.head_sha, gate.SHA_RE, "head_sha")
        require(type(self.pr_number) is int and self.pr_number > 0, "INVALID_PR_NUMBER")

    @property
    def parameters(self):
        return {k: v for k, v in asdict(self).items() if k not in {"work_id", "need_digest"}}


class _ReadOnlyApi:
    """Narrow gate.check adapter. No model-controlled method, suffix or body."""
    def __init__(self, api, scope, plan, check_frontier):
        self.api, self.scope, self.plan = api, scope, plan
        self.check_frontier = check_frontier
        self.pr_endpoint = gate._endpoint(scope.repository, f"pulls/{scope.pr_number}")
        self.runs_endpoint = gate._endpoint(scope.repository, f"actions/runs?head_sha={scope.head_sha}&per_page=100")
        self.failed_runs = set()
        self.calls = 0

    def call(self, method, endpoint, body=None, *, not_found=False):
        s = self.scope
        job_endpoints = {gate._endpoint(s.repository, f"actions/runs/{i}/jobs?per_page=100") for i in self.failed_runs}
        require(method == "GET" and body is None and not not_found and
                endpoint in {self.pr_endpoint, self.runs_endpoint} | job_endpoints,
                "CI_OBSERVATION_ENDPOINT_DENIED")
        self.check_frontier()
        self.calls += 1
        value = self.api.call("GET", endpoint)
        require(type(value) is dict, "CI_RESPONSE_NOT_OBJECT")
        if endpoint == self.pr_endpoint:
            require(value.get("number") == s.pr_number and value.get("state") == "open"
                    and value.get("draft") is True and value.get("merged_at") is None
                    and value.get("head", {}).get("sha") == s.head_sha
                    and value.get("head", {}).get("ref") == self.plan["branch"]
                    and value.get("base", {}).get("ref") == self.plan["base_branch"]
                    and value.get("base", {}).get("repo", {}).get("full_name", "").casefold() == s.repository.casefold()
                    and value.get("head", {}).get("repo", {}).get("full_name", "").casefold() == s.repository.casefold(),
                    "CI_PR_IDENTITY_CHANGED")
        elif endpoint == self.runs_endpoint:
            runs = value.get("workflow_runs")
            require(type(runs) is list and type(value.get("total_count")) is int
                    and value["total_count"] == len(runs) <= 100, "CI_RUN_LIST_INCOMPLETE")
            seen = set()
            for run in runs:
                require(type(run) is dict and type(run.get("id")) is int and run["id"] > 0
                        and run["id"] not in seen, "CI_RUN_IDENTITY_INVALID")
                seen.add(run["id"])
                if run.get("event") == "pull_request" and run.get("head_sha") == s.head_sha:
                    links = run.get("pull_requests")
                    require(type(links) is list and any(type(p) is dict and p.get("number") == s.pr_number for p in links),
                            "CI_RUN_PR_ASSOCIATION_UNVERIFIED")
                    require(type(run.get("status")) is str and (run.get("conclusion") is None or type(run["conclusion"]) is str),
                            "CI_RUN_STATUS_INVALID")
                    if run.get("conclusion") == "failure":
                        self.failed_runs.add(run["id"])
        else:
            jobs = value.get("jobs")
            require(type(jobs) is list and type(value.get("total_count")) is int
                    and value["total_count"] == len(jobs) <= 100, "CI_JOB_LIST_INCOMPLETE")
        return value


class GitHubCIObservationPort:
    """One host-authorized read observation; durable receipt, no remote writes.

    Missing/partial receipt blocks recovery; a new observation needs a new Need.
    The sidecar is bound to the canonical SQLite path. One Work progression
    owner is assumed, as in DW8.3A. Scope is supplied by trusted host code.
    """
    host_id = HOST_ID

    def __init__(self, *, store: SqliteWorkStore, scope: ObservationScope, gate_directory: Path, api):
        require(isinstance(store, SqliteWorkStore) and isinstance(scope, ObservationScope), "INVALID_HOST_CONFIGURATION")
        self.store, self.scope, self.api = store, scope, api
        self.directory = Path(gate_directory).resolve(strict=True)
        self.store_path = str(store.path.resolve(strict=True))
        self.journal = Path(self.store_path + ".github-ci-observation-v1")

    def _request(self, request, *, pending):
        require(isinstance(request, CapabilityHostRequest), "INVALID_HOST_REQUEST")
        n, h = request.need.need, request.handoff
        s = self.scope
        require(n.work_id == s.work_id and n.need_digest == s.need_digest
                and n.binding == BINDING and n.operation == OPERATION
                and dict(n.parameters) == s.parameters and h.host_id == self.host_id,
                "CI_SCOPE_MISMATCH")
        events = self.store.events(n.work_id)
        canonical = project_capability_need(events, n.need_id)
        require(canonical.need == n and project_capability_handoff(events, n.need_id) == h,
                "CI_CANONICAL_BINDING_CHANGED")
        if pending:
            snap = self.store.snapshot(n.work_id)
            require(canonical.state is CapabilityNeedState.PENDING and snap.state is WorkState.ACTIVE
                    and snap.revision == h.start_revision + 1 and snap.last_event_digest == h.to_event().event_digest,
                    "CI_FRONTIER_CHANGED")
        return canonical

    def _paths(self, request):
        stem = self.journal / request.handoff.handoff_id
        return stem.with_suffix(".admitted.json"), stem.with_suffix(".outcome.json")

    def _identity(self, request):
        return {"schema":"codexia.dw83b1.ci-observation.v1", "store_path":self.store_path,
                "scope":asdict(self.scope), "handoff_digest":request.handoff.handoff_digest,
                "gate_directory":str(self.directory)}

    def submit(self, request):
        self._request(request, pending=True)
        s = self.scope
        plan = gate._read_plan(self.directory, s.plan_sha256)
        require(plan["repo"] == s.repository, "CI_PLAN_REPOSITORY_MISMATCH")
        plan_path, receipt_path, _ = gate._state_paths(self.directory, s.plan_sha256)
        source_bytes = (plan_path.read_bytes(), receipt_path.read_bytes())
        receipt = json.loads(source_bytes[1])
        require(receipt.get("plan_sha256") == s.plan_sha256 and receipt.get("phase") == "draft_pr_created"
                and type(receipt.get("pr_number")) is int and receipt["pr_number"] == s.pr_number
                and receipt.get("url") == f"https://github.com/{s.repository}/pull/{s.pr_number}",
                "CI_PUBLICATION_RECEIPT_MISMATCH")
        require(gate._read_plan(self.directory, s.plan_sha256) == plan and plan_path.read_bytes() == source_bytes[0],
                "CI_PLAN_CHANGED")
        admitted, result_path = self._paths(request)
        require(not result_path.exists(), "CI_OBSERVATION_ALREADY_RECORDED")
        identity = self._identity(request)
        gate._write_new(admitted, identity)

        def frontier():
            self._request(request, pending=True)
            require((plan_path.read_bytes(), receipt_path.read_bytes()) == source_bytes,
                    "CI_GATE_SOURCE_CHANGED")

        api = _ReadOnlyApi(self.api, s, plan, frontier)
        result = gate.check(state_dir=self.directory, plan_sha256=s.plan_sha256, api=api)
        require(result.get("pr_number") == s.pr_number and result.get("head_sha") == s.head_sha
                and result.get("url") == receipt["url"] and result.get("status") in
                {"CI_PASSED", "CI_FAILED", "CI_PENDING", "CI_NOT_OBSERVED", "CI_UNKNOWN"}, "CI_RESULT_BINDING_CHANGED")
        api.call("GET", api.pr_endpoint)  # catch a moving PR head before admission
        frontier()
        outcome = CapabilityOutcome.succeeded(request.need,
            attempt_id="github-ci-observation:" + request.handoff.handoff_id,
            attempt_digest=gate._sha256(gate._json(identity)),
            observation={"kind":"ci-observation", "scope":s.parameters, "ci":result,
                         "gate_plan_file_sha256":hashlib.sha256(source_bytes[0]).hexdigest(),
                         "gate_publication_receipt_sha256":hashlib.sha256(source_bytes[1]).hexdigest(),
                         "remote_get_calls":api.calls, "required_checks_verified":False,
                         "completion_authorized":False})
        gate._write_new(result_path, {"identity":identity, "outcome":outcome.to_dict()})
        return outcome

    def recover(self, request):
        """Read a saved receipt and admit exact outcome; never call GitHub."""
        canonical = self._request(request, pending=False)
        admitted, result_path = self._paths(request)
        identity = self._identity(request)
        require(json.loads(admitted.read_bytes()) == identity, "CI_ADMISSION_IDENTITY_CHANGED")
        saved = json.loads(result_path.read_bytes())
        require(saved.get("identity") == identity, "CI_RECEIPT_IDENTITY_CHANGED")
        outcome = CapabilityOutcome.from_dict(saved["outcome"])
        require(outcome.attempt_id == "github-ci-observation:" + request.handoff.handoff_id
                and outcome.attempt_digest == gate._sha256(gate._json(identity))
                and outcome.need_digest == request.need.need.need_digest
                and outcome.observation.get("kind") == "ci-observation"
                and dict(outcome.observation.get("scope", {})) == self.scope.parameters
                and outcome.observation.get("required_checks_verified") is False
                and outcome.observation.get("completion_authorized") is False,
                "CI_OUTCOME_BINDING_CHANGED")
        if canonical.outcome is not None:
            require(canonical.outcome == outcome, "CI_CANONICAL_OUTCOME_CONFLICT")
            return canonical
        self._request(request, pending=True)
        return CapabilityHostBridge(self.store).record_outcome(outcome, host_id=self.host_id)

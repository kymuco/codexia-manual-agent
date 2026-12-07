"""No network, shell, tokens, or real GitHub writes in this test suite."""
from __future__ import annotations

import json
import hashlib
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools.dw6_github_pr_gate_v1 import (
    GateStop, GhApi, _bounded_files, _make_plan, _message_json,
    _read_plan, _read_verified_worker, _safe_path, _sha256,
    _require_codexia_frontier, _state_paths, check, prepare, publish,
)

REPO = "kymuco/adaptive-reservoir"
BASE = "7c521708094f73773d2516465792b0f8eab0d028"
PROPOSAL_ID = "4a2b70d3-c6e1-4dd2-9bd8-ff22ebb478aa"
CORRECTION_ID = "ffa3457a-c49e-454c-b4d4-2b7bdfc116c3"
CHAT = "6b0011be-d220-83ed-8394-e802d22cc395"
SRC_PATH = "src/adaptive_reservoir/benchmarks/temporal_drift_noise.py"
TEST_PATH = "tests/benchmarks/test_temporal_drift_noise.py"


def fixture_texts():
    proposal = {"base_sha": BASE, "files": [
        {"path": SRC_PATH, "content": "rng=_ make_rng(seed)\n"},
        {"path": TEST_PATH, "content": "zip(rows, targets)\n"},
    ], "summary": "Synthetic observed proposal"}
    correction = {"edits": [
        {"path": SRC_PATH, "old": "rng=_ make_rng(seed)", "new": "rng=_make_rng(seed)"},
        {"path": TEST_PATH, "old": "zip(rows, targets)", "new": "zip(rows, targets, strict=True)"},
    ], "summary": "Synthetic correction"}
    return json.dumps(proposal), json.dumps(correction)


def fixture_plan():
    p, c = fixture_texts()
    return _make_plan(
        proposal_text=p, proposal_id=PROPOSAL_ID,
        proposal_sha256=_sha256(p), correction_text=c,
        correction_id=CORRECTION_ID, correction_sha256=_sha256(c),
        worker_conversation=CHAT, project="adaptive-reservoir", repo=REPO,
        base_branch="main", title="Test TDNR-01 PR",
        allowed_prefixes=("src/adaptive_reservoir/benchmarks/", "tests/benchmarks/"),
    )


class FakeApi:
    def __init__(self, *, fail_on: int | None = None):
        self.calls = []
        self.fail_on = fail_on
        self.base_sha = BASE
        self.branch_exists = False
        self.files = set()
        self.pr_created = False
        self.run_status = "success"
        self.bad_blob = False

    def call(self, method, endpoint, body=None, *, not_found=False):
        self.calls.append((method, endpoint, body, not_found))
        if self.fail_on == len(self.calls):
            raise GateStop("SIMULATED_AMBIGUOUS_NETWORK_FAILURE")
        if method == "GET":
            if endpoint.endswith("git/ref/heads/main"):
                return {"object": {"sha": self.base_sha}}
            if "git/ref/heads/codexia/" in endpoint:
                return {"object": {"sha": BASE}} if self.branch_exists else None
            if "contents/" in endpoint:
                return {} if endpoint.split("contents/", 1)[1].split("?", 1)[0] in self.files else None
            if "/pulls/" in endpoint:
                return {"head": {"ref": self.published_branch, "sha": "a"*40},
                        "base": {"ref": "main"}, "draft": True}
            if "actions/runs/123/jobs?" in endpoint:
                return {"jobs": [{"name": "Python 3.12", "steps": [
                    {"name": "Ruff", "conclusion": "failure"}]}]}
            if "actions/runs?" in endpoint:
                return {"workflow_runs": [{"head_sha": "a"*40,
                         "event": "pull_request", "status": "completed",
                         "conclusion": self.run_status, "id": 123}]}
        if method == "POST" and endpoint.endswith("git/refs"):
            assert not self.branch_exists
            self.branch_exists = True
            self.published_branch = body["ref"].removeprefix("refs/heads/")
            return {"ref": body["ref"]}
        if method == "PUT" and "contents/" in endpoint:
            import base64
            payload = base64.b64decode(body["content"])
            blob = hashlib.sha1(f"blob {len(payload)}\0".encode() + payload).hexdigest()
            return {"commit": {"sha": "f" * 40},
                    "content": {"sha": "0" * 40 if self.bad_blob else blob}}
        if method == "POST" and endpoint.endswith("pulls"):
            assert body["draft"] is True and body["base"] == "main"
            self.pr_created = True
            return {"number": 58, "draft": True, "head": {"ref": self.published_branch}}
        raise AssertionError(f"Unexpected FakeApi request: {(method, endpoint)}")


def reader_factory(proposal, correction):
    return lambda **_: {PROPOSAL_ID: proposal, CORRECTION_ID: correction}


def _registry(tmp_path: Path, *, latest_id: str = CORRECTION_ID) -> Path:
    path = tmp_path / "registry.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS dw5_project_binding_v1 (project TEXT, repo TEXT, "
                   "worker_conversation TEXT, phase TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS dw5_controller_turn_v1 (project TEXT, worker_message_id TEXT, "
                   "phase TEXT)")
        db.execute("DELETE FROM dw5_project_binding_v1")
        db.execute("DELETE FROM dw5_controller_turn_v1")
        db.execute("INSERT INTO dw5_project_binding_v1 VALUES (?,?,?,?)",
                   ("adaptive-reservoir", REPO, CHAT, "ready"))
        db.execute("INSERT INTO dw5_controller_turn_v1 VALUES (?,?,?)",
                   ("adaptive-reservoir", latest_id, "ready"))
    return path


def _prepare(state_dir: Path, api: FakeApi):
    proposal, correction = fixture_texts()
    return prepare(
        state_dir=state_dir, registry=_registry(state_dir), api=api,
        reader=reader_factory(proposal, correction), auth_file="unused",
        worker_conversation=CHAT, proposal_id=PROPOSAL_ID,
        proposal_sha256=_sha256(proposal), correction_id=CORRECTION_ID,
        correction_sha256=_sha256(correction), project="adaptive-reservoir",
        repo=REPO, base_branch="main", title="Test TDNR-01 PR",
        allowed_prefixes=("src/adaptive_reservoir/benchmarks/", "tests/benchmarks/"),
    )


def test_plan_binds_exact_messages_base_content_and_allowlist():
    plan = fixture_plan()
    assert plan["base_sha"] == BASE
    assert plan["branch"].startswith("codexia/adaptive-reservoir-")
    assert len(plan["files"]) == 2
    assert plan["files"][0]["path"] == SRC_PATH
    assert plan["files"][0]["content"] == "rng=_make_rng(seed)\n"
    assert plan["files"][1]["content"] == "zip(rows, targets, strict=True)\n"
    assert all(f["sha256"] == _sha256(f["content"]) for f in plan["files"])


@pytest.mark.parametrize("bad", [
    "../x.py", "./x.py", "src//x.py", "src/../x.py", ".github/workflows/ci.yml",
    "src/.hidden.py", "/absolute.py", "C:/x.py", "src\\x.py", "src/a\nx.py",
    "src/x.py/", "", "src/./x.py", "src/x.py\x00"
])
def test_rejects_unsafe_paths(bad):
    with pytest.raises(GateStop):
        _safe_path(bad)


def test_out_of_allowlist_and_duplicate_files_rejected():
    p = {"files": [{"path": "pyproject.toml", "content": "hi"}]}
    with pytest.raises(GateStop, match="PATH_OUTSIDE_ALLOWLIST"):
        _bounded_files(p, None, ("src/adaptive_reservoir/",))
    p = {"files": [{"path": SRC_PATH, "content": "hi"},
                    {"path": SRC_PATH, "content": "hi"}]}
    with pytest.raises(GateStop, match="DUPLICATE_FILE"):
        _bounded_files(p, None, ("src/adaptive_reservoir/",))


@pytest.mark.parametrize("edits", [
    [{"path": SRC_PATH, "old": "not present", "new": "hi"}],
    [{"path": "pyproject.toml", "old": "foo", "new": "bar"}],
    [{"path": SRC_PATH, "old": "hi", "new": "good"},
     {"path": SRC_PATH, "old": "hi", "new": "bad"}],
])
def test_unverified_correction_rejected(edits):
    proposal = {"files": [{"path": SRC_PATH, "content": "hi"}]}
    with pytest.raises(GateStop):
        _bounded_files(proposal, {"edits": edits}, ("src/adaptive_reservoir/",))


def test_source_integrity_and_canonical_message_ids():
    proposal, correction = fixture_texts()
    with pytest.raises(GateStop, match="PROPOSAL_DIGEST_MISMATCH"):
        _make_plan(proposal_text=proposal, proposal_id=PROPOSAL_ID,
                   proposal_sha256="0"*64, correction_text=correction,
                   correction_id=CORRECTION_ID, correction_sha256=_sha256(correction),
                   worker_conversation=CHAT, project="adaptive-reservoir", repo=REPO,
                   base_branch="main", title="Test", allowed_prefixes=("tests/benchmarks/",))


def test_read_verified_worker_exact_hash_role():
    proposal, correction = fixture_texts()
    ids = {PROPOSAL_ID: _sha256(proposal), CORRECTION_ID: _sha256(correction)}
    messages = [SimpleNamespace(message_id=PROPOSAL_ID, role="assistant", text=proposal),
                SimpleNamespace(message_id=CORRECTION_ID, role="assistant", text=correction)]
    creator = lambda **_: SimpleNamespace(get_messages=lambda *a, **k: messages)
    assert _read_verified_worker(auth_file="X", conversation=CHAT, identities=ids,
                                 client_factory=creator) == {PROPOSAL_ID: proposal,
                                                             CORRECTION_ID: correction}
    messages[0].text += "tamper"
    with pytest.raises(GateStop, match="CANONICAL_SHA_MISMATCH"):
        _read_verified_worker(auth_file="X", conversation=CHAT, identities=ids,
                              client_factory=creator)


def test_prepare_is_read_only_and_persists_reviewed_content(tmp_path):
    api = FakeApi()
    result = _prepare(tmp_path, api)
    assert result["status"] == "REVIEW_REQUIRED_NO_GITHUB_WRITES"
    assert all(m == "GET" for m, _, _, _ in api.calls)
    digest = result["plan_sha256"]
    assert _read_plan(tmp_path, digest)["plan_sha256"] == digest
    path, receipt, lock = _state_paths(tmp_path, digest)
    assert path.exists() and not receipt.exists() and not lock.exists()
    with pytest.raises(GateStop, match="STATE_ALREADY_EXISTS"):
        _prepare(tmp_path, FakeApi())


def test_prepare_denies_changed_base_and_existing_path(tmp_path):
    api = FakeApi()
    api.base_sha = "b" * 40
    with pytest.raises(GateStop, match="BASE_HEAD_MOVED"):
        _prepare(tmp_path, api)
    assert not list(tmp_path.rglob("*.json"))
    api = FakeApi()
    api.files.add(SRC_PATH)
    with pytest.raises(GateStop, match="TARGET_FILE_EXISTS"):
        _prepare(tmp_path, api)


def test_publisher_creates_only_new_branch_new_files_draft_pr_and_never_main(tmp_path):
    api = FakeApi()
    result = _prepare(tmp_path, api)
    digest = result["plan_sha256"]
    with pytest.raises(GateStop, match="HUMAN_CONFIRMATION_MISMATCH"):
        publish(state_dir=tmp_path, plan_sha256=digest, api=api, authorization="PUBLISH WRONG")
    assert all(method == "GET" for method, _, _, _ in api.calls)
    outcome = publish(state_dir=tmp_path, plan_sha256=digest, api=api,
                      authorization=f"PUBLISH {digest[:12]}")
    assert outcome["status"] == "DRAFT_PR_CREATED"
    remote_mutations = [(m, e, body) for m, e, body, _ in api.calls if m != "GET"]
    assert [m for m, _, _ in remote_mutations] == ["POST", "PUT", "PUT", "POST"]
    assert remote_mutations[0][2]["ref"] == "refs/heads/" + result["branch"]
    assert all(body["branch"] == result["branch"] for _, _, body in remote_mutations[1:3])
    assert remote_mutations[-1][2]["draft"] is True
    receipt = _state_paths(tmp_path, digest)[1]
    assert json.loads(receipt.read_text())["phase"] == "draft_pr_created"
    with pytest.raises(GateStop, match="PUBLISH_ALREADY_ADMITTED_DO_NOT_RETRY"):
        publish(state_dir=tmp_path, plan_sha256=digest, api=api,
                authorization=f"PUBLISH {digest[:12]}")


def test_ambiguous_branch_send_blocks_duplicate_write(tmp_path):
    api = FakeApi()
    result = _prepare(tmp_path, api)
    digest = result["plan_sha256"]
    # Five read-only preflight calls: branch SHA, branch lookup, two path lookups.
    api.fail_on = len(api.calls) + 5
    with pytest.raises(GateStop, match="REMOTE_WRITE_AMBIGUOUS"):
        publish(state_dir=tmp_path, plan_sha256=digest, api=api,
                authorization=f"PUBLISH {digest[:12]}")
    assert json.loads(_state_paths(tmp_path, digest)[1].read_text())["phase"] == "blocked_ambiguous"
    with pytest.raises(GateStop, match="PUBLISH_ALREADY_ADMITTED"):
        publish(state_dir=tmp_path, plan_sha256=digest, api=FakeApi(),
                authorization=f"PUBLISH {digest[:12]}")


def test_ci_check_is_read_only_and_identifies_success_failure(tmp_path):
    api = FakeApi()
    result = _prepare(tmp_path, api)
    digest = result["plan_sha256"]
    publish(state_dir=tmp_path, plan_sha256=digest, api=api,
            authorization=f"PUBLISH {digest[:12]}")
    before = len(api.calls)
    status = check(state_dir=tmp_path, plan_sha256=digest, api=api)
    assert status["status"] == "CI_PASSED"
    assert all(m == "GET" for m, _, _, _ in api.calls[before:])
    api.run_status = "failure"
    failure = check(state_dir=tmp_path, plan_sha256=digest, api=api)
    assert failure["status"] == "CI_FAILED"
    assert failure["failed_steps"] == [
        {"run_id": 123, "job": "Python 3.12", "step": "Ruff"}
    ]


def test_plan_tampering_blocked_before_publish(tmp_path):
    result = _prepare(tmp_path, FakeApi())
    digest = result["plan_sha256"]
    p = _state_paths(tmp_path, digest)[0]
    raw = json.loads(p.read_text())
    raw["files"][0]["content"] += "danger"
    p.write_text(json.dumps(raw))
    with pytest.raises(GateStop, match="PLAN_CONTENT_TAMPERED"):
        publish(state_dir=tmp_path, plan_sha256=digest, api=FakeApi(),
                authorization=f"PUBLISH {digest[:12]}")


def test_message_json_wrapper_support():
    assert _message_json('<escape>{"base_sha":"x"}</escape>')["base_sha"] == "x"
    assert _message_json('```json\n{"base_sha":"x"}\n```')["base_sha"] == "x"


def test_frontier_requires_latest_interpreted_worker_and_matching_project(tmp_path):
    path = _registry(tmp_path, latest_id=PROPOSAL_ID)
    with pytest.raises(GateStop, match="HAS_NOT_INTERPRETED"):
        _require_codexia_frontier(registry=path, project="adaptive-reservoir",
                                   repo=REPO, worker_conversation=CHAT,
                                   latest_worker_id=CORRECTION_ID)
    _registry(tmp_path, latest_id=CORRECTION_ID)
    _require_codexia_frontier(registry=path, project="adaptive-reservoir",
                              repo=REPO, worker_conversation=CHAT,
                              latest_worker_id=CORRECTION_ID)
    with pytest.raises(GateStop, match="PROJECT_BINDING_MISMATCH"):
        _require_codexia_frontier(registry=path, project="adaptive-reservoir",
                                   repo="bad/different", worker_conversation=CHAT,
                                   latest_worker_id=CORRECTION_ID)
    with pytest.raises(GateStop, match="REGISTRY_MISSING"):
        _require_codexia_frontier(registry=tmp_path / "absent.sqlite3",
                                   project="adaptive-reservoir", repo=REPO,
                                   worker_conversation=CHAT,
                                   latest_worker_id=CORRECTION_ID)


def test_wrong_remote_blob_hash_is_ambiguous_not_silently_accepted(tmp_path):
    api = FakeApi()
    result = _prepare(tmp_path, api)
    digest = result["plan_sha256"]
    api.bad_blob = True
    with pytest.raises(GateStop, match="REMOTE_WRITE_AMBIGUOUS"):
        publish(state_dir=tmp_path, plan_sha256=digest, api=api,
                authorization=f"PUBLISH {digest[:12]}")
    receipt = json.loads(_state_paths(tmp_path, digest)[1].read_text())
    assert receipt["phase"] == "blocked_ambiguous"
    assert len(receipt["remote_writes"]) == 1  # Branch, but no file verified.


def test_ambiguous_second_file_send_never_replayed(tmp_path):
    api = FakeApi()
    result = _prepare(tmp_path, api)
    digest = result["plan_sha256"]
    # Before mutation: four GETs, then branch, first file, then second file.
    api.fail_on = len(api.calls) + 7
    with pytest.raises(GateStop, match="REMOTE_WRITE_AMBIGUOUS"):
        publish(state_dir=tmp_path, plan_sha256=digest, api=api,
                authorization=f"PUBLISH {digest[:12]}")
    receipt = json.loads(_state_paths(tmp_path, digest)[1].read_text())
    assert receipt["phase"] == "blocked_ambiguous"
    assert [w["kind"] for w in receipt["remote_writes"]] == ["branch", "file"]
    with pytest.raises(GateStop, match="PUBLISH_ALREADY_ADMITTED"):
        publish(state_dir=tmp_path, plan_sha256=digest, api=FakeApi(),
                authorization=f"PUBLISH {digest[:12]}")


def test_gh_api_uses_argument_vector_without_shell(monkeypatch):
    from tools.dw6_github_pr_gate_v1 import subprocess as process
    seen = []

    def fake_run(argv, **kwargs):
        seen.append((argv, kwargs))
        return SimpleNamespace(returncode=0, stdout='{"ok":true}', stderr="")

    monkeypatch.setattr(process, "run", fake_run)
    assert GhApi().call("POST", "repos/kymuco/adaptive-reservoir/git/refs",
                        {"ref": "refs/heads/codexia/example", "sha": BASE}) == {"ok": True}
    argv, kwargs = seen[0]
    assert argv[:2] == ["gh", "api"]
    assert argv[-4:] == ["--method", "POST", "--input", "-"]
    assert "shell" not in kwargs
    assert kwargs["timeout"] == 45
    assert json.loads(kwargs["input"])["sha"] == BASE


def test_gh_api_only_treats_explicit_http404_as_absent(monkeypatch):
    from tools.dw6_github_pr_gate_v1 import subprocess as process
    monkeypatch.setattr(process, "run", lambda *a, **k:
                        SimpleNamespace(returncode=1, stdout="", stderr="gh: Not Found (HTTP 404)"))
    assert GhApi().call("GET", "repos/kymuco/adaptive-reservoir/contents/x.py",
                        not_found=True) is None
    with pytest.raises(GateStop, match="GITHUB_API_FAILED"):
        GhApi().call("GET", "repos/kymuco/adaptive-reservoir/git/ref/heads/main")


def test_gh_api_refuses_arbitrary_method_and_endpoints(monkeypatch):
    with pytest.raises(GateStop, match="ENDPOINT_NOT_ALLOWED"):
        GhApi().call("DELETE", "repos/kymuco/adaptive-reservoir/git/refs")
    with pytest.raises(GateStop, match="ENDPOINT_NOT_ALLOWED"):
        GhApi().call("POST", "user/emails", {"bad": True})


def test_message_json_codeblock_exact_wrapper():
    proposal, correction = fixture_texts()
    wrapped = f'<CodeBlock language="json" editable={{false}}>\n{proposal}\n</CodeBlock>'
    assert _message_json(wrapped) == json.loads(proposal)
    assert _sha256(wrapped) != _sha256(proposal)
    plan = _make_plan(
        proposal_text=wrapped, proposal_id=PROPOSAL_ID,
        proposal_sha256=_sha256(wrapped), correction_text=correction,
        correction_id=CORRECTION_ID, correction_sha256=_sha256(correction),
        worker_conversation=CHAT, project="adaptive-reservoir", repo=REPO,
        base_branch="main", title="Test CodeBlock JSON wrapper",
        allowed_prefixes=("src/adaptive_reservoir/benchmarks/", "tests/benchmarks/"),
    )
    assert plan["files"][0]["content"] == "rng=_make_rng(seed)\n"


@pytest.mark.parametrize("bad", [
    '<CodeBlock language="python" editable={false}>\n{"base_sha":"x"}\n</CodeBlock>',
    '<CodeBlock language="json" editable={true}>\n{"base_sha":"x"}\n</CodeBlock>',
    '<CodeBlock language="json" editable={false}>\n{"base_sha":"x"}',
    '<CodeBlock language="json" editable={false}>\n{"base_sha":"x"}\n</CodeBlock>suffix',
    'prefix<CodeBlock language="json" editable={false}>\n{"base_sha":"x"}\n</CodeBlock>',
])
def test_message_json_rejects_unexpected_codeblock_markup(bad):
    with pytest.raises(GateStop, match="SOURCE_NOT_JSON"):
        _message_json(bad)

"""DW6.3.1 offline safety tests. No actual CWA, gh or GitHub mutations."""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

from tools import dw6_ci_repair_v1 as r
from tools import dw6_autochat_v1 as a

HEAD = "524a9daf89cec76d9ef8b3161d1146a0ee7253ba"
NEW_HEAD = "b" * 40
REPO = "kymuco/adaptive-reservoir"
BRANCH = "codexia/adaptive-reservoir-de6ee4abdcc1"
BASE = "codexia/adaptive-reservoir-a8807d84a183"
DIGEST = "d" * 64
WORKER = "e9b5d97f-ad3d-4877-90b2-7acc85db46eb"
CONTROLLER = "dfb97ebc-b3bf-48ad-bf80-843a0322acee"
PROPOSAL_WORKER = "abcabcab-1234-4234-8234-abcdefabcdef"
PROJECT = "adaptive-reservoir"
SRC = "src/adaptive_reservoir/benchmarks/tdnr_statistics.py"
TEST = "tests/benchmarks/test_tdnr_statistics.py"
FILES = {SRC: "a = 1\nb = 2\n", TEST: "assert A == range(1)\n"}


def prior_state():
    grant = {"project": PROJECT, "repo": REPO,
             "worker_conversation": "6b0011be-d220-83ed-8394-e802d22cc395",
             "initial_plan_sha256": "c" * 64, "max_drafts": 2,
             "max_worker_turns": 3}
    return {"phase": "blocked", "reason": "DRAFT_PR_BUDGET_EXHAUSTED",
            "grant": grant, "grant_sha256": "e" * 64,
            "active_plan_sha256": DIGEST, "active_pr_number": 62,
            "active_head_sha": HEAD, "last_worker_id": WORKER,
            "expected_controller_message_id": CONTROLLER,
            "worker_turns": 3, "drafts_created": 2}


def plan():
    return {"project": PROJECT, "repo": REPO, "branch": BRANCH,
            "base_branch": BASE,
            "worker_conversation": prior_state()["grant"]["worker_conversation"],
            "files": [{"path": p, "content": content, "sha256": a._sha(content)}
                      for p, content in FILES.items()]}


def observation(status="CI_FAILED", head=HEAD):
    return {"status": status, "pr_number": 62,
            "url": f"https://github.com/{REPO}/pull/62", "head_sha": head,
            "workflow_runs": [{"id": 44904990640, "status": "completed",
                                "conclusion": "failure" if status == "CI_FAILED" else "success"}]
            if status in a.TERMINAL_CI else [],
            "failed_steps": [{"run_id": 44904990640, "job": "Python 3.11",
                              "step": "Run Ruff"}]
            if status == "CI_FAILED" else []}


class FakeApi:
    def __init__(self):
        self.head = HEAD
        self.files = FILES.copy()
        self.pr_changed_files = 2
        self.writes = []
        self.fail_after_first_write = False
        self.parents = {}

    def call(self, method, endpoint, body=None, *, not_found=False):
        assert endpoint.startswith("repos/" + REPO + "/")
        name = endpoint[len("repos/" + REPO + "/"):]
        if method == "GET" and name == "pulls/62":
            return {"number": 62, "draft": True, "state": "open",
                    "merged_at": None, "changed_files": self.pr_changed_files,
                    "head": {"ref": BRANCH, "sha": self.head},
                    "base": {"ref": BASE}}
        if method == "GET" and name == "git/ref/heads/" + BRANCH:
            return {"object": {"sha": self.head}}
        if method == "GET" and name.startswith("git/commits/"):
            commit = name[len("git/commits/"):]
            return {"parents": [{"sha": self.parents[commit]}]}
        if method == "GET" and name.startswith("contents/"):
            location = name.removeprefix("contents/")
            path, _, ref = location.partition("?ref=")
            path = unquote(path)
            if unquote(ref) == BASE:
                assert not_found
                return None
            if unquote(ref) != BRANCH:
                raise AssertionError((path, ref))
            if path not in self.files:
                return None
            raw = self.files[path].encode()
            return {"encoding": "base64", "content": base64.b64encode(raw).decode(),
                    "sha": r._sha_blob(raw)}
        if method == "PUT" and name.startswith("contents/"):
            path = unquote(name[len("contents/"):])
            assert body["branch"] == BRANCH
            assert body["sha"] == r._sha_blob(self.files[path].encode())
            self.files[path] = base64.b64decode(body["content"]).decode()
            self.parents[NEW_HEAD] = self.head
            self.head = NEW_HEAD
            self.writes.append(path)
            if self.fail_after_first_write:
                raise OSError("lost acknowledgement after GitHub write")
            return {"commit": {"sha": NEW_HEAD},
                    "content": {"sha": r._sha_blob(self.files[path].encode())}}
        raise AssertionError((method, name))


def patch_external(monkeypatch, api):
    monkeypatch.setattr(a, "_read_state", lambda directory: prior_state())
    monkeypatch.setattr(r.gate, "_read_plan", lambda directory, sha: plan())
    monkeypatch.setattr(r.gate, "check", lambda **kw: observation(head=api.head))
    binding = SimpleNamespace(project=PROJECT, repo=REPO,
                              worker_conversation=prior_state()["grant"]["worker_conversation"])
    registry = SimpleNamespace(require_ready=lambda _name: binding)
    current = {"next_action": "idle", "worker_message_id": WORKER,
               "controller_message_id": CONTROLLER, "controller_phase": "ready",
               "work_id": None}
    monkeypatch.setattr(a, "_load_runtime", lambda *args: (registry, object(),
                          lambda **kw: current))
    return registry, current


def auth(tmp_path, monkeypatch, api, accept=True):
    patch_external(monkeypatch, api)
    if not accept:
        with pytest.raises(r.RepairStop, match="DECLINED"):
            r.authorize(directory=tmp_path, registry_path=Path("x"),
                        store_path=Path("y"), auth_file=Path("z"), api=api,
                        confirm=lambda _: "NO")
        return None
    result = r.authorize(directory=tmp_path, registry_path=Path("x"),
                         store_path=Path("y"), auth_file=Path("z"), api=api,
                         confirm=lambda prompt: prompt.removeprefix("Type ").removesuffix(": "))
    assert result["status"] == "CI_REPAIR_DELEGATED_NOT_RUNNING"
    return r._read(tmp_path)


def test_explicit_repair_delegation_is_required(tmp_path, monkeypatch):
    api = FakeApi()
    auth(tmp_path, monkeypatch, api, accept=False)
    assert not r._state_file(tmp_path).exists()
    assert not api.writes


def test_authorize_only_binds_exact_existing_draft(tmp_path, monkeypatch):
    api = FakeApi()
    state = auth(tmp_path, monkeypatch, api)
    assert state["grant"]["pr_number"] == 62
    assert state["grant"]["allowed_paths"] == sorted(FILES)
    assert state["phase"] == "resume"
    assert not api.writes
    with pytest.raises(r.RepairStop, match="ALREADY_EXISTS"):
        r.authorize(directory=tmp_path, registry_path=Path("x"),
                    store_path=Path("y"), auth_file=Path("z"), api=api)


def test_grant_scope_changed_or_bad_budget_prevents_authorization(tmp_path, monkeypatch):
    api = FakeApi()
    patch_external(monkeypatch, api)
    api.head = NEW_HEAD
    with pytest.raises(r.RepairStop, match="EXACT_OPEN_DRAFT_PR"):
        r.authorize(directory=tmp_path, registry_path=Path("x"),
                    store_path=Path("y"), auth_file=Path("z"), api=api,
                    confirm=lambda _: "YES")
    assert not r._state_file(tmp_path).exists()
    with pytest.raises(r.RepairStop, match="BUDGET"):
        r.authorize(directory=tmp_path, registry_path=Path("x"),
                    store_path=Path("y"), auth_file=Path("z"), api=FakeApi(),
                    max_repairs=3)


def test_extra_changed_file_prevents_repair(tmp_path, monkeypatch):
    api = FakeApi()
    api.pr_changed_files = 3
    patch_external(monkeypatch, api)
    with pytest.raises(r.RepairStop, match="PR_CHANGED_FILE_COUNT"):
        r.authorize(directory=tmp_path, registry_path=Path("x"),
                    store_path=Path("y"), auth_file=Path("z"), api=api,
                    confirm=lambda _: "YES")


def test_task_contains_exact_sha_and_lint_under_limit(tmp_path, monkeypatch):
    api = FakeApi()
    state = auth(tmp_path, monkeypatch, api)
    output = r._task(state, "SIM102: nested if; SIM300: Yoda condition" * 8)
    assert HEAD in output and "SIM102" in output and "edits" in output
    assert 5 <= len(output) <= 500


def test_gh_failed_log_is_read_only_and_condensed():
    commands = []
    def execute(cmd, **kwargs):
        commands.append(cmd)
        return SimpleNamespace(returncode=0, stdout="""
Python 3.10  Run Ruff SIM102 Use a single `if` statement instead of nested `if` statements
Python 3.10  Run Ruff    --> src/adaptive_reservoir/benchmarks/tdnr_statistics.py:217:9
Python 3.11  Run Ruff SIM300 Yoda condition detected
Python 3.11  Run Ruff    --> tests/benchmarks/test_tdnr_statistics.py:73:12
Python 3.12  Run Ruff SIM300 Yoda condition detected
Python 3.12  Run Ruff    --> tests/benchmarks/test_tdnr_statistics.py:74:12
""")
    msg = r._lint_diagnostics(repo=REPO, run_ids=[44904990640], executor=execute)
    assert "SIM102 tdnr_statistics.py:217:9" in msg
    assert "SIM300 test_tdnr_statistics.py:73:12" in msg
    assert "SIM300 test_tdnr_statistics.py:74:12" in msg
    assert commands == [["gh", "run", "view", "44904990640", "--repo", REPO, "--log-failed"]]


def test_failed_or_missing_gh_log_blocks_before_cognition():
    def bad(*args, **kw):
        return SimpleNamespace(returncode=1, stdout="")
    with pytest.raises(r.RepairStop, match="UNAVAILABLE"):
        r._lint_diagnostics(repo=REPO, run_ids=[1], executor=bad)


def test_reject_missing_duplicate_and_outside_replacement(tmp_path, monkeypatch):
    api = FakeApi()
    state = auth(tmp_path, monkeypatch, api)
    cases = [
        {"base_sha": HEAD, "edits": [{"path": SRC, "old": "no match", "new": "x"}], "summary": "x"},
        {"base_sha": HEAD, "edits": [{"path": "README.md", "old": "a", "new": "b"}], "summary": "x"},
        {"base_sha": NEW_HEAD, "edits": [{"path": SRC, "old": "a = 1", "new": "a = 3"}], "summary": "x"},
        {"base_sha": HEAD, "edits": [{"path": SRC, "old": "a = 1", "new": "a = 1"}], "summary": "x"},
    ]
    for item in cases:
        with pytest.raises(r.RepairStop):
            r._edit_plan(state=state, directory=tmp_path,
                         worker_text=json.dumps(item), worker_id=PROPOSAL_WORKER,
                         controller_id=CONTROLLER, api=api)
    assert not api.writes


def test_prepare_and_publish_same_draft_with_sha_binding(tmp_path, monkeypatch):
    api = FakeApi()
    state = auth(tmp_path, monkeypatch, api)
    proposal = {"base_sha": HEAD, "edits": [
        {"path": SRC, "old": "a = 1", "new": "a = 3"},
        {"path": TEST, "old": "A == range(1)", "new": "range(1) == A"},
    ], "summary": "fix Ruff"}
    edit_plan = r._edit_plan(state=state, directory=tmp_path,
                             worker_text=json.dumps(proposal), worker_id=PROPOSAL_WORKER,
                             controller_id=CONTROLLER, api=api)
    r.a._atomic_new(r._plan_path(tmp_path, edit_plan["plan_sha256"]), edit_plan)
    state.update(last_worker_id=PROPOSAL_WORKER, expected_controller_id=CONTROLLER,
                 pending_plan_sha256=edit_plan["plan_sha256"])
    result = r._publish(state=state, directory=tmp_path, api=api)
    assert result["phase"] == "completed" and result["pr_number"] == 62
    assert api.head == NEW_HEAD
    assert api.files[SRC] == "a = 3\nb = 2\n"
    assert api.files[TEST] == "assert range(1) == A\n"
    assert len(api.writes) == 2
    with pytest.raises(r.RepairStop, match="ALREADY_ADMITTED"):
        r._publish(state=state, directory=tmp_path, api=api)


def test_ambiguous_git_write_fails_closed_with_lock(tmp_path, monkeypatch):
    api = FakeApi()
    state = auth(tmp_path, monkeypatch, api)
    edit_plan = r._edit_plan(state=state, directory=tmp_path,
        worker_text=json.dumps({"base_sha": HEAD, "edits": [
            {"path": SRC, "old": "a = 1", "new": "a = 4"}], "summary": "fix"}),
        worker_id=PROPOSAL_WORKER, controller_id=CONTROLLER, api=api)
    a._atomic_new(r._plan_path(tmp_path, edit_plan["plan_sha256"]), edit_plan)
    state.update(last_worker_id=PROPOSAL_WORKER, expected_controller_id=CONTROLLER,
                 pending_plan_sha256=edit_plan["plan_sha256"])
    api.fail_after_first_write = True
    with pytest.raises(r.RepairStop, match="AMBIGUOUS"):
        r._publish(state=state, directory=tmp_path, api=api)
    lock = tmp_path / "ci_repair" / "receipts" / (edit_plan["plan_sha256"] + ".lock")
    assert lock.is_file() and api.writes == [SRC]
    with pytest.raises(r.RepairStop):
        r._publish(state=state, directory=tmp_path, api=api)


def test_failed_ci_later_passes_without_new_worker_send(tmp_path, monkeypatch):
    api = FakeApi()
    state = auth(tmp_path, monkeypatch, api)
    state["phase"] = "check_ci"
    r._write(tmp_path, state)
    monkeypatch.setattr(r.gate, "check", lambda **kw: observation("CI_PASSED"))
    output = r.step(directory=tmp_path, registry_path=Path("x"), store_path=Path("y"),
                    auth_file=Path("z"), supervisor_file=Path("s"), api=api)
    assert output == {"status": "COMPLETE", "reason": "REPAIRED_PR_CI_PASSED"}
    assert not api.writes


def test_unconfirmed_prior_send_is_not_replayed(tmp_path, monkeypatch):
    api = FakeApi()
    state = auth(tmp_path, monkeypatch, api)
    state["phase"] = "worker_send_admitted"
    r._write(tmp_path, state)
    with pytest.raises(r.RepairStop, match="NO_RETRY"):
        r.step(directory=tmp_path, registry_path=Path("x"), store_path=Path("y"),
               auth_file=Path("z"), supervisor_file=Path("s"), api=api)
    assert not api.writes


def test_expired_permission_blocks_without_effects(tmp_path, monkeypatch):
    api = FakeApi()
    state = auth(tmp_path, monkeypatch, api)
    state["grant"]["expires_unix"] = int(time.time()) - 1
    state["grant_sha256"] = a._sha(a._canonical(state["grant"]))
    r._write(tmp_path, state)
    output = r.step(directory=tmp_path, registry_path=Path("x"), store_path=Path("y"),
                    auth_file=Path("z"), supervisor_file=Path("s"), api=api)
    assert output["reason"] == "REPAIR_GRANT_EXPIRED"
    assert not api.writes


def test_grant_modification_blocks_before_remote_call(tmp_path, monkeypatch):
    api = FakeApi()
    state = auth(tmp_path, monkeypatch, api)
    state["grant"]["allowed_paths"].append(".github/workflows/pwn.yml")
    r._write(tmp_path, state)
    with pytest.raises(r.RepairStop, match="INVALID_OR_TAMPERED"):
        r.step(directory=tmp_path, registry_path=Path("x"), store_path=Path("y"),
               auth_file=Path("z"), supervisor_file=Path("s"), api=api)
    assert not api.writes


def test_old_original_grant_is_not_modified(tmp_path, monkeypatch):
    api = FakeApi()
    parent = json.dumps(prior_state(), sort_keys=True)
    auth(tmp_path, monkeypatch, api)
    assert json.dumps(a._read_state(tmp_path), sort_keys=True) == parent


def test_complete_worker_controller_repair_ci_flow(tmp_path, monkeypatch):
    """A single delegated repair updates the SAME PR, then CI passes."""
    import sys
    import types

    api = FakeApi()
    state = auth(tmp_path, monkeypatch, api)
    log = []
    holder = {"worker": WORKER, "controller": CONTROLLER, "frontier": "idle",
              "latest_text": "prior worker"}
    source = json.dumps({"base_sha": HEAD, "edits": [
        {"path": SRC, "old": "a = 1", "new": "a = 5"}],
        "summary": "Ruff fix"})
    binding = SimpleNamespace(project=PROJECT, repo=REPO,
                              worker_conversation=prior_state()["grant"]["worker_conversation"],
                              controller_conversation="6b00125f-ae58-83eb-9c69-6c136969456a")
    registry = SimpleNamespace(require_ready=lambda _: binding)

    def probe(**kwargs):
        return {"next_action": holder["frontier"], "work_id": None,
                "worker_message_id": holder["worker"],
                "controller_message_id": holder["controller"],
                "controller_phase": "ready"}

    def latest(client, conversation):
        if conversation == binding.worker_conversation:
            return SimpleNamespace(message_id=holder["worker"],
                                   text=holder["latest_text"])
        return SimpleNamespace(message_id=holder["controller"], text="prior controller")

    class Store:
        def __init__(self, reg):
            pass
        def arm(self, **kwargs):
            log.append("arm")
            holder["frontier"] = "continue_worker"

    def advance(**kwargs):
        if kwargs["requested"] == "continue_worker":
            log.append("worker")
            holder["worker"] = PROPOSAL_WORKER
            holder["latest_text"] = source
            holder["frontier"] = "interpret"
            return {"status": "WORKER_CONTINUED_READBACK_VERIFIED",
                    "worker_message_id": PROPOSAL_WORKER}
        log.append("controller")
        holder["controller"] = "77777777-7777-4777-8777-777777777777"
        holder["frontier"] = "idle"
        return {"decision": "no_commands", "steps": 0,
                "controller_message_id": holder["controller"]}

    for name, attrs in {
        "tools.dw_codexia_controller_command_v1": {"_latest": latest},
        "tools.dw6_governed_work_loop_v1": {"advance": advance},
        "tools.dw6_worker_continuation_v1": {
            "_goal": lambda x: x if 5 <= len(x) <= 500 else (_ for _ in ()).throw(ValueError()),
            "_frontier": lambda **kwargs: None,
            "WorkerContinuationStore": Store,
        },
    }.items():
        mod = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(mod, key, value)
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setattr(r, "_lint_diagnostics", lambda **kwargs: "SIM102, SIM300")
    monkeypatch.setattr(r.gate, "check", lambda **kwargs: observation(
        "CI_FAILED" if api.head == HEAD else "CI_PENDING", head=api.head))

    opts = {"directory": tmp_path, "registry_path": Path("r"),
            "store_path": Path("s"), "auth_file": Path("a"),
            "supervisor_file": Path("f"), "api": api,
            "runtime_factory": lambda *args: (registry, object(), probe)}
    assert r.step(**opts)["status"] == "REPAIR_WORKER_VERIFIED"
    assert r.step(**opts)["status"] == "REPAIR_CONTROLLER_VERIFIED"
    assert r.step(**opts)["status"] == "SAME_DRAFT_REPAIR_PREPARED"
    result = r.step(**opts)
    assert result["status"] == "SAME_DRAFT_REPAIRED"
    assert result["pr_number"] == 62
    assert api.writes == [SRC]
    assert log == ["arm", "worker", "controller"]
    assert r.step(**opts)["status"] == "CI_PENDING"
    monkeypatch.setattr(r.gate, "check", lambda **kwargs: observation("CI_PASSED", head=api.head))
    assert r.step(**opts) == {"status": "COMPLETE", "reason": "REPAIRED_PR_CI_PASSED"}
    assert r._read(tmp_path)["phase"] == "complete"

"""DW6.4 offline contract tests — no GitHub writes or CWA sends."""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import dw6_unified_work_v1 as u

REPO = "kymuco/adaptive-reservoir"
PROJECT = "adaptive-reservoir"
CONV = "6b0011be-d220-83ed-8394-e802d22cc395"
WORKER = "c71bd3b9-6c95-4d4a-b0ca-68ca92f42f0e"
CONTROLLER = "8b38969d-dc14-4430-8990-53f273b7910e"
PLAN = "d" * 64
SOURCE = "src/adaptive_reservoir/benchmarks/tdnr_statistics.py"
TEST = "tests/benchmarks/test_tdnr_statistics.py"
BRANCH = "codexia/adaptive-reservoir-de6ee4abdcc1"
BASE = "codexia/adaptive-reservoir-a8807d84a183"
HEAD = "2640db6e5ce6e1bd5b5d6d2d925db4d9e5ccc206"


def fake_source():
    return {"grant": {"repo": REPO, "project": PROJECT,
                      "worker_conversation": CONV,
                      "allowed_prefixes": ["src/adaptive_reservoir/benchmarks/", "tests/benchmarks/"]},
            "grant_sha256": "b" * 64, "active_plan_sha256": PLAN,
            "active_pr_number": 62, "phase": "blocked",
            "reason": "DRAFT_PR_BUDGET_EXHAUSTED"}


def fake_repair():
    return {"grant": {"repo": REPO, "project": PROJECT,
                      "worker_conversation": CONV, "source_grant_sha256": "b" * 64,
                      "source_plan_sha256": PLAN, "branch": BRANCH,
                      "base_branch": BASE, "pr_number": 62},
            "grant_sha256": "f" * 64, "phase": "complete",
            "reason": "REPAIRED_PR_CI_PASSED", "active_head_sha": HEAD,
            "history": [{"head_sha": HEAD}], "last_worker_id": WORKER,
            "expected_controller_id": CONTROLLER}


def plan(branch=BRANCH, base=BASE):
    return {"repo": REPO, "project": PROJECT,
            "worker_conversation": CONV, "branch": branch,
            "base_branch": base,
            "files": [{"path": SOURCE}, {"path": TEST}]}


def ci(status="CI_PASSED", pr=62, head=HEAD):
    return {"status": status, "pr_number": pr,
            "url": f"https://github.com/{REPO}/pull/{pr}",
            "head_sha": head,
            "workflow_runs": ([{"id": 9001, "status": "completed",
                                "conclusion": "success" if status == "CI_PASSED" else "failure"}]
                              if status in u.a.TERMINAL_CI else []),
            "failed_steps": ([{"run_id": 9001, "job": "Python 3.11", "step": "Run tests"}]
                             if status == "CI_FAILED" else [])}


def seed(tmp_path, **overrides):
    grant = {"project": PROJECT, "repo": REPO, "worker_conversation": CONV,
             "allowed_prefixes": ["src/adaptive_reservoir/benchmarks/", "tests/benchmarks/"],
             "expires_unix": int(time.time()) + 3600, "max_drafts": 3,
             "max_repairs_per_pr": 2, "max_worker_turns": 12}
    state = {"schema": u.SCHEMA, "grant": grant,
             "grant_sha256": u.a._sha(u.a._canonical(grant)),
             "phase": "check_ci", "mode": None,
             "active_plan_sha256": PLAN, "active_pr_number": 62,
             "active_head_sha": HEAD, "active_branch": BRANCH,
             "base_branch": BASE,
             "expected_worker_id": WORKER, "expected_controller_id": CONTROLLER,
             "worker_turns": 0, "drafts_created": 0, "repairs_on_pr": 0,
             "history": [], "ci_evidence": None, "pending_plan_sha256": None}
    state.update(overrides)
    u.a._atomic_new(u._path(tmp_path), u._seal(state))
    return state


def patch_ci(monkeypatch, status="CI_PASSED"):
    monkeypatch.setattr(u, "_source_plan", lambda *_: plan())
    monkeypatch.setattr(u.repair, "_pr", lambda *args: None)
    monkeypatch.setattr(u.gate, "check", lambda **kw: ci(status))


def kw(tmp_path, **kwargs):
    return {"directory": tmp_path, "registry_path": Path("registry"),
            "store_path": Path("store"), "auth_file": Path("auth"),
            "supervisor_file": Path("supervisor"),
            "api": object(), **kwargs}


def test_authorize_exact_successful_repair_requires_explicit_confirmation(tmp_path, monkeypatch):
    monkeypatch.setattr(u.a, "_read_state", lambda _: fake_source())
    monkeypatch.setattr(u.repair, "_read", lambda _: fake_repair())
    monkeypatch.setattr(u.gate, "_read_plan", lambda *_: plan())
    monkeypatch.setattr(u, "_ci", lambda *args: ci())
    binding = SimpleNamespace(repo=REPO, worker_conversation=CONV)
    observed = {"next_action": "idle", "work_id": None, "controller_phase": "ready",
                "worker_message_id": WORKER, "controller_message_id": CONTROLLER}
    runtime = lambda *_: (SimpleNamespace(require_ready=lambda _: binding), object(),
                          lambda **kw: observed)
    fn = lambda confirm: u.authorize(directory=tmp_path, registry_path=Path("x"),
                                     store_path=Path("y"), auth_file=Path("z"),
                                     max_drafts=2, max_repairs=2, max_worker_turns=10,
                                     hours=12, api=object(), runtime_factory=runtime,
                                     confirm=confirm)
    with pytest.raises(u.UnifiedStop, match="DECLINED"):
        fn(lambda _: "NO")
    assert not u._path(tmp_path).exists()
    value = fn(lambda p: p[5:-2])  # e.g. 'Type UNIFIED 1234: '
    assert value["status"] == "UNIFIED_WORK_DELEGATED_NOT_RUNNING"
    state = u._read(tmp_path)
    assert state["grant"]["max_drafts"] == 2
    assert state["active_head_sha"] == HEAD
    with pytest.raises(u.UnifiedStop, match="ALREADY_EXISTS"):
        fn(lambda _: "YES")


def test_authorize_refuses_stale_ci(tmp_path, monkeypatch):
    monkeypatch.setattr(u.a, "_read_state", lambda _: fake_source())
    monkeypatch.setattr(u.repair, "_read", lambda _: fake_repair())
    monkeypatch.setattr(u.gate, "_read_plan", lambda *_: plan())
    monkeypatch.setattr(u, "_ci", lambda *args: ci("CI_FAILED"))
    with pytest.raises(u.UnifiedStop, match="NOT_CONFIRMED"):
        u.authorize(directory=tmp_path, registry_path=Path("x"),
                    store_path=Path("y"), auth_file=Path("z"),
                    max_drafts=2, max_repairs=2, max_worker_turns=10,
                    hours=12, api=object(), confirm=lambda _: "YES")


@pytest.mark.parametrize("budgets", [(0,2,10,12),(6,2,10,12),(2,0,10,12),
                                     (2,4,10,12),(2,2,25,12),(2,2,10,49)])
def test_grant_budget_ranges(tmp_path, budgets):
    with pytest.raises(u.UnifiedStop, match="BUDGET"):
        u.authorize(directory=tmp_path, registry_path=Path("x"), store_path=Path("y"),
                    auth_file=Path("z"), max_drafts=budgets[0], max_repairs=budgets[1],
                    max_worker_turns=budgets[2], hours=budgets[3], api=object())


def test_ci_pass_to_stage_and_current_receipt_recorded(tmp_path, monkeypatch):
    seed(tmp_path)
    patch_ci(monkeypatch)
    value = u.step(**kw(tmp_path))
    assert value["mode"] == "stage"
    assert u._read(tmp_path)["ci_evidence"] == ci()
    assert u._read(tmp_path)["phase"] == "worker_resume"


def test_ci_failure_to_same_pr_repair(tmp_path, monkeypatch):
    seed(tmp_path)
    patch_ci(monkeypatch, "CI_FAILED")
    monkeypatch.setattr(u, "_assert_repair_scope", lambda *args: None)
    value = u.step(**kw(tmp_path))
    assert value["mode"] == "repair"
    assert u._read(tmp_path)["ci_evidence"] == ci("CI_FAILED")


def test_pending_ci_never_contacts_worker(tmp_path, monkeypatch):
    seed(tmp_path)
    patch_ci(monkeypatch, "CI_PENDING")
    value = u.step(**kw(tmp_path), runtime_factory=lambda *_: pytest.fail("model transport called"))
    assert value["status"] == "CI_PENDING"
    assert u._read(tmp_path)["phase"] == "check_ci"


def test_failed_ci_at_repair_limit_blocks_before_worker(tmp_path, monkeypatch):
    seed(tmp_path, repairs_on_pr=2)
    patch_ci(monkeypatch, "CI_FAILED")
    assert u.step(**kw(tmp_path))["reason"] == "SAME_DRAFT_REPAIR_BUDGET_EXHAUSTED"
    assert u._read(tmp_path)["phase"] == "blocked"


def test_passed_ci_at_draft_limit_blocks_before_worker(tmp_path, monkeypatch):
    seed(tmp_path, drafts_created=3)
    patch_ci(monkeypatch)
    assert u.step(**kw(tmp_path))["reason"] == "DRAFT_BUDGET_REACHED_AFTER_CI_PASS"


def test_global_turn_quota_covers_repair_and_stage(tmp_path, monkeypatch):
    seed(tmp_path, phase="worker_resume", mode="repair", ci_evidence=ci("CI_FAILED"),
         worker_turns=12)
    monkeypatch.setattr(u, "_ci", lambda *_: ci("CI_FAILED"))
    assert u.step(**kw(tmp_path))["reason"] == "GLOBAL_WORKER_TURN_BUDGET_EXHAUSTED"


def test_ci_changed_between_read_and_send_blocks(tmp_path, monkeypatch):
    seed(tmp_path, phase="worker_resume", mode="stage", ci_evidence=ci())
    changed = ci()
    changed["workflow_runs"][0]["id"] = 9002
    monkeypatch.setattr(u, "_ci", lambda *args: changed)
    out = u.step(**kw(tmp_path))
    assert out["reason"] == "CI_EVIDENCE_CHANGED_BEFORE_WORKER_SEND"


def test_terminal_state_is_idempotent(tmp_path):
    seed(tmp_path, phase="complete", reason="WORKER_GOAL_DECLARED_COMPLETE")
    assert u.step(**kw(tmp_path))["status"] == "COMPLETE"


@pytest.mark.parametrize("phase", sorted(u.IN_FLIGHT))
def test_admitted_effects_never_replay(tmp_path, phase):
    seed(tmp_path, phase=phase)
    with pytest.raises(u.UnifiedStop, match="NO_RETRY"):
        u.step(**kw(tmp_path))


def test_read_rejects_tampered_grant(tmp_path):
    seed(tmp_path)
    data = json.loads(u._path(tmp_path).read_text())
    data["grant"]["max_drafts"] = 20
    u._path(tmp_path).write_text(json.dumps(data))
    with pytest.raises(u.UnifiedStop, match="TAMPERED"):
        u._read(tmp_path)


def test_expired_grant_never_queries_external_services(tmp_path):
    seed(tmp_path)
    s = u._read(tmp_path)
    s["grant"]["expires_unix"] = int(time.time()) - 1
    s["grant_sha256"] = u.a._sha(u.a._canonical(s["grant"]))
    u._set(tmp_path, s, "check_ci")
    out = u.step(**kw(tmp_path))
    assert out["reason"] == "UNIFIED_DELEGATION_EXPIRED"


def test_repair_task_uses_exact_head_and_file_scope(tmp_path, monkeypatch):
    import sys
    import types
    continuation = types.ModuleType("tools.dw6_worker_continuation_v1")
    continuation._goal = lambda text: text if 5 <= len(text) <= 500 else (_ for _ in ()).throw(ValueError("too long"))
    monkeypatch.setitem(sys.modules, continuation.__name__, continuation)
    s = seed(tmp_path, phase="worker_resume", mode="repair", ci_evidence=ci("CI_FAILED"))
    monkeypatch.setattr(u, "_source_plan", lambda *_: plan())
    msg = u._task(s, tmp_path, "FAILED test_tdnr_statistics.py::test_a AssertionError")
    assert HEAD in msg and "edits" in msg and "test_tdnr_statistics" in msg
    assert len(msg) <= 500


def test_repair_plan_rejects_writes_outside_allowlist(tmp_path, monkeypatch):
    s = seed(tmp_path)
    edited = plan()
    edited["files"].append({"path": ".github/workflows/ci.yml"})
    monkeypatch.setattr(u.gate, "_read_plan", lambda *_: edited)
    with pytest.raises(u.UnifiedStop, match="OUTSIDE_DELEGATED_PREFIX"):
        u._repair_view(s, tmp_path)


def test_successful_repair_updates_head_and_clears_stale_ci(tmp_path, monkeypatch):
    s = seed(tmp_path, phase="repair_publish", mode="repair",
             ci_evidence=ci("CI_FAILED"), pending_plan_sha256="a" * 64,
             last_worker_id=WORKER)
    monkeypatch.setattr(u, "_repair_view", lambda state, path: {
        "grant": {"repo": REPO, "pr_number": 62, "branch": BRANCH,
                  "base_branch": BASE, "allowed_paths": [SOURCE]},
        "grant_sha256": s["grant_sha256"], "active_head_sha": HEAD,
        "last_worker_id": WORKER, "expected_controller_id": CONTROLLER,
        "pending_plan_sha256": "a" * 64})
    monkeypatch.setattr(u.repair, "_publish", lambda **kw: {"head_sha": "f" * 40,
                                                               "plan_sha256": "a" * 64})
    out = u._publish(s=s, directory=tmp_path, api=object())
    assert out["status"] == "SAME_DRAFT_REPAIRED"
    now = u._read(tmp_path)
    assert now["phase"] == "check_ci" and now["ci_evidence"] is None
    assert now["active_head_sha"] == "f" * 40 and now["repairs_on_pr"] == 1
    monkeypatch.setattr(u, "_ci", lambda *args: ci("CI_PASSED", head="f" * 40))
    value = u.step(**kw(tmp_path))
    assert value["mode"] == "stage"
    assert u._read(tmp_path)["ci_evidence"]["status"] == "CI_PASSED"
    assert u._read(tmp_path)["ci_evidence"]["head_sha"] == "f" * 40


def test_successful_new_draft_resets_repair_budget(tmp_path, monkeypatch):
    sha = "e" * 64
    s = seed(tmp_path, phase="publish", mode="stage", pending_plan_sha256=sha,
             last_worker_id=WORKER, repairs_on_pr=2)
    next_plan = {"project": PROJECT, "repo": REPO, "base_sha": HEAD,
                 "base_branch": BRANCH, "branch": "codexia/adaptive-reservoir-new",
                 "proposal_message_id": WORKER}
    monkeypatch.setattr(u.gate, "_read_plan", lambda *args: next_plan)
    monkeypatch.setattr(u.gate, "publish", lambda **kw: {"status": "DRAFT_PR_CREATED", "pr_number": 63})
    monkeypatch.setattr(u.gate, "_get_head", lambda *args: "f" * 40)
    out = u._publish(s=s, directory=tmp_path, api=object())
    state = u._read(tmp_path)
    assert out["pr_number"] == 63
    assert state["phase"] == "check_ci" and state["repairs_on_pr"] == 0
    assert state["active_branch"] == next_plan["branch"]
    assert state["base_branch"] == BRANCH
    assert state["drafts_created"] == 1


def test_worker_goal_completion_requires_last_passed_ci(tmp_path, monkeypatch):
    s = seed(tmp_path, phase="prepare", mode="stage", ci_evidence=ci(),
             last_worker_id=WORKER)
    worker = SimpleNamespace(message_id=WORKER,
                             text=json.dumps({"kind": "complete", "reason": "done"}))
    binding = SimpleNamespace(worker_conversation=CONV)
    reg = SimpleNamespace(require_ready=lambda _: binding)
    monkeypatch.setattr(u, "_source_plan", lambda *_: plan())
    monkeypatch.setattr(u, "_ci", lambda *_: ci())
    from sys import modules
    # Actual Controller tool is not present in offline environment.
    import types
    module = types.ModuleType("tools.dw_codexia_controller_command_v1")
    module._latest = lambda client, conv: worker
    monkeypatch.setitem(modules, module.__name__, module)
    out = u._prepare(s=s, directory=tmp_path, registry=reg, client=object(),
                     observed={"next_action": "idle", "work_id": None,
                               "worker_message_id": WORKER, "controller_message_id": CONTROLLER},
                     registry_path=Path("x"), auth_file=Path("z"), api=object())
    assert out == {"status": "COMPLETE", "reason": "WORKER_GOAL_DECLARED_COMPLETE"}


def test_lock_prevents_concurrent_drivers(tmp_path):
    seed(tmp_path)
    with u.a._lock(tmp_path):
        with pytest.raises(u.a.AutochatStop, match="LOCK_EXISTS"):
            u.drive(directory=tmp_path, registry_path=Path("x"),
                    store_path=Path("y"), auth_file=Path("z"),
                    supervisor_file=Path("w"), steps=2, poll_seconds=0,
                    model="gpt-6", effort="high", api=object())


def test_driver_stops_on_pending_ci_without_sending(tmp_path, monkeypatch):
    seed(tmp_path)
    monkeypatch.setattr(u, "_ci", lambda *args: ci("CI_PENDING"))
    out = u.drive(directory=tmp_path, registry_path=Path("x"),
                  store_path=Path("y"), auth_file=Path("z"),
                  supervisor_file=Path("w"), steps=4, poll_seconds=0,
                  model="gpt-6", effort="high", api=object(),
                  runtime_factory=lambda *_: pytest.fail("unexpected model send"))
    assert out["last"]["status"] == "CI_PENDING"
    assert out["steps"] == 1


def test_ci_identity_mismatch_is_rejected(tmp_path, monkeypatch):
    s = seed(tmp_path)
    monkeypatch.setattr(u, "_source_plan", lambda *_: plan())
    monkeypatch.setattr(u.repair, "_pr", lambda *args: None)
    monkeypatch.setattr(u.gate, "check", lambda **kw: ci(head="f" * 40))
    with pytest.raises(u.UnifiedStop, match="EXACT_CI_IDENTITY_CHANGED"):
        u._ci(s, tmp_path, object())


def test_stage_and_repair_choose_same_worker_chat(tmp_path):
    s = seed(tmp_path)
    assert s["grant"]["worker_conversation"] == CONV
    assert not (tmp_path / "ci_repair" / "state.json").exists()
    assert not (tmp_path / "autochat" / "state.json").exists()


def test_exact_ci_revalidated_before_prepare(tmp_path, monkeypatch):
    import types
    import sys
    module = types.ModuleType("tools.dw_codexia_controller_command_v1")
    module._latest = lambda *args: None
    monkeypatch.setitem(sys.modules, module.__name__, module)
    s = seed(tmp_path, phase="prepare", mode="stage", ci_evidence=ci(),
             last_worker_id=WORKER)
    monkeypatch.setattr(u, "_ci", lambda *_: ci("CI_FAILED"))
    reg = SimpleNamespace(require_ready=lambda _: SimpleNamespace(worker_conversation=CONV))
    assert u._prepare(s=s, directory=tmp_path, registry=reg, client=object(),
                      observed={"next_action": "idle", "work_id": None,
                                "worker_message_id": WORKER,
                                "controller_message_id": CONTROLLER},
                      registry_path=Path("x"), auth_file=Path("z"),
                      api=object())["reason"] == "CI_CHANGED_BEFORE_WORK_PREPARATION"


def test_exact_ci_revalidated_before_publish(tmp_path, monkeypatch):
    seed(tmp_path, phase="publish", mode="stage", ci_evidence=ci(),
         last_worker_id=WORKER, pending_plan_sha256="e" * 64)
    monkeypatch.setattr(u, "_ci", lambda *_: ci("CI_FAILED"))
    registry = SimpleNamespace(require_ready=lambda _: SimpleNamespace(repo=REPO,
                                            worker_conversation=CONV))
    frontier = {"next_action": "idle", "work_id": None,
                "worker_message_id": WORKER, "controller_message_id": CONTROLLER}
    out = u.step(**kw(tmp_path), runtime_factory=lambda *_: (
        registry, object(), lambda **_: frontier))
    assert out["reason"] == "CI_CHANGED_BEFORE_GITHUB_PUBLICATION"


def test_sketch_e2e_ci_pass_new_draft_fail_repair_pass_continue(tmp_path, monkeypatch):
    """No real sends or writes. Exercise whole unified state machine transitions."""
    import sys
    import types
    continuation = types.ModuleType("tools.dw6_worker_continuation_v1")
    continuation._goal = lambda task: task
    monkeypatch.setitem(sys.modules, continuation.__name__, continuation)
    seed(tmp_path)
    head_stage = "a" * 40
    head_fixed = "b" * 40
    new_branch = "codexia/adaptive-reservoir-next"
    new_plan_sha = "e" * 64
    repair_plan_sha = "f" * 64
    events = []

    def source_plan(state, directory):
        return plan(new_branch, BRANCH) if state["active_pr_number"] == 63 else plan()

    def lookup_plan(directory, digest):
        if digest == new_plan_sha:
            return {**plan(new_branch, BRANCH), "base_sha": HEAD,
                    "proposal_message_id": WORKER}
        return plan()

    def observe(state, directory, api):
        if state["active_pr_number"] == 62:
            return ci("CI_PASSED")
        if state["active_head_sha"] == head_stage:
            return ci("CI_FAILED", pr=63, head=head_stage)
        return ci("CI_PASSED", pr=63, head=head_fixed)

    def mock_worker(**kwargs):
        state, directory = kwargs["s"], kwargs["directory"]
        events.append("worker:" + state["mode"])
        u._set(directory, state, "interpret", last_worker_id=WORKER,
               worker_turns=state["worker_turns"] + 1)
        return {"status": "WORKER_VERIFIED"}

    def mock_controller(**kwargs):
        state, directory = kwargs["s"], kwargs["directory"]
        events.append("controller:" + state["mode"])
        u._set(directory, state, "prepare")
        return {"status": "CONTROLLER_VERIFIED"}

    def mock_prepare(**kwargs):
        state, directory = kwargs["s"], kwargs["directory"]
        if state["mode"] == "stage" and state["drafts_created"]:
            events.append("goal_complete")
            return u._stop(directory, state, "WORKER_GOAL_DECLARED_COMPLETE", complete=True)
        events.append("prepare:" + state["mode"])
        u._set(directory, state, "publish" if state["mode"] == "stage" else "repair_publish",
               pending_plan_sha256=new_plan_sha if state["mode"] == "stage" else repair_plan_sha)
        return {"status": "PREPARED"}

    def runtime(*_):
        registry = SimpleNamespace(require_ready=lambda _: SimpleNamespace(
            repo=REPO, worker_conversation=CONV))
        def probe(**kwargs):
            state = u._read(tmp_path)
            return {"next_action": "interpret" if state["phase"] == "interpret" else "idle",
                    "work_id": None, "controller_phase": "ready",
                    "worker_message_id": state.get("last_worker_id", state["expected_worker_id"]),
                    "controller_message_id": state["expected_controller_id"]}
        return registry, object(), probe

    monkeypatch.setattr(u, "_source_plan", source_plan)
    monkeypatch.setattr(u, "_ci", observe)
    monkeypatch.setattr(u, "_assert_repair_scope", lambda *args: None)
    monkeypatch.setattr(u, "_worker_send", mock_worker)
    monkeypatch.setattr(u, "_controller_send", mock_controller)
    monkeypatch.setattr(u, "_prepare", mock_prepare)
    monkeypatch.setattr(u.gate, "_read_plan", lookup_plan)
    monkeypatch.setattr(u.gate, "publish", lambda **kwargs: {
        "status": "DRAFT_PR_CREATED", "pr_number": 63})
    monkeypatch.setattr(u.gate, "_get_head", lambda *args: head_stage)
    monkeypatch.setattr(u, "_repair_view", lambda state, directory: {
        "grant": {"repo": REPO, "pr_number": 63, "branch": new_branch,
                  "base_branch": BRANCH, "allowed_paths": [SOURCE, TEST]},
        "grant_sha256": state["grant_sha256"],
        "active_head_sha": state["active_head_sha"],
        "pending_plan_sha256": state["pending_plan_sha256"],
        "last_worker_id": state["last_worker_id"],
        "expected_controller_id": state["expected_controller_id"]})
    monkeypatch.setattr(u.repair, "_publish", lambda **kwargs: {
        "head_sha": head_fixed, "plan_sha256": repair_plan_sha})
    monkeypatch.setattr(u.repair, "_lint_diagnostics", lambda **kwargs: "FAILED test_example::test_regression")

    result = u.drive(directory=tmp_path, registry_path=Path("r"),
                     store_path=Path("s"), auth_file=Path("a"),
                     supervisor_file=Path("sup"), steps=40, poll_seconds=0,
                     model="gpt-6", effort="high", api=object(),
                     runtime_factory=runtime)
    state = u._read(tmp_path)
    assert result["phase"] == "complete"
    assert state["drafts_created"] == 1 and state["repairs_on_pr"] == 1
    assert state["worker_turns"] == 3
    assert state["active_pr_number"] == 63 and state["active_head_sha"] == head_fixed
    assert state["ci_evidence"] == ci("CI_PASSED", pr=63, head=head_fixed)
    assert [entry["kind"] for entry in state["history"]] == ["new_draft", "same_draft_repair"]
    assert events == ["worker:stage", "controller:stage", "prepare:stage",
                      "worker:repair", "controller:repair", "prepare:repair",
                      "worker:stage", "controller:stage", "goal_complete"]

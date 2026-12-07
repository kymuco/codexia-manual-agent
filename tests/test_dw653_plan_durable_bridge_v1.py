"""Offline-only tests: no process launch, remote calls, or production journal mutation."""
from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import patch

import pytest
from tools import dw653_plan_durable_bridge_v1 as bridge


def test_id_fixture_is_deterministic_and_distinct():
    ids = bridge.smoke_ids()
    assert ids == bridge.smoke_ids()
    assert len(set(ids)) == 4


def test_schema_and_fixed_two_commands():
    assert bridge.MAX_STEPS == 2
    assert bridge.SMOKE_COMMANDS == ("python -V", 'python -c "print(653)"')
    assert "shell" not in bridge.SMOKE_SOURCE.lower()


def test_canonical_digest_rejects_infinite():
    with pytest.raises(ValueError):
        bridge.canonical({"bad": float("inf")})


def test_digest_is_stable_for_key_order():
    assert bridge.digest({"b": 1, "a": 2}) == bridge.digest({"a": 2, "b": 1})


def test_known_sha_works():
    assert bridge.digest({"example": 3}) == hashlib.sha256('{"example":3}'.encode()).hexdigest()


def test_smoke_decision_exact_plan_and_valid_source(tmp_path):
    d = bridge.make_smoke_decision(tmp_path)
    assert len(d.plan.steps) == 2
    assert [s.command for s in d.plan.steps] == list(bridge.SMOKE_COMMANDS)
    assert all(s.shell == "powershell" and s.cwd == "." for s in d.plan.steps)
    assert d.source.project == "dw653-smoke"
    assert d.source.workspace == str(tmp_path.resolve())
    from codexia_manual_agent.workflow_runtime.controller_command_v1 import ControllerCommandDecision
    assert ControllerCommandDecision.parse(d.to_json()).to_json() == d.to_json()


def test_smoke_provider_matches_existing_workflow():
    from codexia_manual_agent.workflow_runtime.controller_shell_execution_v1 import (
        workflow_binding, pack_binding,
    )
    p = bridge._plugins().get(bridge.PROVIDER_REF)
    dist = p.codexia_pack_distribution()
    assert dist["pack"] == pack_binding().to_dict()
    assert dist["workflows"] == [workflow_binding().to_dict()]
    assert dist["roles"] == []
    assert len(dist["capabilities"]) == 1
    assert p.codexia_workflow_implementation(workflow_binding().to_dict()).binding == workflow_binding()
    with pytest.raises(ValueError):
        p.codexia_workflow_implementation({"version": "modified"})


def test_other_provider_rejected():
    with pytest.raises(ValueError, match="PROVIDER_CHANGED"):
        bridge._plugins().get("untrusted:provider@latest")


def test_clean_journal_guard(tmp_path):
    journal = tmp_path / "smoke"
    bridge._require_clean_journal(journal)
    journal.mkdir()
    with pytest.raises(ValueError, match="JOURNAL_ALREADY_EXISTS"):
        bridge._require_clean_journal(journal)


def test_prepare_never_launches_process(tmp_path, monkeypatch):
    journal = tmp_path / "smoke"
    def no_subprocess(*args, **kwargs):
        raise AssertionError("process execution forbidden during prepare")
    monkeypatch.setattr("subprocess.Popen", no_subprocess)
    prepared = bridge.prepare(journal, tmp_path)
    assert prepared["status"] == "DW653_SMOKE_PREPARED_NOT_APPROVED_NOT_EXECUTED"
    assert prepared["process_launches"] == 0
    assert (journal / "work.sqlite3").is_file()
    assert not (journal / "attempts.sqlite3").exists()
    assert len(bridge._store(journal).events(prepared["work_id"])) >= 2
    with pytest.raises(ValueError, match="JOURNAL_ALREADY_EXISTS"):
        bridge.prepare(journal, tmp_path)


def test_drive_rejects_unreviewed_smoke(tmp_path, monkeypatch):
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("process launched")))
    journal = tmp_path / "smoke"
    p = bridge.prepare(journal, tmp_path)
    with pytest.raises(ValueError, match="REVIEW_MISSING"):
        bridge.drive_one(journal, tmp_path, p["work_id"])
    assert not (journal / "attempts.sqlite3").exists()


def test_exact_review_requires_digest(tmp_path, monkeypatch):
    journal = tmp_path / "smoke"
    p = bridge.prepare(journal, tmp_path)
    monkeypatch.setattr("builtins.input", lambda _prompt: "REVIEW wrong")
    with pytest.raises(ValueError, match="REVIEW_DECLINED"):
        bridge.authorize_review(journal, tmp_path, p["work_id"])
    assert not (journal / "attempts.sqlite3").exists()


def test_review_then_declined_execution_has_zero_attempts(tmp_path, monkeypatch):
    journal = tmp_path / "smoke"
    p = bridge.prepare(journal, tmp_path)
    monkeypatch.setattr("builtins.input", lambda _prompt: "REVIEW " + p["plan_sha256"][:12])
    r = bridge.authorize_review(journal, tmp_path, p["work_id"])
    assert r["status"] == "DW653_EXACT_SMOKE_PLAN_REVIEWED_NO_PROCESS_EFFECT"
    monkeypatch.setattr("builtins.input", lambda _prompt: "DECLINE")
    with pytest.raises(ValueError, match="LOCAL_HOST_AUTHORIZATION_DECLINED"):
        bridge.drive_one(journal, tmp_path, p["work_id"])
    assert not (journal / "attempts.sqlite3").exists()


def test_wrong_workspace_rejected(tmp_path):
    journal = tmp_path / "smoke"
    p = bridge.prepare(journal, tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(ValueError, match="NOT_EXACT_SYNTHETIC_SMOKE_PLAN"):
        bridge._status(journal, other, p["work_id"])


def test_missing_attempt_guard(tmp_path):
    journal = tmp_path / "smoke"
    p = bridge.prepare(journal, tmp_path)
    with pytest.raises(ValueError, match="EXACT_PLAN_HUMAN_REVIEW_MISSING"):
        bridge.reconcile(journal, tmp_path, p["work_id"], resume_unconsumed=False)


def test_python_source_compiles():
    source = Path(bridge.__file__).read_text(encoding="utf-8")
    compile(source, str(bridge.__file__), "exec")
    assert "DurableStandaloneProcessCapabilityPort" in source
    assert "CapabilityHostBridge(store).record_outcome" in source
    assert "resume_unconsumed=resume_unconsumed" in source

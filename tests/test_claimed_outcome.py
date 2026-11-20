from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing

import pytest
from test_g2_13_cognition_handoff_boundary import AsyncPort, _requested

from codexia_manual_agent.reconciliation.claimed_outcome import ClaimedOutcomeAdmission
from codexia_manual_agent.reconciliation.experimental_claim_gate import (
    install_experimental_claim_gate,
)
from codexia_manual_agent.reconciliation.outcome_write_quarantine import (
    install_outcome_write_quarantine,
    outcome_write_quarantine_installed,
)
from codexia_manual_agent.reconciliation.provider_claim_index import (
    ProviderResultClaimIndex,
    ProviderResultIdentity,
    ResultAlreadyClaimed,
    ResultClaimBinding,
)
from codexia_manual_agent.role_core import (
    CognitionOutcome,
    CognitionTransportBridge,
    RoleRunState,
    project_cognition_handoff,
)
from codexia_manual_agent.work_core import (
    SqliteWorkStore,
    WorkConcurrencyError,
    WorkEvent,
)


def _setup(tmp_path):
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, _, request = _requested(store)
    CognitionTransportBridge(store).dispatch_once(request, AsyncPort("test-port"))
    handoff = project_cognition_handoff(store.events(work.work_id), request.request_id)
    outcome = CognitionOutcome.succeeded(
        request, output_text="synthetic answer"
    ).bind_to_snapshot(store.snapshot(work.work_id))
    identity = ProviderResultIdentity("provider", "account", "conversation", "response")
    binding = ResultClaimBinding(
        work.work_id, request.request_id, handoff.handoff_id, outcome.output_digest
    )
    index = ProviderResultClaimIndex.create_in_work_store(store)
    index.claim(identity, binding)
    return store, work, outcome, identity, binding, index


def test_claim_and_outcome_link_commit_in_same_work_database(tmp_path):
    store, work, outcome, identity, binding, index = _setup(tmp_path)
    admission = ClaimedOutcomeAdmission(store, index)
    result = admission.admit(
        outcome, port_id="test-port", identity=identity, binding=binding
    )
    assert result.state is RoleRunState.COMPLETED
    assert (
        admission.admit(
            outcome, port_id="test-port", identity=identity, binding=binding
        ).state
        is RoleRunState.COMPLETED
    )
    with closing(sqlite3.connect(store.path)) as db:
        link = db.execute(
            "SELECT result_key,event_id,work_id FROM g2_claimed_outcome_link_v1"
        ).fetchone()
        assert link == (identity.key, outcome.outcome_id, work.work_id)
        assert db.execute(
            "SELECT count(*) FROM g2_work_event_v1 WHERE event_id=?",
            (outcome.outcome_id,),
        ).fetchone() == (1,)


def test_another_provider_identity_cannot_claim_same_outcome(tmp_path):
    store, _, outcome, identity, binding, index = _setup(tmp_path)
    admission = ClaimedOutcomeAdmission(store, index)
    admission.admit(outcome, port_id="test-port", identity=identity, binding=binding)
    other = ProviderResultIdentity(
        "provider", "account", "conversation", "other-response"
    )
    index.claim(other, binding)
    with pytest.raises(ResultAlreadyClaimed):
        admission.admit(outcome, port_id="test-port", identity=other, binding=binding)


def test_gate_blocks_legacy_but_allows_exact_claimed_outcome(tmp_path):
    store, work, outcome, identity, binding, index = _setup(tmp_path)
    admission = ClaimedOutcomeAdmission(store, index)
    install_outcome_write_quarantine(store)
    install_experimental_claim_gate(store)
    install_experimental_claim_gate(store)
    with pytest.raises(sqlite3.IntegrityError, match="CLAIM_REQUIRED"):
        CognitionTransportBridge(store).record_outcome(outcome, port_id="test-port")
    assert not any(
        event.event_id == outcome.outcome_id for event in store.events(work.work_id)
    )
    assert (
        admission.admit(
            outcome, port_id="test-port", identity=identity, binding=binding
        ).state
        is RoleRunState.COMPLETED
    )
    with closing(sqlite3.connect(store.path)) as db:
        row = list(
            db.execute(
                "SELECT * FROM g2_work_event_v1 WHERE event_id=?", (outcome.outcome_id,)
            ).fetchone()
        )
        row[4] = "synthetic.other"
        db.execute("PRAGMA recursive_triggers=OFF")
        with pytest.raises(sqlite3.IntegrityError, match="CLAIM_REQUIRED"):
            db.execute(
                "INSERT OR REPLACE INTO g2_work_event_v1 VALUES (?,?,?,?,?,?,?,?)", row
            )
    assert (
        admission.admit(
            outcome, port_id="test-port", identity=identity, binding=binding
        ).state
        is RoleRunState.COMPLETED
    )


def test_existing_legacy_connection_cannot_bypass_new_gate(tmp_path):
    store, _, outcome, _, _, index = _setup(tmp_path)
    ClaimedOutcomeAdmission(store, index)
    event = outcome.to_workflow_candidate().event
    with closing(sqlite3.connect(store.path, isolation_level=None)) as legacy:
        legacy.execute("SELECT count(*) FROM g2_work_event_v1").fetchone()
        install_outcome_write_quarantine(store)
        install_experimental_claim_gate(store)
        with pytest.raises(sqlite3.IntegrityError, match="CLAIM_REQUIRED"):
            legacy.execute(
                "INSERT INTO g2_work_event_v1 VALUES (?,?,?,?,?,?,?,?)",
                (
                    event.event_id,
                    event.work_id,
                    event.sequence,
                    event.created_at,
                    event.kind,
                    json.dumps(
                        event.to_dict()["payload"],
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                    event.previous_event_digest,
                    event.event_digest,
                ),
            )


@pytest.mark.parametrize("kind", ["role.failed", "role.outcome-unknown"])
def test_gate_fails_closed_for_outcomes_without_claimed_writer(tmp_path, kind):
    store, _, outcome, _, _, index = _setup(tmp_path)
    ClaimedOutcomeAdmission(store, index)
    install_outcome_write_quarantine(store)
    install_experimental_claim_gate(store)
    event = outcome.to_workflow_candidate().event
    with (
        closing(sqlite3.connect(store.path)) as db,
        pytest.raises(sqlite3.IntegrityError, match="CLAIM_REQUIRED"),
    ):
        db.execute(
            "INSERT INTO g2_work_event_v1 VALUES (?,?,?,?,?,?,?,?)",
            (
                event.event_id,
                event.work_id,
                event.sequence,
                event.created_at,
                kind,
                json.dumps(
                    event.to_dict()["payload"],
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                event.previous_event_digest,
                event.event_digest,
            ),
        )


def test_gate_failed_migration_preserves_quarantine(tmp_path):
    store, work, outcome, _, _, index = _setup(tmp_path)
    ClaimedOutcomeAdmission(store, index)
    install_outcome_write_quarantine(store)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("DROP TRIGGER claimed_link_no_delete")
    with pytest.raises(ValueError, match="link schema"):
        install_experimental_claim_gate(store)
    assert outcome_write_quarantine_installed(store)
    with pytest.raises(sqlite3.IntegrityError, match="QUARANTINED"):
        CognitionTransportBridge(store).record_outcome(outcome, port_id="test-port")
    assert not any(
        event.event_id == outcome.outcome_id for event in store.events(work.work_id)
    )


def test_gate_migration_error_after_trigger_drop_rolls_back(tmp_path, monkeypatch):
    store, _, _, _, _, index = _setup(tmp_path)
    ClaimedOutcomeAdmission(store, index)
    install_outcome_write_quarantine(store)
    original = store._connect

    def fail_create():
        db = original()

        def authorizer(action, name, _arg2, _db_name, _source):
            if (
                action == sqlite3.SQLITE_CREATE_TRIGGER
                and name == "g2_quarantine_outcome_insert"
            ):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        db.set_authorizer(authorizer)
        return db

    monkeypatch.setattr(store, "_connect", fail_create)
    with pytest.raises(sqlite3.DatabaseError):
        install_experimental_claim_gate(store)
    monkeypatch.setattr(store, "_connect", original)
    assert outcome_write_quarantine_installed(store)
    with closing(sqlite3.connect(store.path)) as db:
        assert (
            db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='g2_experimental_claim_gate_v1'"
            ).fetchone()
            is None
        )


def test_gate_changed_fence_blocks_claimed_admission(tmp_path):
    store, work, outcome, identity, binding, index = _setup(tmp_path)
    admission = ClaimedOutcomeAdmission(store, index)
    install_outcome_write_quarantine(store)
    install_experimental_claim_gate(store)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("DROP TRIGGER g2_quarantine_outcome_delete")
    with pytest.raises(ValueError, match="claim gate"):
        admission.admit(
            outcome, port_id="test-port", identity=identity, binding=binding
        )
    assert not any(
        event.event_id == outcome.outcome_id for event in store.events(work.work_id)
    )


def test_event_rejection_rolls_back_link_but_keeps_sticky_claim(tmp_path):
    store, work, outcome, identity, binding, index = _setup(tmp_path)
    admission = ClaimedOutcomeAdmission(store, index)
    install_outcome_write_quarantine(store)
    with pytest.raises(sqlite3.IntegrityError, match="QUARANTINED"):
        admission.admit(
            outcome, port_id="test-port", identity=identity, binding=binding
        )
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute(
            "SELECT count(*) FROM g2_claimed_outcome_link_v1"
        ).fetchone() == (0,)
        assert db.execute(
            "SELECT count(*) FROM provider_result_claim_v1"
        ).fetchone() == (1,)
        assert db.execute(
            "SELECT count(*) FROM g2_work_event_v1 WHERE event_id=?",
            (outcome.outcome_id,),
        ).fetchone() == (0,)
    assert not any(
        event.event_id == outcome.outcome_id for event in store.events(work.work_id)
    )


def test_link_without_event_cannot_commit_with_foreign_keys_enabled(tmp_path):
    store, work, outcome, identity, _, index = _setup(tmp_path)
    ClaimedOutcomeAdmission(store, index)
    with closing(store._connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO g2_claimed_outcome_link_v1 VALUES (?,?,?,?)",
            (identity.key, outcome.outcome_id, "synthetic-digest", work.work_id),
        )
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            db.commit()
        db.rollback()
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute(
            "SELECT count(*) FROM g2_claimed_outcome_link_v1"
        ).fetchone() == (0,)


def test_work_movement_refuses_claimed_outcome_and_keeps_claim(tmp_path):
    store, work, outcome, identity, binding, index = _setup(tmp_path)
    admission = ClaimedOutcomeAdmission(store, index)
    snapshot = store.snapshot(work.work_id)
    event = WorkEvent.create(
        work_id=work.work_id,
        sequence=snapshot.revision + 1,
        kind="synthetic.changed",
        payload={},
        previous_event_digest=snapshot.last_event_digest,
    )
    store.append(work.work_id, expected_revision=snapshot.revision, event=event)
    with pytest.raises(WorkConcurrencyError):
        admission.admit(
            outcome, port_id="test-port", identity=identity, binding=binding
        )
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute(
            "SELECT count(*) FROM g2_claimed_outcome_link_v1"
        ).fetchone() == (0,)
        assert db.execute(
            "SELECT count(*) FROM provider_result_claim_v1"
        ).fetchone() == (1,)


def test_changed_or_missing_fence_refuses_before_work_event(tmp_path):
    store, work, outcome, identity, binding, index = _setup(tmp_path)
    admission = ClaimedOutcomeAdmission(store, index)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("DROP TRIGGER claimed_link_no_delete")
    with pytest.raises(ValueError, match="link schema"):
        admission.admit(
            outcome, port_id="test-port", identity=identity, binding=binding
        )
    assert not any(
        event.event_id == outcome.outcome_id for event in store.events(work.work_id)
    )


def test_concurrent_exact_admission_creates_one_work_event(tmp_path):
    store, work, outcome, identity, binding, index = _setup(tmp_path)
    admission = ClaimedOutcomeAdmission(store, index)
    barrier = threading.Barrier(2)
    results, errors = [], []

    def run():
        try:
            barrier.wait(timeout=5)
            results.append(
                admission.admit(
                    outcome, port_id="test-port", identity=identity, binding=binding
                ).state
            )
        except Exception as exc:  # noqa: BLE001 - collect thread failures
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert all(not thread.is_alive() for thread in threads)
    assert results and all(result is RoleRunState.COMPLETED for result in results)
    assert all(isinstance(error, WorkConcurrencyError) for error in errors)
    assert len(results) + len(errors) == 2
    assert (
        admission.admit(
            outcome, port_id="test-port", identity=identity, binding=binding
        ).state
        is RoleRunState.COMPLETED
    )
    assert (
        sum(
            event.event_id == outcome.outcome_id for event in store.events(work.work_id)
        )
        == 1
    )


@pytest.mark.parametrize("gate_enabled", [False, True])
def test_process_exit_during_event_append_rolls_back_link(tmp_path, gate_enabled):
    store, _, outcome, identity, binding, index = _setup(tmp_path)
    ClaimedOutcomeAdmission(store, index)
    if gate_enabled:
        install_outcome_write_quarantine(store)
        install_experimental_claim_gate(store)
    data_path = tmp_path / "synthetic-outcome.json"
    data_path.write_text(json.dumps(outcome.to_dict()), encoding="utf-8")
    script = """
import json,os,sys
from pathlib import Path
from codexia_manual_agent.reconciliation.claimed_outcome import ClaimedOutcomeAdmission
from codexia_manual_agent.reconciliation.provider_claim_index import ProviderResultClaimIndex,ProviderResultIdentity,ResultClaimBinding
from codexia_manual_agent.role_core import CognitionOutcome
from codexia_manual_agent.work_core import SqliteWorkStore
store=SqliteWorkStore(sys.argv[1]); index=ProviderResultClaimIndex(sys.argv[1])
outcome=CognitionOutcome.from_dict(json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')))
original=store._snapshot_in_connection
def stop_after_insert(db, work_id):
 if db.execute('SELECT 1 FROM g2_work_event_v1 WHERE event_id=?',(outcome.outcome_id,)).fetchone(): os._exit(97)
 return original(db,work_id)
store._snapshot_in_connection=stop_after_insert
identity=ProviderResultIdentity('provider','account','conversation','response')
binding=ResultClaimBinding(outcome.work_id,outcome.request_id,sys.argv[3],outcome.output_digest)
ClaimedOutcomeAdmission(store,index).admit(outcome,port_id='test-port',identity=identity,binding=binding)
"""
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            script,
            str(store.path),
            str(data_path),
            binding.handoff_id,
        ],
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 97
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute(
            "SELECT count(*) FROM g2_claimed_outcome_link_v1"
        ).fetchone() == (0,)
        assert db.execute(
            "SELECT count(*) FROM provider_result_claim_v1"
        ).fetchone() == (1,)
        assert db.execute(
            "SELECT count(*) FROM g2_work_event_v1 WHERE event_id=?",
            (outcome.outcome_id,),
        ).fetchone() == (0,)
    assert (
        ClaimedOutcomeAdmission(store, index)
        .admit(outcome, port_id="test-port", identity=identity, binding=binding)
        .state
        is RoleRunState.COMPLETED
    )

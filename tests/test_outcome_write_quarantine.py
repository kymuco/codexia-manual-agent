from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing

import pytest
from test_g2_13_cognition_handoff_boundary import _requested

from codexia_manual_agent.reconciliation.outcome_write_quarantine import (
    install_outcome_write_quarantine,
    outcome_write_quarantine_installed,
)
from codexia_manual_agent.role_core import (
    CognitionOutcome,
    CognitionTransportBridge,
    RoleRunState,
)
from codexia_manual_agent.work_core import SqliteWorkStore, WorkEvent


class PendingPort:
    port_id = "synthetic-port"

    def __init__(self):
        self.calls = 0

    def complete(self, _request):
        self.calls += 1


def _pending(store):
    work, _, _, request = _requested(store)
    port = PendingPort()
    CognitionTransportBridge(store).dispatch_once(request, port)
    return work, request, port


@pytest.mark.parametrize("kind", ["succeeded", "failed", "unknown"])
def test_quarantine_blocks_legacy_callbacks_without_replay(tmp_path, kind):
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, request, port = _pending(store)
    assert not outcome_write_quarantine_installed(store)
    if kind == "succeeded":
        outcome = CognitionOutcome.succeeded(request, output_text="synthetic")
    elif kind == "failed":
        outcome = CognitionOutcome.failed(request, error="synthetic")
    else:
        outcome = CognitionOutcome.unknown(request, detail="synthetic")
    install_outcome_write_quarantine(store)
    assert outcome_write_quarantine_installed(store)
    with pytest.raises(sqlite3.IntegrityError, match="ROLE_OUTCOME_QUARANTINED"):
        CognitionTransportBridge(store).record_outcome(outcome, port_id=port.port_id)
    assert not any(
        event.event_id == outcome.outcome_id for event in store.events(work.work_id)
    )
    assert (
        CognitionTransportBridge(store).dispatch_once(request, port).state
        is RoleRunState.REQUESTED
    )
    assert port.calls == 1


def test_quarantine_cannot_be_silently_repaired_after_fence_loss(tmp_path):
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    install_outcome_write_quarantine(store)
    install_outcome_write_quarantine(store)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("DROP TRIGGER g2_quarantine_outcome_delete")
    with pytest.raises(ValueError, match="fence"):
        outcome_write_quarantine_installed(store)
    with pytest.raises(ValueError, match="fence"):
        install_outcome_write_quarantine(store)


def test_quarantine_still_allows_unrelated_work_events(tmp_path):
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, _ = _pending(store)
    install_outcome_write_quarantine(store)
    snapshot = store.snapshot(work.work_id)
    event = WorkEvent.create(
        work_id=work.work_id,
        sequence=snapshot.revision + 1,
        kind="synthetic.other",
        payload={"value": "synthetic"},
        previous_event_digest=snapshot.last_event_digest,
    )
    assert (
        store.append(
            work.work_id, expected_revision=snapshot.revision, event=event
        ).revision
        == snapshot.revision + 1
    )


def test_quarantine_blocks_replace_and_mutation_of_existing_outcome(tmp_path):
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, request, port = _pending(store)
    outcome = CognitionOutcome.succeeded(request, output_text="synthetic")
    CognitionTransportBridge(store).record_outcome(outcome, port_id=port.port_id)
    install_outcome_write_quarantine(store)
    snapshot = store.snapshot(work.work_id)
    other_event = WorkEvent.create(
        work_id=work.work_id,
        sequence=snapshot.revision + 1,
        kind="synthetic.other",
        payload={},
        previous_event_digest=snapshot.last_event_digest,
    )
    store.append(work.work_id, expected_revision=snapshot.revision, event=other_event)
    with closing(sqlite3.connect(store.path)) as db:
        row = db.execute(
            "SELECT * FROM g2_work_event_v1 WHERE event_id=?", (outcome.outcome_id,)
        ).fetchone()
        with pytest.raises(sqlite3.IntegrityError, match="QUARANTINED"):
            db.execute(
                "UPDATE g2_work_event_v1 SET kind='other' WHERE event_id=?",
                (outcome.outcome_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="QUARANTINED"):
            db.execute(
                "DELETE FROM g2_work_event_v1 WHERE event_id=?", (outcome.outcome_id,)
            )
        replacement = list(row)
        replacement[4] = "other"
        db.execute("PRAGMA recursive_triggers=OFF")
        with pytest.raises(sqlite3.IntegrityError, match="QUARANTINED"):
            db.execute(
                "INSERT OR REPLACE INTO g2_work_event_v1 VALUES (?,?,?,?,?,?,?,?)",
                replacement,
            )
        with pytest.raises(sqlite3.IntegrityError, match="QUARANTINED"):
            db.execute(
                "UPDATE OR REPLACE g2_work_event_v1 SET event_id=? WHERE event_id=?",
                (outcome.outcome_id, other_event.event_id),
            )


def test_install_waits_for_inflight_legacy_transaction(tmp_path):
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, request, _ = _pending(store)
    outcome = CognitionOutcome.succeeded(request, output_text="synthetic")
    bound = outcome.bind_to_snapshot(store.snapshot(work.work_id))
    event = bound.to_workflow_candidate().event
    started, finished = threading.Event(), threading.Event()
    errors = []

    def install():
        started.set()
        try:
            install_outcome_write_quarantine(store)
        except Exception as exc:  # noqa: BLE001 - collect worker-thread failure
            errors.append(exc)
        finally:
            finished.set()

    with closing(sqlite3.connect(store.path, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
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
                    allow_nan=False,
                ),
                event.previous_event_digest,
                event.event_digest,
            ),
        )
        thread = threading.Thread(target=install)
        thread.start()
        assert started.wait(2)
        assert not finished.wait(0.2)
        db.commit()
    thread.join(10)
    assert not thread.is_alive() and not errors
    assert outcome_write_quarantine_installed(store)
    assert any(item.event_id == event.event_id for item in store.events(work.work_id))

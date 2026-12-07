from __future__ import annotations

import hashlib
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from dataclasses import replace

import pytest

from codexia_manual_agent.reconciliation.provider_claim_index import (
    ClaimResult,
    ProviderResultClaimIndex,
    ProviderResultIdentity,
    ResultAlreadyClaimed,
    ResultClaimBinding,
)


def identity(**changes):
    base = ProviderResultIdentity("provider", "account", "conversation", "answer")
    return replace(base, **changes)


def binding(**changes):
    base = ResultClaimBinding(
        "work", "request", "handoff", hashlib.sha256(b"synthetic").hexdigest()
    )
    return replace(base, **changes)


def test_claim_is_sticky_and_idempotent_after_restart(tmp_path):
    path = tmp_path / "index.sqlite"
    index = ProviderResultClaimIndex(path)
    assert index.claim(identity(), binding()) is ClaimResult.CREATED
    assert (
        ProviderResultClaimIndex(path).claim(identity(), binding())
        is ClaimResult.EXISTING
    )
    with pytest.raises(ResultAlreadyClaimed):
        index.claim(identity(), binding(work_id="different-work"))
    with pytest.raises(ResultAlreadyClaimed):
        index.claim(
            identity(), binding(response_digest=hashlib.sha256(b"changed").hexdigest())
        )


@pytest.mark.parametrize(
    "field", ["provider", "account_namespace", "execution_namespace", "response_id"]
)
def test_provider_identity_parts_are_required_and_scoped(tmp_path, field):
    index = ProviderResultClaimIndex(tmp_path / "index.sqlite")
    with pytest.raises(ValueError):
        identity(**{field: ""})
    assert index.claim(identity(), binding()) is ClaimResult.CREATED
    assert (
        index.claim(identity(**{field: "different"}), binding()) is ClaimResult.CREATED
    )


def test_separate_callers_race_for_same_result(tmp_path):
    path = tmp_path / "index.sqlite"
    ProviderResultClaimIndex(path)
    barrier = threading.Barrier(2)
    results, errors = [], []

    def run(work):
        try:
            index = ProviderResultClaimIndex(path)
            barrier.wait(timeout=5)
            try:
                index.claim(identity(), binding(work_id=work))
                results.append("created")
            except ResultAlreadyClaimed:
                results.append("conflict")
        except Exception as exc:  # noqa: BLE001 - collect thread failure
            errors.append(exc)

    threads = [
        threading.Thread(target=run, args=(name,)) for name in ("work-a", "work-b")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(12)
    assert all(not thread.is_alive() for thread in threads)
    assert not errors and sorted(results) == ["conflict", "created"]


def test_distinct_claim_databases_do_not_provide_global_uniqueness(tmp_path):
    first = ProviderResultClaimIndex(tmp_path / "first.sqlite")
    second = ProviderResultClaimIndex(tmp_path / "second.sqlite")
    assert first.claim(identity(), binding(work_id="work-a")) is ClaimResult.CREATED
    assert second.claim(identity(), binding(work_id="work-b")) is ClaimResult.CREATED


def test_claim_database_does_not_share_work_store_transaction(tmp_path):
    work_path = tmp_path / "work.sqlite"
    with closing(sqlite3.connect(work_path)) as db, db:
        db.execute("CREATE TABLE work_outcomes (work_id TEXT)")
    index = ProviderResultClaimIndex(tmp_path / "claims.sqlite")
    with closing(sqlite3.connect(work_path, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO work_outcomes VALUES ('work')")
        assert index.claim(identity(), binding()) is ClaimResult.CREATED
        db.rollback()
    with closing(sqlite3.connect(work_path)) as db:
        assert db.execute("SELECT count(*) FROM work_outcomes").fetchone() == (0,)
    assert index.claim(identity(), binding()) is ClaimResult.EXISTING


def test_work_store_claim_uses_same_write_transaction(tmp_path):
    from codexia_manual_agent.work_core import SqliteWorkStore

    store = SqliteWorkStore(tmp_path / "work.sqlite")
    index = ProviderResultClaimIndex.create_in_work_store(store)
    assert index.claim(identity(), binding()) is ClaimResult.CREATED
    with closing(sqlite3.connect(store.path, isolation_level=None, timeout=0.1)) as db:
        with pytest.raises(ValueError, match="transaction"):
            index.require_existing_in_work_transaction(db, identity(), binding())
        db.execute("BEGIN")
        index.require_existing_in_work_transaction(db, identity(), binding())
        with (
            closing(
                sqlite3.connect(store.path, isolation_level=None, timeout=0.1)
            ) as other,
            pytest.raises(sqlite3.OperationalError, match="locked"),
        ):
            other.execute("BEGIN IMMEDIATE")
        db.rollback()
    assert index.claim(identity(), binding()) is ClaimResult.EXISTING
    assert (
        ProviderResultClaimIndex.create_in_work_store(store).claim(
            identity(), binding()
        )
        is ClaimResult.EXISTING
    )
    with closing(store._connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        index.require_existing_in_work_transaction(db, identity(), binding())
        db.rollback()


def test_work_transaction_rejects_other_database_and_mismatched_claim(tmp_path):
    from codexia_manual_agent.work_core import SqliteWorkStore

    first = SqliteWorkStore(tmp_path / "first.sqlite")
    second = SqliteWorkStore(tmp_path / "second.sqlite")
    index = ProviderResultClaimIndex.create_in_work_store(first)
    index.claim(identity(), binding())
    with closing(sqlite3.connect(second.path, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        with pytest.raises(ValueError, match="same database"):
            index.require_existing_in_work_transaction(db, identity(), binding())
        db.rollback()
    with closing(sqlite3.connect(first.path, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        with pytest.raises(ResultAlreadyClaimed):
            index.require_existing_in_work_transaction(
                db, identity(), binding(work_id="other")
            )
        db.rollback()


def test_work_store_partial_claim_schema_is_never_repaired(tmp_path):
    from codexia_manual_agent.work_core import SqliteWorkStore

    store = SqliteWorkStore(tmp_path / "work.sqlite")
    ProviderResultClaimIndex.create_in_work_store(store)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("DROP TRIGGER claim_no_delete")
    with pytest.raises(ValueError, match="claim index"):
        ProviderResultClaimIndex.create_in_work_store(store)


def test_colocated_index_does_not_fence_legacy_work_outcome(tmp_path):
    from test_g2_13_cognition_handoff_boundary import _requested

    from codexia_manual_agent.role_core import (
        CognitionOutcome,
        CognitionTransportBridge,
        RoleRunState,
    )
    from codexia_manual_agent.work_core import SqliteWorkStore

    class PendingPort:
        port_id = "test-port"

        def complete(self, _request):
            return None

    store = SqliteWorkStore(tmp_path / "work.sqlite")
    _, _, _, request = _requested(store)
    bridge = CognitionTransportBridge(store)
    bridge.dispatch_once(request, PendingPort())
    ProviderResultClaimIndex.create_in_work_store(store)
    result = bridge.record_outcome(
        CognitionOutcome.succeeded(request, output_text="synthetic"),
        port_id="test-port",
    )
    assert result.state is RoleRunState.COMPLETED
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute(
            "SELECT count(*) FROM provider_result_claim_v1"
        ).fetchone() == (0,)


def test_committed_claim_survives_abrupt_process_exit(tmp_path):
    path = tmp_path / "index.sqlite"
    script = """
import hashlib,os,sys
from codexia_manual_agent.reconciliation.provider_claim_index import ProviderResultClaimIndex,ProviderResultIdentity,ResultClaimBinding
ProviderResultClaimIndex(sys.argv[1]).claim(ProviderResultIdentity("provider","account","conversation","answer"),ResultClaimBinding("work","request","handoff",hashlib.sha256(b"synthetic").hexdigest()))
os._exit(0)
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", script, str(path)],
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0
    index = ProviderResultClaimIndex(path)
    assert index.claim(identity(), binding()) is ClaimResult.EXISTING
    with pytest.raises(ResultAlreadyClaimed):
        index.claim(identity(), binding(handoff_id="different"))


def test_unrelated_existing_database_is_not_modified(tmp_path):
    path = tmp_path / "unrelated.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE unrelated (value TEXT)")
        db.execute("INSERT INTO unrelated VALUES ('preserve')")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="claim index"):
        ProviderResultClaimIndex(path)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_claims_cannot_be_updated_or_deleted_through_sql(tmp_path):
    path = tmp_path / "index.sqlite"
    ProviderResultClaimIndex(path).claim(identity(), binding())
    with closing(sqlite3.connect(path)) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE provider_result_claim_v1 SET work_id='other'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM provider_result_claim_v1")


def test_replace_cannot_rebind_even_without_recursive_triggers(tmp_path):
    path = tmp_path / "index.sqlite"
    index = ProviderResultClaimIndex(path)
    index.claim(identity(), binding())
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA recursive_triggers=OFF")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT OR REPLACE INTO provider_result_claim_v1 VALUES (?,?,?,?,?)",
                (identity().key, "other", "request", "handoff", "0" * 64),
            )
    assert index.claim(identity(), binding()) is ClaimResult.EXISTING


def test_verified_legacy_index_is_upgraded_without_losing_claims(tmp_path):
    path = tmp_path / "index.sqlite"
    index = ProviderResultClaimIndex(path)
    index.claim(identity(), binding())
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TRIGGER claim_no_replace")
        db.execute(
            "UPDATE claim_index_meta SET marker='codexia-provider-result-claim-v1'"
        )
    upgraded = ProviderResultClaimIndex(path)
    assert upgraded.claim(identity(), binding()) is ClaimResult.EXISTING
    with closing(sqlite3.connect(path)) as db, pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT OR REPLACE INTO provider_result_claim_v1 VALUES (?,?,?,?,?)",
            (identity().key, "other", "request", "handoff", "0" * 64),
        )


def test_missing_replace_fence_is_not_repaired_as_a_legacy_index(tmp_path):
    path = tmp_path / "index.sqlite"
    ProviderResultClaimIndex(path).claim(identity(), binding())
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TRIGGER claim_no_replace")
    with pytest.raises(ValueError, match="claim index"):
        ProviderResultClaimIndex(path)


def test_repr_and_database_do_not_contain_raw_provider_identity(tmp_path):
    path = tmp_path / "index.sqlite"
    candidate = identity(response_id="synthetic-private-response-id")
    ProviderResultClaimIndex(path).claim(candidate, binding())
    assert "synthetic-private-response-id" not in repr(candidate)
    assert b"synthetic-private-response-id" not in path.read_bytes()


def test_schema_fence_loss_refuses_new_claim(tmp_path):
    path = tmp_path / "index.sqlite"
    index = ProviderResultClaimIndex(path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TRIGGER claim_no_delete")
    with pytest.raises(ValueError, match="claim index"):
        index.claim(identity(), binding())


def test_missing_index_is_not_silently_recreated(tmp_path):
    path = tmp_path / "index.sqlite"
    index = ProviderResultClaimIndex(path)
    path.unlink()
    with pytest.raises(sqlite3.OperationalError):
        index.claim(identity(), binding())
    assert not path.exists()


def test_interrupted_uncommitted_claim_rolls_back(tmp_path):
    path = tmp_path / "index.sqlite"
    ProviderResultClaimIndex(path)
    key = identity().key
    script = """
import os,sqlite3,sys
db=sqlite3.connect(sys.argv[1],isolation_level=None)
db.execute("BEGIN IMMEDIATE")
db.execute("INSERT INTO provider_result_claim_v1 VALUES (?,?,?,?,?)",(sys.argv[2],"work","request","handoff","0"*64))
os._exit(0)
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", script, str(path), key],
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0
    assert (
        ProviderResultClaimIndex(path).claim(identity(), binding())
        is ClaimResult.CREATED
    )


def test_replaced_trigger_is_not_accepted_as_valid_fence(tmp_path):
    path = tmp_path / "index.sqlite"
    index = ProviderResultClaimIndex(path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TRIGGER claim_no_delete")
        db.execute(
            "CREATE TRIGGER claim_no_delete BEFORE DELETE ON provider_result_claim_v1 BEGIN SELECT 1; END"
        )
    with pytest.raises(ValueError, match="claim index"):
        index.claim(identity(), binding())

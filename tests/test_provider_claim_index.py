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

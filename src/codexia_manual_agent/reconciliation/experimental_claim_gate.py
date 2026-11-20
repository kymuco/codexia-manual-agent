"""Explicit experimental claimed-writer fence; NOT a recovery authority.

Do not install on an active WorkStore. Provider identity and historical
coverage are not established, and normal callbacks remain incompatible.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing

from codexia_manual_agent.reconciliation.claimed_outcome import _require_link_schema
from codexia_manual_agent.reconciliation.outcome_write_quarantine import (
    _KINDS,
)
from codexia_manual_agent.reconciliation.outcome_write_quarantine import (
    _MARKER as _QUARANTINE_MARKER,
)
from codexia_manual_agent.reconciliation.outcome_write_quarantine import (
    _TRIGGERS as _QUARANTINE_TRIGGERS,
)
from codexia_manual_agent.reconciliation.outcome_write_quarantine import (
    _validate as _require_quarantine,
)
from codexia_manual_agent.reconciliation.provider_claim_index import (
    ProviderResultClaimIndex,
)
from codexia_manual_agent.work_core import SqliteWorkStore

_GATE_MARKER = "codexia-experimental-claim-gate-v1"
_INSERT_TRIGGER = f"""CREATE TRIGGER g2_quarantine_outcome_insert
    BEFORE INSERT ON g2_work_event_v1
    WHEN EXISTS (
        SELECT 1 FROM g2_work_event_v1 old
        WHERE old.kind IN ({_KINDS}) AND
            (old.event_id=NEW.event_id OR (old.work_id=NEW.work_id AND old.sequence=NEW.sequence))
    ) OR (NEW.kind IN ({_KINDS}) AND NOT (
        NEW.kind='role.completed' AND EXISTS (
            SELECT 1 FROM g2_claimed_outcome_link_v1 l
            JOIN provider_result_claim_v1 c ON c.result_key=l.result_key
            WHERE l.event_id=NEW.event_id AND l.event_digest=NEW.event_digest
              AND l.work_id=NEW.work_id AND c.work_id=NEW.work_id
        )
    ))
    BEGIN SELECT RAISE(ABORT, 'ROLE_OUTCOME_CLAIM_REQUIRED'); END"""


def _require_gate(db):
    try:
        gate_columns = tuple(
            (row[1], row[2].upper(), row[5])
            for row in db.execute("PRAGMA table_info(g2_experimental_claim_gate_v1)")
        )
        quarantine_columns = tuple(
            (row[1], row[2].upper(), row[5])
            for row in db.execute("PRAGMA table_info(g2_outcome_quarantine_v1)")
        )
        quarantine = [
            tuple(row)
            for row in db.execute("SELECT marker FROM g2_outcome_quarantine_v1")
        ]
        markers = [
            tuple(row)
            for row in db.execute("SELECT marker FROM g2_experimental_claim_gate_v1")
        ]
        triggers = {
            row[0]: " ".join((row[1] or "").split())
            for row in db.execute(
                "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name='g2_work_event_v1'"
            )
        }
        ProviderResultClaimIndex._require_schema(db)
        _require_link_schema(db)
    except sqlite3.Error as exc:
        raise ValueError("experimental claim gate schema missing") from exc
    if (
        gate_columns != (("marker", "TEXT", 1),)
        or quarantine_columns != (("marker", "TEXT", 1),)
        or quarantine != [(_QUARANTINE_MARKER,)]
        or markers != [(_GATE_MARKER,)]
        or triggers.get("g2_quarantine_outcome_insert")
        != " ".join(_INSERT_TRIGGER.split())
        or any(
            triggers.get(name) != " ".join(_QUARANTINE_TRIGGERS[name].split())
            for name in ("g2_quarantine_outcome_update", "g2_quarantine_outcome_delete")
        )
    ):
        raise ValueError("experimental claim gate is missing or changed")


def install_experimental_claim_gate(store: SqliteWorkStore) -> None:
    """Replace quarantine with a claimed-writer fence; never enables recovery.

    This blocks all legacy callbacks and all failed/unknown outcomes. Only use
    on disposable databases until identity, legacy migration and coverage are
    established. No production caller installs it automatically.
    """
    if type(store) is not SqliteWorkStore:
        raise TypeError("requires exact SQLite WorkStore")
    with closing(store._connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            existing = db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='g2_experimental_claim_gate_v1'"
            ).fetchone()
            if existing:
                _require_gate(db)
            else:
                _require_quarantine(db)
                ProviderResultClaimIndex._require_schema(db)
                _require_link_schema(db)
                db.execute(
                    "CREATE TABLE g2_experimental_claim_gate_v1 (marker TEXT PRIMARY KEY)"
                )
                db.execute(
                    "INSERT INTO g2_experimental_claim_gate_v1 VALUES (?)",
                    (_GATE_MARKER,),
                )
                db.execute("DROP TRIGGER g2_quarantine_outcome_insert")
                db.execute(_INSERT_TRIGGER)
                _require_gate(db)
            db.commit()
        except BaseException:
            db.rollback()
            raise

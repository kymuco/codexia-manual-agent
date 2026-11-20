"""Explicit SQLite quarantine for legacy Role outcome writes.

This is a maintenance primitive, NOT an activation or recovery API. Installing
it stops *all* Role outcome writes, including the current live path. Do not
install on an active WorkStore: no compatible claimed writer exists yet.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing

from codexia_manual_agent.work_core import SqliteWorkStore

_MARKER = "codexia-outcome-write-quarantine-v1"
_KINDS = "'role.completed', 'role.failed', 'role.outcome-unknown'"
_TRIGGERS = {
    "g2_quarantine_outcome_insert": f"""CREATE TRIGGER g2_quarantine_outcome_insert
        BEFORE INSERT ON g2_work_event_v1
        WHEN NEW.kind IN ({_KINDS}) OR EXISTS (
            SELECT 1 FROM g2_work_event_v1 old
            WHERE old.kind IN ({_KINDS}) AND
                (old.event_id = NEW.event_id OR
                 (old.work_id = NEW.work_id AND old.sequence = NEW.sequence))
        )
        BEGIN SELECT RAISE(ABORT, 'ROLE_OUTCOME_QUARANTINED'); END""",
    "g2_quarantine_outcome_update": f"""CREATE TRIGGER g2_quarantine_outcome_update
        BEFORE UPDATE ON g2_work_event_v1
        WHEN OLD.kind IN ({_KINDS}) OR NEW.kind IN ({_KINDS}) OR EXISTS (
            SELECT 1 FROM g2_work_event_v1 existing
            WHERE existing.kind IN ({_KINDS}) AND
                (existing.event_id = NEW.event_id OR
                 (existing.work_id = NEW.work_id AND existing.sequence = NEW.sequence))
        )
        BEGIN SELECT RAISE(ABORT, 'ROLE_OUTCOME_QUARANTINED'); END""",
    "g2_quarantine_outcome_delete": f"""CREATE TRIGGER g2_quarantine_outcome_delete
        BEFORE DELETE ON g2_work_event_v1
        WHEN OLD.kind IN ({_KINDS})
        BEGIN SELECT RAISE(ABORT, 'ROLE_OUTCOME_QUARANTINED'); END""",
}


def _validate(db) -> None:
    columns = tuple(
        (row[1], row[2].upper(), row[5])
        for row in db.execute("PRAGMA table_info(g2_outcome_quarantine_v1)")
    )
    try:
        markers = [
            tuple(row)
            for row in db.execute("SELECT marker FROM g2_outcome_quarantine_v1")
        ]
    except sqlite3.Error as exc:
        raise ValueError("outcome quarantine schema missing") from exc
    triggers = {
        row[0]: " ".join((row[1] or "").split())
        for row in db.execute(
            "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name='g2_work_event_v1'"
        )
    }
    if (
        columns != (("marker", "TEXT", 1),)
        or markers != [(_MARKER,)]
        or any(
            triggers.get(name) != " ".join(sql.split())
            for name, sql in _TRIGGERS.items()
        )
    ):
        raise ValueError("outcome quarantine fence is missing or changed")


def install_outcome_write_quarantine(store: SqliteWorkStore) -> None:
    """Permanently block current Role outcome writers until a future migration.

    Explicitly changes the supplied database and serializes with existing SQLite
    writers. There is intentionally no release or recovery-enablement API.
    Installing this fence while a real workflow is active blocks its outcomes.
    """
    if type(store) is not SqliteWorkStore:
        raise TypeError("requires exact SQLite WorkStore")
    with closing(store._connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            names = ("g2_outcome_quarantine_v1", *_TRIGGERS)
            placeholders = ",".join("?" for _ in names)
            existing = db.execute(
                f"SELECT name FROM sqlite_master WHERE name IN ({placeholders})", names
            ).fetchall()
            if existing:
                _validate(db)
            else:
                db.execute(
                    "CREATE TABLE g2_outcome_quarantine_v1 (marker TEXT PRIMARY KEY)"
                )
                db.execute(
                    "INSERT INTO g2_outcome_quarantine_v1 VALUES (?)", (_MARKER,)
                )
                for sql in _TRIGGERS.values():
                    db.execute(sql)
                _validate(db)
            db.commit()
        except BaseException:
            db.rollback()
            raise


def outcome_write_quarantine_installed(store: SqliteWorkStore) -> bool:
    """Read status; partial damage fails closed, complete removal is unknowable.

    False does not prove a quarantine was never installed or later removed.
    """
    if type(store) is not SqliteWorkStore:
        raise TypeError("requires exact SQLite WorkStore")
    with closing(store._connect()) as db:
        db.execute("BEGIN")
        names = ("g2_outcome_quarantine_v1", *_TRIGGERS)
        placeholders = ",".join("?" for _ in names)
        existing = db.execute(
            f"SELECT name FROM sqlite_master WHERE name IN ({placeholders})", names
        ).fetchall()
        if not existing:
            return False
        _validate(db)
        return True

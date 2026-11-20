"""Opt-in WorkStore-local claimed outcome boundary; not recovery authority.

Legacy writers, source identity and historical coverage remain unfenced. Do not
use this primitive to enable automatic recovery or to bypass a quarantine.
"""

from __future__ import annotations

import hmac
import sqlite3
from contextlib import closing

from codexia_manual_agent.reconciliation.provider_claim_index import (
    ProviderResultClaimIndex,
    ProviderResultIdentity,
    ResultAlreadyClaimed,
    ResultClaimBinding,
)
from codexia_manual_agent.role_core import (
    CognitionOutcome,
    CognitionOutcomeStatus,
    RoleAdmission,
    project_cognition_handoff,
)
from codexia_manual_agent.work_core import SqliteWorkStore

_LINK_TABLE = """CREATE TABLE g2_claimed_outcome_link_v1 (
    result_key TEXT PRIMARY KEY, event_id TEXT NOT NULL UNIQUE,
    event_digest TEXT NOT NULL, work_id TEXT NOT NULL,
    FOREIGN KEY(result_key) REFERENCES provider_result_claim_v1(result_key) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY(event_id) REFERENCES g2_work_event_v1(event_id) DEFERRABLE INITIALLY DEFERRED
)"""
_TRIGGERS = {
    "claimed_link_no_update": """CREATE TRIGGER claimed_link_no_update BEFORE UPDATE ON g2_claimed_outcome_link_v1
        BEGIN SELECT RAISE(ABORT, 'outcome link is immutable'); END""",
    "claimed_link_no_delete": """CREATE TRIGGER claimed_link_no_delete BEFORE DELETE ON g2_claimed_outcome_link_v1
        BEGIN SELECT RAISE(ABORT, 'outcome link is immutable'); END""",
    "claimed_link_no_replace": """CREATE TRIGGER claimed_link_no_replace BEFORE INSERT ON g2_claimed_outcome_link_v1
        WHEN EXISTS (SELECT 1 FROM g2_claimed_outcome_link_v1 WHERE result_key=NEW.result_key OR event_id=NEW.event_id)
        BEGIN SELECT RAISE(ABORT, 'outcome link is immutable'); END""",
}


def _require_link_schema(db):
    table = db.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='g2_claimed_outcome_link_v1'"
    ).fetchone()
    columns = tuple(
        (r[1], r[2].upper(), r[3], r[5])
        for r in db.execute("PRAGMA table_info(g2_claimed_outcome_link_v1)")
    )
    indexes = []
    for row in db.execute("PRAGMA index_list(g2_claimed_outcome_link_v1)"):
        if row[2]:
            indexes.append(
                tuple(
                    r[2]
                    for r in db.execute("SELECT * FROM pragma_index_info(?)", (row[1],))
                )
            )
    triggers = {
        r[0]: " ".join((r[1] or "").split())
        for r in db.execute(
            "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name='g2_claimed_outcome_link_v1'"
        )
    }
    if (
        table is None
        or " ".join((table[0] or "").split()) != " ".join(_LINK_TABLE.split())
        or columns
        != (
            ("result_key", "TEXT", 0, 1),
            ("event_id", "TEXT", 1, 0),
            ("event_digest", "TEXT", 1, 0),
            ("work_id", "TEXT", 1, 0),
        )
        or ("event_id",) not in indexes
        or any(
            triggers.get(name) != " ".join(sql.split())
            for name, sql in _TRIGGERS.items()
        )
    ):
        raise ValueError("claimed outcome link schema missing or changed")


class _ClaimedAppendStore:
    def __init__(self, store, expected_event, guard):
        self._store, self._event, self._guard = store, expected_event, guard

    def snapshot(self, work_id):
        return self._store.snapshot(work_id)

    def events(self, work_id):
        return self._store.events(work_id)

    def append(self, work_id, *, expected_revision, event, read_preconditions=()):
        if event.to_dict() != self._event.to_dict():
            raise ValueError("claim cannot authorize a different Work event")
        return self._store._append_event(
            work_id,
            expected_revision=expected_revision,
            event=event,
            read_preconditions=read_preconditions,
            _transaction_guard=self._guard,
        )


class ClaimedOutcomeAdmission:
    """Explicit primitive; caller must independently prove identity and authority.

    It does not fence legacy callbacks, cover history, verify a provider receipt,
    or enable recovery. No existing transport path calls it automatically.
    """

    def __init__(
        self,
        store: SqliteWorkStore,
        index: ProviderResultClaimIndex,
        *,
        require_experimental_gate: bool = False,
    ):
        if (
            type(store) is not SqliteWorkStore
            or type(index) is not ProviderResultClaimIndex
        ):
            raise TypeError("requires SQLite WorkStore and its claim index")
        if store.path.expanduser().resolve(strict=True) != index.path:
            raise ValueError("WorkStore and claim index must use the same database")
        if type(require_experimental_gate) is not bool:
            raise TypeError("require_experimental_gate must be bool")
        self.store, self.index = store, index
        self._require_experimental_gate = require_experimental_gate
        with closing(store._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                index._require_schema(db)
                names = ("g2_claimed_outcome_link_v1", *_TRIGGERS)
                placeholders = ",".join("?" for _ in names)
                if db.execute(
                    f"SELECT 1 FROM sqlite_master WHERE name IN ({placeholders})", names
                ).fetchone():
                    _require_link_schema(db)
                else:
                    db.execute(_LINK_TABLE)
                    for sql in _TRIGGERS.values():
                        db.execute(sql)
                    _require_link_schema(db)
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def admit(
        self,
        outcome: CognitionOutcome,
        *,
        port_id: str,
        identity: ProviderResultIdentity,
        binding: ResultClaimBinding,
    ):
        if (
            not isinstance(outcome, CognitionOutcome)
            or not isinstance(identity, ProviderResultIdentity)
            or not isinstance(binding, ResultClaimBinding)
        ):
            raise TypeError("expected exact outcome, result identity and claim binding")
        if (
            outcome.status is not CognitionOutcomeStatus.SUCCEEDED
            or outcome.work_id != binding.work_id
            or outcome.request_id != binding.request_id
            or not hmac.compare_digest(outcome.output_digest, binding.response_digest)
        ):
            raise ValueError("claim does not match successful outcome")
        event = outcome.to_workflow_candidate().event
        link = (identity.key, event.event_id, event.event_digest, outcome.work_id)

        def guard(db: sqlite3.Connection):
            self.index.require_existing_in_work_transaction(db, identity, binding)
            _require_link_schema(db)
            if (
                self._require_experimental_gate
                or db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='g2_experimental_claim_gate_v1'"
                ).fetchone()
            ):
                from codexia_manual_agent.reconciliation.experimental_claim_gate import (
                    _require_gate,
                )

                _require_gate(db)
            handoff = project_cognition_handoff(
                self.store._events_in_connection(db, outcome.work_id),
                outcome.request_id,
            )
            if (
                handoff.handoff_id != binding.handoff_id
                or handoff.port_id != port_id
                or any(
                    getattr(handoff, name) != getattr(outcome, name)
                    for name in (
                        "request_id",
                        "request_digest",
                        "role_run_id",
                        "role_run_digest",
                        "work_id",
                        "work_digest",
                        "workflow_run_id",
                        "workflow_run_digest",
                    )
                )
            ):
                raise ValueError("claim does not match durable handoff")
            existing = db.execute(
                "SELECT result_key,event_id,event_digest,work_id FROM g2_claimed_outcome_link_v1 WHERE result_key=? OR event_id=?",
                (identity.key, event.event_id),
            ).fetchall()
            already = db.execute(
                "SELECT 1 FROM g2_work_event_v1 WHERE event_id=?", (event.event_id,)
            ).fetchone()
            if not existing:
                if already:
                    raise ValueError("existing unclaimed event cannot be adopted")
                db.execute(
                    "INSERT INTO g2_claimed_outcome_link_v1 VALUES (?,?,?,?)", link
                )
            elif len(existing) != 1 or tuple(existing[0]) != link:
                raise ResultAlreadyClaimed("result or event already linked elsewhere")
            elif not already:
                raise ValueError("committed link has no matching Work event")

        wrapped = _ClaimedAppendStore(self.store, event, guard)
        return RoleAdmission(wrapped).admit_outcome(outcome)

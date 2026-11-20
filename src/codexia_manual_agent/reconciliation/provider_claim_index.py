"""Experimental durable result-claim index, without recovery authority.

Uniqueness applies only to callers sharing this exact database. Provider
identity, historical coverage, writer fencing and Work admission are external
proof obligations. Nothing here authorizes a model call or a Work transition.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_LEGACY_SCHEMA_MARKER = "codexia-provider-result-claim-v1"
_SCHEMA_MARKER = "codexia-provider-result-claim-v2"
_NO_REPLACE_TRIGGER = """CREATE TRIGGER claim_no_replace BEFORE INSERT ON provider_result_claim_v1
    WHEN EXISTS (SELECT 1 FROM provider_result_claim_v1 WHERE result_key = NEW.result_key)
    BEGIN SELECT RAISE(ABORT, 'claim is immutable'); END"""
_NO_REPLACE_TRIGGER_NORMALIZED = " ".join(_NO_REPLACE_TRIGGER.split())


class ResultAlreadyClaimed(RuntimeError):
    """A result identity is already bound to different local evidence."""


class ClaimResult(StrEnum):
    CREATED = "created"
    EXISTING = "existing"


def _canonical(value: str, field: str) -> None:
    if (
        type(value) is not str
        or not value
        or len(value) > 1024
        or value.strip() != value
        or any(ord(c) < 32 or ord(c) == 127 for c in value)
    ):
        raise ValueError(f"{field} must be bounded canonical text")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{field} must be valid UTF-8") from exc


def _digest(value: str, field: str) -> None:
    if type(value) is not str or _SHA256.fullmatch(value) is None:
        raise ValueError(f"{field} must be lowercase SHA-256")


@dataclass(frozen=True, slots=True, repr=False)
class ProviderResultIdentity:
    """Caller-supplied identity, not proof of provenance or causal linkage."""

    provider: str
    account_namespace: str
    execution_namespace: str
    response_id: str

    def __post_init__(self) -> None:
        for name in (
            "provider",
            "account_namespace",
            "execution_namespace",
            "response_id",
        ):
            _canonical(getattr(self, name), name)

    @property
    def key(self) -> str:
        values = [
            "codexia.provider-result.v1",
            self.provider,
            self.account_namespace,
            self.execution_namespace,
            self.response_id,
        ]
        encoded = json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
        return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True, repr=False)
class ResultClaimBinding:
    work_id: str
    request_id: str
    handoff_id: str
    response_digest: str

    def __post_init__(self) -> None:
        for name in ("work_id", "request_id", "handoff_id"):
            _canonical(getattr(self, name), name)
        _digest(self.response_digest, "response_digest")


class ProviderResultClaimIndex:
    """Sticky uniqueness in one explicitly configured SQLite database.

    Do not use the index as evidence of namespace coverage, provider receipt,
    ownership of legacy writers, or permission to admit a result. In particular,
    separate WorkStore and index transactions are not atomic.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser().resolve()
        if not self.path.parent.is_dir():
            raise ValueError("claim index parent directory must already exist")
        created = False
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
            created = True
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                if created:
                    db.execute(
                        "CREATE TABLE claim_index_meta (marker TEXT PRIMARY KEY)"
                    )
                    db.execute(
                        "INSERT INTO claim_index_meta VALUES (?)", (_SCHEMA_MARKER,)
                    )
                    db.execute("""CREATE TABLE provider_result_claim_v1 (
                        result_key TEXT PRIMARY KEY, work_id TEXT NOT NULL,
                        request_id TEXT NOT NULL, handoff_id TEXT NOT NULL,
                        response_digest TEXT NOT NULL
                    )""")
                    db.execute("""CREATE TRIGGER claim_no_update BEFORE UPDATE ON provider_result_claim_v1
                        BEGIN SELECT RAISE(ABORT, 'claim is immutable'); END""")
                    db.execute("""CREATE TRIGGER claim_no_delete BEFORE DELETE ON provider_result_claim_v1
                        BEGIN SELECT RAISE(ABORT, 'claim is immutable'); END""")
                    db.execute(_NO_REPLACE_TRIGGER)
                else:
                    # Upgrade only a verified legacy index, under the same write lock.
                    self._require_schema(db, allow_legacy=True)
                    if db.execute("SELECT marker FROM claim_index_meta").fetchone() == (
                        _LEGACY_SCHEMA_MARKER,
                    ):
                        db.execute(_NO_REPLACE_TRIGGER)
                        db.execute(
                            "UPDATE claim_index_meta SET marker=?", (_SCHEMA_MARKER,)
                        )
                self._require_schema(db)
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @classmethod
    def create_in_work_store(cls, store):
        """Explicitly install an empty claim index inside an existing Work DB.

        This does not import historical claims, fence old writers, establish
        provider identity, or enable recovery. It is not called automatically.
        """
        from codexia_manual_agent.work_core import SqliteWorkStore

        if type(store) is not SqliteWorkStore:
            raise TypeError("requires an exact SQLite WorkStore")
        instance = cls.__new__(cls)
        instance.path = store.path.expanduser().resolve(strict=True)
        with closing(instance._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                for name in ("g2_work_v1", "g2_work_event_v1"):
                    if not db.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (name,),
                    ).fetchone():
                        raise ValueError("existing WorkStore schema required")
                occupied = db.execute(
                    "SELECT name FROM sqlite_master WHERE name IN "
                    "('claim_index_meta','provider_result_claim_v1','claim_no_update',"
                    "'claim_no_delete','claim_no_replace')"
                ).fetchall()
                if occupied:
                    # Reopen only a complete known schema; never repair a partial index.
                    cls._require_schema(db)
                else:
                    db.execute(
                        "CREATE TABLE claim_index_meta (marker TEXT PRIMARY KEY)"
                    )
                    db.execute(
                        "INSERT INTO claim_index_meta VALUES (?)", (_SCHEMA_MARKER,)
                    )
                    db.execute("""CREATE TABLE provider_result_claim_v1 (
                        result_key TEXT PRIMARY KEY, work_id TEXT NOT NULL,
                        request_id TEXT NOT NULL, handoff_id TEXT NOT NULL,
                        response_digest TEXT NOT NULL
                    )""")
                    db.execute("""CREATE TRIGGER claim_no_update BEFORE UPDATE ON provider_result_claim_v1
                        BEGIN SELECT RAISE(ABORT, 'claim is immutable'); END""")
                    db.execute("""CREATE TRIGGER claim_no_delete BEFORE DELETE ON provider_result_claim_v1
                        BEGIN SELECT RAISE(ABORT, 'claim is immutable'); END""")
                    db.execute(_NO_REPLACE_TRIGGER)
                    cls._require_schema(db)
                db.commit()
            except BaseException:
                db.rollback()
                raise
        return instance

    def require_existing_in_work_transaction(self, db, identity, binding):
        """Check a claim on a Work DB transaction.

        The caller must hold a SQLite write transaction for the entire
        authority check and Work append. This method alone is not an admission
        boundary or evidence of complete claims, writer fencing, or provenance.
        The caller must establish that the sticky claim committed beforehand;
        SQLite also exposes writes made earlier in this same transaction.
        """
        if not isinstance(db, sqlite3.Connection) or not db.in_transaction:
            raise ValueError("an existing Work write transaction is required")
        if not isinstance(identity, ProviderResultIdentity) or not isinstance(
            binding, ResultClaimBinding
        ):
            raise TypeError("expected provider identity and claim binding")
        main_db = next(
            (row[2] for row in db.execute("PRAGMA database_list") if row[1] == "main"),
            None,
        )
        if not main_db or Path(main_db).resolve(strict=True) != self.path:
            raise ValueError(
                "claim index and Work connection must use the same database"
            )
        tables = {
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN ('g2_work_v1','g2_work_event_v1')"
            )
        }
        if tables != {"g2_work_v1", "g2_work_event_v1"}:
            raise ValueError("existing WorkStore schema required")
        self._require_schema(db)
        # Force a write lock even if the caller opened a deferred transaction.
        # The no-op update is part of the caller's transaction and holds that
        # lock until its commit/rollback; failure to upgrade aborts the check.
        updated = db.execute(
            "UPDATE claim_index_meta SET marker=marker WHERE marker=?",
            (_SCHEMA_MARKER,),
        )
        if updated.rowcount != 1:
            raise ValueError("claim index marker changed")
        current = db.execute(
            "SELECT work_id,request_id,handoff_id,response_digest FROM provider_result_claim_v1 WHERE result_key=?",
            (identity.key,),
        ).fetchone()
        if (
            current is None
            or tuple(current[:3])
            != (binding.work_id, binding.request_id, binding.handoff_id)
            or not hmac.compare_digest(current[3], binding.response_digest)
        ):
            raise ResultAlreadyClaimed("claim missing or bound to different evidence")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(
            self.path.as_uri() + "?mode=rw", uri=True, timeout=10, isolation_level=None
        )
        db.execute("PRAGMA synchronous=FULL")
        return db

    @staticmethod
    def _require_schema(db: sqlite3.Connection, *, allow_legacy: bool = False) -> None:
        try:
            markers = [
                tuple(row) for row in db.execute("SELECT marker FROM claim_index_meta")
            ]
            columns = tuple(
                (r[1], r[2].upper(), r[3], r[5])
                for r in db.execute("PRAGMA table_info(provider_result_claim_v1)")
            )
            triggers = {
                r[0]: " ".join((r[1] or "").split())
                for r in db.execute(
                    "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name='provider_result_claim_v1'"
                )
            }
        except sqlite3.Error as exc:
            raise ValueError("not a valid claim index") from exc
        if (
            (
                markers != [(_SCHEMA_MARKER,)]
                and not (allow_legacy and markers == [(_LEGACY_SCHEMA_MARKER,)])
            )
            or columns
            != (
                ("result_key", "TEXT", 0, 1),
                ("work_id", "TEXT", 1, 0),
                ("request_id", "TEXT", 1, 0),
                ("handoff_id", "TEXT", 1, 0),
                ("response_digest", "TEXT", 1, 0),
            )
            or triggers.get("claim_no_update")
            != "CREATE TRIGGER claim_no_update BEFORE UPDATE ON provider_result_claim_v1 BEGIN SELECT RAISE(ABORT, 'claim is immutable'); END"
            or triggers.get("claim_no_delete")
            != "CREATE TRIGGER claim_no_delete BEFORE DELETE ON provider_result_claim_v1 BEGIN SELECT RAISE(ABORT, 'claim is immutable'); END"
            or (
                triggers.get("claim_no_replace") != _NO_REPLACE_TRIGGER_NORMALIZED
                and not (
                    allow_legacy
                    and markers == [(_LEGACY_SCHEMA_MARKER,)]
                    and "claim_no_replace" not in triggers
                )
            )
        ):
            raise ValueError("not a valid claim index")

    def claim(
        self, identity: ProviderResultIdentity, binding: ResultClaimBinding
    ) -> ClaimResult:
        if not isinstance(identity, ProviderResultIdentity) or not isinstance(
            binding, ResultClaimBinding
        ):
            raise TypeError("expected provider identity and claim binding")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                self._require_schema(db)
                current = db.execute(
                    "SELECT work_id,request_id,handoff_id,response_digest FROM provider_result_claim_v1 WHERE result_key=?",
                    (identity.key,),
                ).fetchone()
                if current is None:
                    db.execute(
                        "INSERT INTO provider_result_claim_v1 VALUES (?,?,?,?,?)",
                        (
                            identity.key,
                            binding.work_id,
                            binding.request_id,
                            binding.handoff_id,
                            binding.response_digest,
                        ),
                    )
                    result = ClaimResult.CREATED
                elif current[:3] == (
                    binding.work_id,
                    binding.request_id,
                    binding.handoff_id,
                ) and hmac.compare_digest(current[3], binding.response_digest):
                    result = ClaimResult.EXISTING
                else:
                    raise ResultAlreadyClaimed(
                        "provider result identity is already bound"
                    )
                db.commit()
                return result
            except BaseException:
                db.rollback()
                raise

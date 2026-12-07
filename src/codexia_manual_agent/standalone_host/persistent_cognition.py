"""DW8.3A1: one exact persistent cognition turn, not a goal grant or scheduler.

The trusted host owns the ledger and canonical frontier check. A transport is
injected explicitly; no CWA, Supervisor, GitHub or shell is wired by default.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from codexia_manual_agent.role_core import (
    CognitionOutcome, CognitionPortRequest, CognitionRequest, RoleRunState,
    project_cognition_handoff, project_cognition_handoffs, project_role_run,
)
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState

PORT_ID = "codexia:dw8-persistent-cognition-v1"


class CognitionAdmissionError(RuntimeError):
    """Stop without creating another external attempt."""


def _require(ok, reason):
    if not ok:
        raise CognitionAdmissionError(reason)


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical_text(value):
    return isinstance(value, str) and bool(value) and value.strip() == value


def render_prompt(request: CognitionRequest) -> str:
    """Exact UTF-8 payload; no mutable conversation content is interpolated."""
    return _json({"instructions": request.instructions, "context": request.context})


@dataclass(frozen=True)
class SingleTurnGrant:
    work_id: str
    work_digest: str
    workflow_run_id: str
    workflow_run_digest: str
    role_run_id: str
    role_run_digest: str
    request_id: str
    request_digest: str
    role_id: str
    conversation_id: str
    parent_message_id: str
    prompt_sha256: str
    expires_unix: int
    model: str = "gpt-6"
    reasoning_effort: str = "high"

    def __post_init__(self):
        for k, v in asdict(self).items():
            if k != "expires_unix":
                _require(_canonical_text(v), "INVALID_GRANT_FIELD:" + k)
            if k.endswith(("digest", "sha256")):
                _require(len(v) == 64 and all(c in "0123456789abcdef" for c in v),
                         "INVALID_GRANT_DIGEST:" + k)
        _require(type(self.expires_unix) is int and self.expires_unix > 0,
                 "INVALID_EXPIRY")
        _require(self.model == "gpt-6" and self.reasoning_effort in ("medium", "high"),
                 "UNSUPPORTED_MODEL_POLICY")

    @classmethod
    def for_request(cls, request: CognitionRequest, *, role_id: str,
                    conversation_id: str, parent_message_id: str,
                    expires_unix: int, reasoning_effort: str = "high"):
        return cls(**{k: getattr(request, k) for k in (
            "work_id", "work_digest", "workflow_run_id", "workflow_run_digest",
            "role_run_id", "role_run_digest", "request_id", "request_digest")},
            role_id=role_id, conversation_id=conversation_id,
            parent_message_id=parent_message_id,
            prompt_sha256=_sha(render_prompt(request)), expires_unix=expires_unix,
            reasoning_effort=reasoning_effort)

    @property
    def digest(self):
        return _sha(_json({"schema": "dw8.single-cognition-grant.v1",
                          "max_sends": 1, "port_id": PORT_ID, **asdict(self)}))

    def verify_request(self, request):
        for k in ("work_id", "work_digest", "workflow_run_id", "workflow_run_digest",
                  "role_run_id", "role_run_digest", "request_id", "request_digest"):
            _require(getattr(self, k) == getattr(request, k), "GRANT_BINDING_CHANGED:" + k)
        _require(_sha(render_prompt(request)) == self.prompt_sha256, "PROMPT_CHANGED")


@dataclass(frozen=True)
class VerifiedTurn:
    """Result of a *trusted* transport's independent canonical readback.

    This record alone cannot prove that a provider actually returned the text.
    The next increment must supply the existing Supervisor verification path.
    """
    conversation_id: str
    parent_message_id: str
    user_message_id: str
    assistant_message_id: str
    prompt_sha256: str
    response_sha256: str
    response_text: str
    finish_reason: str

    def validate(self, grant):
        _require(self.conversation_id == grant.conversation_id
                 and self.parent_message_id == grant.parent_message_id
                 and self.prompt_sha256 == grant.prompt_sha256, "READBACK_BINDING_CHANGED")
        ids = (self.parent_message_id, self.user_message_id, self.assistant_message_id)
        _require(all(_canonical_text(x) for x in ids) and len(set(ids)) == 3,
                 "READBACK_MESSAGE_ID_INVALID")
        _require(self.finish_reason == "stop" and isinstance(self.response_text, str)
                 and _sha(self.response_text) == self.response_sha256, "READBACK_NOT_VERIFIED")


class PersistentTurnTransport(Protocol):
    def send_once(self, grant: SingleTurnGrant, prompt: str) -> VerifiedTurn: ...


class SingleTurnCognitionAuthority:
    """Host-owned one-grant ledger. Explicit initialization is never recovery.

    No model controls this object. The supplied store is a trusted canonical
    reader. One owner must drive the Work; the ledger and WorkStore do not share
    a transaction. The second frontier check fails closed if Work moved.
    """
    @staticmethod
    def ledger_path(store: SqliteWorkStore, request_id: str) -> Path:
        _require(isinstance(store, SqliteWorkStore), "SQLITE_WORK_STORE_REQUIRED")
        canonical = store.path.resolve(strict=True)
        return canonical.with_name(canonical.name + ".dw8-" + _sha(request_id) + ".sqlite3")

    def __init__(self, path: Path, store: SqliteWorkStore):
        candidate = Path(path)
        _require(not candidate.is_symlink(), "LEDGER_SYMLINK_NOT_ALLOWED")
        self.path = candidate.resolve(strict=True)
        self._store = store
        with closing(self._connect()) as db:
            grant, _, _, _ = self._load(db)
        _require(self.path == self.ledger_path(store, grant.request_id), "LEDGER_PATH_CHANGED")

    @classmethod
    def admit(cls, path: Path, store, grant: SingleTurnGrant, *, approved_digest: str):
        """Trusted local operator boundary; digest is binding, not authentication."""
        _require(isinstance(grant, SingleTurnGrant) and approved_digest == grant.digest,
                 "EXACT_OPERATOR_APPROVAL_REQUIRED")
        _require(time.time() < grant.expires_unix, "GRANT_EXPIRED")
        # Exact request must already exist in canonical chronology; no handoff yet.
        events = store.events(grant.work_id)
        role = project_role_run(events, grant.role_run_id)
        snap = store.snapshot(grant.work_id)
        _require(snap.state is WorkState.ACTIVE and snap.revision == len(events)
                 and snap.work.work_digest == grant.work_digest
                 and role.state is RoleRunState.REQUESTED
                 and role.request_id == grant.request_id
                 and role.request_digest == grant.request_digest
                 and role.run.run_digest == grant.role_run_digest
                 and role.run.workflow_run_id == grant.workflow_run_id
                 and role.run.workflow_run_digest == grant.workflow_run_digest
                 and role.run.binding.role_id == grant.role_id, "GRANT_FRONTIER_INVALID")
        _require(not any(h.request_id == grant.request_id for h in project_cognition_handoffs(events)),
                 "HANDOFF_ALREADY_EXISTS")
        path = Path(path)
        _require(not path.is_symlink() and path.resolve() == cls.ledger_path(store, grant.request_id),
                 "LEDGER_PATH_CHANGED")
        with path.open("xb"):
            pass
        # A failure during initialization leaves an unusable file, not retry authority.
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("CREATE TABLE single_turn (id INTEGER PRIMARY KEY CHECK(id=1), "
                       "grant_json TEXT NOT NULL, grant_digest TEXT NOT NULL, "
                       "handoff_digest TEXT, receipt_json TEXT, receipt_digest TEXT)")
            db.execute("INSERT INTO single_turn VALUES (1,?,?,NULL,NULL,NULL)",
                       (_json(asdict(grant)), grant.digest))
        return cls(path, store)

    def _connect(self):
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=30)
        db.execute("PRAGMA synchronous=FULL")
        return db

    @staticmethod
    def _load(db):
        row = db.execute("SELECT grant_json,grant_digest,handoff_digest,receipt_json,"
                         "receipt_digest FROM single_turn WHERE id=1").fetchone()
        _require(row is not None, "GRANT_NOT_FOUND")
        grant = SingleTurnGrant(**json.loads(row[0]))
        _require(grant.digest == row[1], "GRANT_INTEGRITY_FAILED")
        _require((row[3] is None) == (row[4] is None)
                 and (row[3] is None or row[2] is not None), "LEDGER_INTEGRITY_FAILED")
        return grant, row[2], row[3], row[4]

    def _verify_handoff(self, grant, request, *, require_head):
        _require(isinstance(request, CognitionPortRequest), "INVALID_PORT_REQUEST")
        grant.verify_request(request.request)
        handoff = request.handoff
        _require(handoff.port_id == PORT_ID, "PORT_CHANGED")
        events = self._store.events(grant.work_id)
        observed = project_cognition_handoff(events, grant.request_id)
        _require(observed == handoff, "CANONICAL_HANDOFF_CHANGED")
        role = project_role_run(events, grant.role_run_id)
        _require(role.run.binding.role_id == grant.role_id, "ROLE_CHANGED")
        if require_head:
            snap = self._store.snapshot(grant.work_id)
            _require(snap.state is WorkState.ACTIVE and role.state is RoleRunState.REQUESTED
                     and len(events) == handoff.start_revision + 1 == snap.revision
                     and events[-1].event_id == handoff.handoff_id
                     and snap.last_event_digest == events[-1].event_digest,
                     "HANDOFF_NOT_CURRENT_FRONTIER")

    @contextmanager
    def _transaction(self):
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def reserve(self, request):
        with self._transaction() as db:
            grant, handoff, _, _ = self._load(db)
            _require(handoff is None, "SEND_ALREADY_ADMITTED_NO_REPLAY")
            _require(time.time() < grant.expires_unix, "GRANT_EXPIRED")
            self._verify_handoff(grant, request, require_head=True)
            db.execute("UPDATE single_turn SET handoff_digest=? WHERE id=1",
                       (request.handoff.handoff_digest,))
        return grant

    def assert_reserved(self, request, grant):
        with closing(self._connect()) as db:
            saved, handoff, receipt, _ = self._load(db)
            _require(saved == grant and handoff == request.handoff.handoff_digest
                     and receipt is None, "RESERVATION_CHANGED")
        _require(time.time() < grant.expires_unix, "GRANT_EXPIRED_AFTER_RESERVATION")
        self._verify_handoff(grant, request, require_head=True)

    def read_reserved_grant(self, request):
        """Observe existing reservation, even after expiry; never admit a send."""
        with closing(self._connect()) as db:
            grant, handoff, _, _ = self._load(db)
        self._verify_handoff(grant, request, require_head=False)
        _require(handoff == request.handoff.handoff_digest, "NO_MATCHING_RESERVATION")
        return grant

    def record_verified(self, request, turn):
        with self._transaction() as db:
            grant, handoff, receipt, _ = self._load(db)
            _require(handoff == request.handoff.handoff_digest and receipt is None,
                     "OBSERVATION_NOT_ADMITTED_OR_ALREADY_RECORDED")
            self._verify_handoff(grant, request, require_head=False)
            _require(isinstance(turn, VerifiedTurn), "UNVERIFIED_TRANSPORT_RESULT")
            turn.validate(grant)
            outcome = CognitionOutcome.succeeded(request.request, output_text=turn.response_text)
            data = _json({"turn": asdict(turn), "outcome": outcome.to_dict()})
            db.execute("UPDATE single_turn SET receipt_json=?,receipt_digest=? WHERE id=1",
                       (data, _sha(data)))
        return outcome

    def read_outcome(self, request):
        """Read-only recovery of an already verified receipt; never send."""
        with closing(self._connect()) as db:
            grant, handoff, data, digest = self._load(db)
        self._verify_handoff(grant, request, require_head=False)
        _require(handoff == request.handoff.handoff_digest, "NO_MATCHING_RESERVATION")
        if data is None:
            return None
        _require(_sha(data) == digest, "RECEIPT_INTEGRITY_FAILED")
        receipt = json.loads(data)
        turn = VerifiedTurn(**receipt["turn"])
        turn.validate(grant)
        outcome = CognitionOutcome.from_dict(receipt["outcome"])
        # Rebuild with the exact observed outcome identity, not a new response.
        expected = CognitionOutcome.succeeded(request.request, output_text=turn.response_text,
                                               outcome_id=outcome.outcome_id,
                                               created_at=outcome.created_at)
        _require(outcome == expected, "OUTCOME_BINDING_CHANGED")
        return outcome


class PersistentCognitionPort:
    """Gen2 port with a host-owned authority and explicitly injected transport."""
    port_id = PORT_ID

    def __init__(self, authority: SingleTurnCognitionAuthority,
                 transport: PersistentTurnTransport):
        self._authority = authority
        self._transport = transport

    def complete(self, request: CognitionPortRequest) -> CognitionOutcome:
        grant = self._authority.reserve(request)
        self._authority.assert_reserved(request, grant)
        turn = self._transport.send_once(grant, render_prompt(request.request))
        return self._authority.record_verified(request, turn)

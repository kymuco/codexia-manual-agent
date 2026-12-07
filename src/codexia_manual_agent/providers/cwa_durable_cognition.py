"""Opt-in Gen2 CWA dispatch journal; no automatic reconciliation.

The caller owns journal location and must protect it as sensitive metadata.
A durable fence forbids a second attempt even after a pre-POST failure.
This module does not grant write authority, prove receipt, or admit recovery.
"""

import hashlib
import hmac
import inspect
import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path

from chatgpt_web_adapter import BrowserlessHTTPClient

from codexia_manual_agent.domain.models import ProviderConversation
from codexia_manual_agent.providers.chatgpt_http import ChatGPTHttpProvider
from codexia_manual_agent.providers.model_provider_cognition import (
    ModelProviderCognitionPort,
)
from codexia_manual_agent.role_core import (
    CognitionHandoff,
    CognitionOutcome,
    CognitionPortRequest,
)

_FAILURE_TYPES = frozenset(
    {
        "RequestError",
        "TimeoutError",
        "OSError",
        "ProviderError",
        "ValueError",
        "TypeError",
    }
)
_FAILURE_STAGES = frozenset(
    {
        "canonical_get",
        "conversation_prepare",
        "sentinel_prepare",
        "sentinel_finalize",
        "chat_requirements",
        "file_upload",
        "file_registration",
        "file_finalize",
        "other_http",
    }
)


class DispatchAlreadyAdmitted(RuntimeError):
    pass


@dataclass(frozen=True, repr=False)
class DispatchIdentity:
    """Sensitive local metadata; presence is not provider acceptance proof."""

    handoff_id: str
    handoff_digest: str
    request_id: str
    work_id: str
    conversation_id: str | None
    user_message_id: str | None
    parent_message_id: str | None
    stage: str


@dataclass(frozen=True, repr=False)
class ObservedCwaAnswer:
    """Sensitive current-branch observation; not admission or a provider receipt."""

    conversation_id: str
    user_message_id: str
    assistant_message_id: str
    text: str


@dataclass(frozen=True, repr=False)
class ResponseObservation:
    """Unverified transport metadata; neither a claim nor Work admission."""

    handoff_id: str
    conversation_id: str
    assistant_message_id: str
    response_sha256: str


def observe_cwa_handoff(runtime, journal, handoff):
    """Read one matching completed answer, or return None when unconfirmed."""
    from chatgpt_web_adapter.direct_stream_reconciliation import confirmed_answer
    from chatgpt_web_adapter.response_integrity import CanonicalTurnError

    if not isinstance(runtime, BrowserlessHTTPClient):
        raise TypeError("requires CWA Direct HTTP client")
    if not isinstance(journal, DispatchJournal):
        raise TypeError("requires DispatchJournal")
    if not isinstance(handoff, CognitionHandoff):
        raise TypeError("requires CognitionHandoff")
    identity = journal.lookup(handoff.handoff_id)
    if identity is None:
        return None
    if (
        not hmac.compare_digest(identity.handoff_digest, handoff.handoff_digest)
        or identity.request_id != handoff.request_id
        or identity.work_id != handoff.work_id
    ):
        raise ValueError("dispatch journal does not match handoff")
    if (
        identity.stage != "identity_saved"
        or not identity.conversation_id
        or not identity.user_message_id
        or not identity.parent_message_id
    ):
        return None
    payload = runtime._get_conversation_payload(identity.conversation_id)
    try:
        answer = confirmed_answer(
            payload,
            conversation_id=identity.conversation_id,
            user_message_id=identity.user_message_id,
            parent_message_id=identity.parent_message_id,
        )
    except (CanonicalTurnError, ValueError):
        # Unconfirmed current branch. Never retry generation or admit a result.
        return None
    return ObservedCwaAnswer(
        conversation_id=identity.conversation_id,
        user_message_id=identity.user_message_id,
        assistant_message_id=answer.message_id,
        text=answer.text,
    )


class DispatchJournal:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self._read_only = False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS cwa_dispatch_identity_v1 (
                handoff_id TEXT PRIMARY KEY, handoff_digest TEXT NOT NULL,
                request_id TEXT NOT NULL UNIQUE, work_id TEXT NOT NULL,
                conversation_id TEXT, user_message_id TEXT UNIQUE,
                parent_message_id TEXT, stage TEXT NOT NULL
                CHECK(stage IN ('admitted','identity_saved'))
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS cwa_dispatch_failure_v1 (
                handoff_id TEXT PRIMARY KEY, error_category TEXT NOT NULL,
                request_stage TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS cwa_response_observation_v1 (
                handoff_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL,
                assistant_message_id TEXT NOT NULL, response_sha256 TEXT NOT NULL
            )""")

    def observe_response(self, handoff, response):
        """Save returned identity and digest before verifier/Work admission.

        This records a local observation, not authenticated provenance, a
        provider receipt, a globally unique claim, or permission to recover.
        """
        conversation = getattr(response, "conversation", None)
        cid = getattr(conversation, "conversation_id", None)
        mid = getattr(conversation, "message_id", None)
        response_text = getattr(response, "text", None)
        if any(not isinstance(v, str) or not v or v.strip() != v for v in (cid, mid)):
            raise ValueError("response observation requires canonical IDs")
        if not isinstance(response_text, str) or not response_text.strip():
            raise ValueError("response observation requires response text")
        digest = hashlib.sha256(response_text.encode("utf-8")).hexdigest()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                dispatch = db.execute(
                    "SELECT handoff_digest,request_id,work_id,conversation_id,user_message_id,stage "
                    "FROM cwa_dispatch_identity_v1 WHERE handoff_id=?",
                    (handoff.handoff_id,),
                ).fetchone()
                if (
                    dispatch is None
                    or dispatch[0] != handoff.handoff_digest
                    or dispatch[1] != handoff.request_id
                    or dispatch[2] != handoff.work_id
                    or dispatch[5] != "identity_saved"
                    or not dispatch[4]
                    or (dispatch[3] is not None and dispatch[3] != cid)
                    or dispatch[4] == mid
                ):
                    raise ValueError("response observation does not match dispatch")
                existing = db.execute(
                    "SELECT conversation_id,assistant_message_id,response_sha256 "
                    "FROM cwa_response_observation_v1 WHERE handoff_id=?",
                    (handoff.handoff_id,),
                ).fetchone()
                if existing is None:
                    db.execute(
                        "INSERT INTO cwa_response_observation_v1 VALUES (?,?,?,?)",
                        (handoff.handoff_id, cid, mid, digest),
                    )
                elif existing != (cid, mid, digest):
                    raise ValueError(
                        "response observation conflicts with prior metadata"
                    )
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def lookup_response_observation(self, handoff_id):
        """Read saved metadata without migration; old journals return None."""
        if not isinstance(handoff_id, str) or not handoff_id.strip():
            raise ValueError("handoff_id is required")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='cwa_response_observation_v1'"
            ).fetchone()
            if exists is None:
                return None
            row = db.execute(
                "SELECT handoff_id,conversation_id,assistant_message_id,response_sha256 "
                "FROM cwa_response_observation_v1 WHERE handoff_id=?",
                (handoff_id,),
            ).fetchone()
        return ResponseObservation(*row) if row is not None else None

    def record_failure(self, handoff, error):
        # Only fixed labels are retained; exception messages/URLs never enter storage.
        category, stage, current = "other", "unknown", error
        for _ in range(8):
            if current is None:
                break
            name = type(current).__name__
            if name in _FAILURE_TYPES:
                category = name
            candidate = getattr(current, "request_stage", None)
            if isinstance(candidate, str) and candidate in _FAILURE_STAGES:
                stage = candidate
            current = current.__cause__
        with closing(self._connect()) as db:
            db.execute(
                "INSERT OR IGNORE INTO cwa_dispatch_failure_v1 VALUES (?,?,?)",
                (handoff.handoff_id, category, stage),
            )

    def _connect(self):
        if self._read_only:
            raise PermissionError("read-only dispatch journal")
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.execute("PRAGMA synchronous=FULL")
        return db

    @classmethod
    def open_existing_read_only(cls, path):
        """Open an existing journal without creating or migrating it."""
        resolved = Path(path).expanduser().resolve(strict=True)
        with closing(sqlite3.connect(resolved.as_uri() + "?mode=ro", uri=True)) as db:
            present = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='cwa_dispatch_identity_v1'"
            ).fetchone()
        if present is None:
            raise ValueError("dispatch journal schema is missing")
        journal = cls.__new__(cls)
        journal.path = resolved
        journal._read_only = True
        return journal

    def lookup(self, handoff_id):
        """Read a recorded identity; do not dispatch or change its state."""
        if not isinstance(handoff_id, str) or not handoff_id.strip():
            raise ValueError("handoff_id is required")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute(
                "SELECT handoff_id,handoff_digest,request_id,work_id,"
                "conversation_id,user_message_id,parent_message_id,stage "
                "FROM cwa_dispatch_identity_v1 WHERE handoff_id=?",
                (handoff_id,),
            ).fetchone()
        return DispatchIdentity(*row) if row is not None else None

    def lookup_failure(self, handoff_id):
        """Read only allowlisted diagnostic labels, never the exception text."""
        if not isinstance(handoff_id, str) or not handoff_id.strip():
            raise ValueError("handoff_id is required")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            present = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='cwa_dispatch_failure_v1'"
            ).fetchone()
            if not present:
                return None
            row = db.execute(
                "SELECT error_category,request_stage FROM cwa_dispatch_failure_v1 WHERE handoff_id=?",
                (handoff_id,),
            ).fetchone()
            if row is None:
                return None
            return {
                "category": row[0] if row[0] in _FAILURE_TYPES else "other",
                "stage": row[1] if row[1] in _FAILURE_STAGES else "unknown",
            }

    def has_recorded_failure(self, handoff_id):
        return self.lookup_failure(handoff_id) is not None

    def reserve(self, handoff):
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                if db.execute(
                    "SELECT 1 FROM cwa_dispatch_identity_v1 WHERE handoff_id=? OR request_id=?",
                    (handoff.handoff_id, handoff.request_id),
                ).fetchone():
                    raise DispatchAlreadyAdmitted(
                        "handoff already admitted; never automatically replay"
                    )
                db.execute(
                    "INSERT INTO cwa_dispatch_identity_v1 (handoff_id,handoff_digest,request_id,work_id,stage) VALUES (?,?,?,?,?)",
                    (
                        handoff.handoff_id,
                        handoff.handoff_digest,
                        handoff.request_id,
                        handoff.work_id,
                        "admitted",
                    ),
                )
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def save_identity(self, handoff, identity):
        if not isinstance(identity, dict) or set(identity) != {
            "conversation_id",
            "user_message_id",
            "parent_message_id",
            "temporary",
        }:
            raise ValueError("invalid dispatch identity")
        mid = identity["user_message_id"]
        cid = identity["conversation_id"]
        parent = identity["parent_message_id"]
        if (
            not isinstance(mid, str)
            or not mid
            or mid.strip() != mid
            or identity["temporary"] is not False
        ):
            raise ValueError("invalid dispatch identity")
        if any(
            v is not None and (not isinstance(v, str) or not v or v.strip() != v)
            for v in (cid, parent)
        ):
            raise ValueError("invalid dispatch identity")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "UPDATE cwa_dispatch_identity_v1 SET conversation_id=?,user_message_id=?,parent_message_id=?,stage=? WHERE handoff_id=? AND handoff_digest=? AND request_id=? AND work_id=? AND stage=?",
                    (
                        cid,
                        mid,
                        parent,
                        "identity_saved",
                        handoff.handoff_id,
                        handoff.handoff_digest,
                        handoff.request_id,
                        handoff.work_id,
                        "admitted",
                    ),
                )
                if row.rowcount != 1:
                    raise ValueError("handoff not uniquely admitted")
                db.commit()
            except BaseException:
                db.rollback()
                raise


class _BoundClient:
    def __init__(self, runtime, journal, handoff, expected_conversation):
        self._runtime = runtime
        self._journal = journal
        self._handoff = handoff
        self._expected_conversation = expected_conversation

    def __getattr__(self, name):
        return getattr(self._runtime, name)

    def send(self, *args, **kwargs):
        if "on_dispatch_identity" in kwargs:
            raise ValueError("duplicate dispatch hook")

        def save(identity):
            if self._expected_conversation is not None and (
                not isinstance(identity, dict)
                or identity.get("conversation_id") != self._expected_conversation
            ):
                raise ValueError("dispatch conversation changed before POST")
            self._journal.save_identity(self._handoff, identity)

        # This port is explicitly selected for durable ordinary text turns.
        # CWA owns canonical final-text verification; Codexia still performs
        # its existing response verifier and journal/Work admission checks.
        if {"verify_final_text", "reconcile_stalled_stream"} & kwargs.keys():
            raise ValueError("duplicate CWA verification policy")
        return self._runtime.send(
            *args, on_dispatch_identity=save, verify_final_text=True,
            reconcile_stalled_stream=self._expected_conversation is not None,
            **kwargs,
        )


class DurableCwaCognitionPort:
    """Explicitly selected experiment; depends on the new CWA callback contract."""

    def __init__(
        self,
        runtime,
        journal,
        *,
        model="gpt-6-instant",
        reasoning_effort=None,
        timeout=120.0,
        conversation_id=None,
        response_verifier=None,
    ):
        if (
            not isinstance(runtime, BrowserlessHTTPClient)
            or type(runtime).send is not BrowserlessHTTPClient.send
        ):
            raise TypeError("requires the inspected CWA Direct HTTP implementation")
        if "on_dispatch_identity" not in inspect.signature(runtime.send).parameters:
            raise TypeError("CWA does not provide dispatch identity hook")
        if not isinstance(journal, DispatchJournal):
            raise TypeError("requires DispatchJournal")
        if not callable(response_verifier):
            raise TypeError("a canonical response verifier is required")
        if conversation_id is not None and (
            not isinstance(conversation_id, str)
            or not conversation_id
            or conversation_id.strip() != conversation_id
        ):
            raise ValueError("conversation_id must be canonical")
        self._runtime = runtime
        self._journal = journal
        self._conversation_id = conversation_id
        self._response_verifier = response_verifier
        self._model = model
        self._effort = reasoning_effort
        self._timeout = timeout

    @property
    def port_id(self):
        return "model-provider:chatgpt-http-durable-experimental"

    def preflight_read_only(self):
        provider = ChatGPTHttpProvider(
            client=self._runtime,
            model=self._model,
            reasoning_effort=self._effort,
            timeout=self._timeout,
        )
        provider.preflight_read_only()

    def complete(self, request):
        if not isinstance(request, CognitionPortRequest):
            raise TypeError("expected CognitionPortRequest")
        if request.handoff.port_id != self.port_id:
            raise ValueError("wrong port")
        self._journal.reserve(request.handoff)
        bound = _BoundClient(
            self._runtime, self._journal, request.handoff, self._conversation_id
        )
        provider = ChatGPTHttpProvider(
            client=bound,
            model=self._model,
            reasoning_effort=self._effort,
            timeout=self._timeout,
        )
        provider_request = ModelProviderCognitionPort._provider_request(request)
        if self._conversation_id is not None:
            provider_request = replace(
                provider_request,
                conversation=ProviderConversation(
                    conversation_id=self._conversation_id
                ),
            )
        try:
            response = provider.send(provider_request)
            self._journal.observe_response(request.handoff, response)
            self._response_verifier(provider, response)
        except Exception as exc:
            try:
                self._journal.record_failure(request.handoff, exc)
            except Exception:  # noqa: BLE001, S110 - diagnostics cannot change outcome
                pass  # Diagnostics must never alter the write outcome or allow replay.
            raise
        return CognitionOutcome.succeeded(request.request, output_text=response.text)

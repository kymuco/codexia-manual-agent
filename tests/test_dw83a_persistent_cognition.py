"""No live transport: use genuine Gen2 chronology and an injected fake."""
from dataclasses import replace
import hashlib
import sqlite3
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import time

import pytest

from codexia_manual_agent.role_core import (
    CognitionPortRequest, CognitionTransportBridge, CognitionTransportPortError,
    RoleRunState, project_cognition_handoff,
)
from codexia_manual_agent.standalone_host.persistent_cognition import (
    CognitionAdmissionError, PersistentCognitionPort, SingleTurnCognitionAuthority,
    SingleTurnGrant, VerifiedTurn,
)
from codexia_manual_agent.work_core import SqliteWorkStore, WorkEvent
from test_g2_13_cognition_handoff_boundary import _requested


def sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


class FakeTransport:
    def __init__(self, *, fail=False, changes=None, check=None):
        self.calls = 0
        self.fail = fail
        self.changes = changes or {}
        self.check = check

    def send_once(self, grant, prompt):
        self.calls += 1
        assert sha(prompt) == grant.prompt_sha256
        if self.check:
            self.check()
        if self.fail:
            raise TimeoutError("ambiguous transport")
        turn = VerifiedTurn(grant.conversation_id, grant.parent_message_id,
                            "request-message", "response-message", sha(prompt),
                            sha("verified result"), "verified result", "stop")
        return replace(turn, **self.changes)


@pytest.fixture
def setup(tmp_path):
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, role, request = _requested(store)
    grant = SingleTurnGrant.for_request(
        request, role_id=role.run.binding.role_id, conversation_id="persistent-chat",
        parent_message_id="previous-assistant", expires_unix=int(time.time()) + 600,
    )
    path = SingleTurnCognitionAuthority.ledger_path(store, request.request_id)
    return store, work, request, grant, path


def admit(setup):
    store, _, _, grant, path = setup
    return SingleTurnCognitionAuthority.admit(path, store, grant, approved_digest=grant.digest)


def port_request(store, request):
    return CognitionPortRequest(
        project_cognition_handoff(store.events(request.work_id), request.request_id), request)


def test_success_reserves_before_send_and_recovers_same_outcome(setup):
    store, work, request, grant, path = setup
    authority = admit(setup)
    def check():
        with closing(sqlite3.connect(path)) as db, db:
            handoff, receipt = db.execute("SELECT handoff_digest,receipt_json FROM single_turn").fetchone()
        assert handoff == port_request(store, request).handoff.handoff_digest
        assert receipt is None
    transport = FakeTransport(check=check)
    result = CognitionTransportBridge(store).dispatch_once(request, PersistentCognitionPort(authority, transport))
    assert result.state is RoleRunState.COMPLETED
    assert transport.calls == 1
    reopened = SqliteWorkStore(store.path)
    recovered = SingleTurnCognitionAuthority(path, reopened)
    observed = recovered.read_outcome(port_request(reopened, request))
    assert observed.output_text == "verified result"
    assert recovered.read_outcome(port_request(reopened, request)) == observed
    again = CognitionTransportBridge(reopened).dispatch_once(request, PersistentCognitionPort(recovered, transport))
    assert again.state is RoleRunState.COMPLETED
    assert transport.calls == 1


def test_ambiguous_send_does_not_replay_after_restart(setup):
    store, _, request, _, path = setup
    transport = FakeTransport(fail=True)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, PersistentCognitionPort(admit(setup), transport))
    reopened = SqliteWorkStore(store.path)
    authority = SingleTurnCognitionAuthority(path, reopened)
    pending = port_request(reopened, request)
    assert authority.read_outcome(pending) is None
    other = FakeTransport()
    port = PersistentCognitionPort(authority, other)
    assert CognitionTransportBridge(reopened).dispatch_once(request, port).state is RoleRunState.REQUESTED
    with pytest.raises(CognitionAdmissionError, match="NO_REPLAY"):
        port.complete(pending)
    assert transport.calls == 1 and other.calls == 0


def test_receipt_before_core_outcome_can_be_reconciled(setup):
    store, _, request, _, path = setup
    transport = FakeTransport()
    class InterruptedPort(PersistentCognitionPort):
        def complete(self, request):
            super().complete(request)
            raise RuntimeError("simulated interruption after durable receipt")
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, InterruptedPort(admit(setup), transport))
    reopened = SqliteWorkStore(store.path)
    authority = SingleTurnCognitionAuthority(path, reopened)
    pending = port_request(reopened, request)
    outcome = authority.read_outcome(pending)
    assert outcome is not None
    result = CognitionTransportBridge(reopened).record_outcome(outcome, port_id=pending.handoff.port_id)
    assert result.state is RoleRunState.COMPLETED and transport.calls == 1


@pytest.mark.parametrize("changes", [
    {"conversation_id": "wrong-chat"}, {"parent_message_id": "wrong-parent"},
    {"prompt_sha256": "0" * 64}, {"response_sha256": "0" * 64},
    {"assistant_message_id": "request-message"}, {"finish_reason": "length"},
])
def test_wrong_readback_is_not_outcome(setup, changes):
    store, _, request, _, _ = setup
    authority = admit(setup)
    transport = FakeTransport(changes=changes)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, PersistentCognitionPort(authority, transport))
    assert authority.read_outcome(port_request(store, request)) is None
    assert transport.calls == 1


def test_approval_exact_and_exclusive(setup):
    store, _, request, grant, path = setup
    with pytest.raises(CognitionAdmissionError, match="APPROVAL"):
        SingleTurnCognitionAuthority.admit(path, store, grant, approved_digest="0" * 64)
    assert not path.exists()
    with pytest.raises(CognitionAdmissionError, match="FRONTIER"):
        changed = replace(grant, role_id="codexia:wrong-role")
        SingleTurnCognitionAuthority.admit(path, store, changed, approved_digest=changed.digest)
    assert not path.exists()
    admit(setup)
    with pytest.raises(FileExistsError):
        admit(setup)


def test_expiry_at_reservation_blocks_send(setup, monkeypatch):
    store, _, request, grant, _ = setup
    authority = admit(setup)
    monkeypatch.setattr("codexia_manual_agent.standalone_host.persistent_cognition.time.time", lambda: grant.expires_unix)
    transport = FakeTransport()
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, PersistentCognitionPort(authority, transport))
    assert transport.calls == 0


def test_other_work_cannot_consume_grant(setup):
    store, _, _, _, _ = setup
    authority = admit(setup)
    _, _, _, other_request = _requested(store, source_id="other-work")
    transport = FakeTransport()
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(other_request, PersistentCognitionPort(authority, transport))
    assert transport.calls == 0


def test_reserved_then_frontier_changes_blocks_transport(setup, monkeypatch):
    store, work, request, _, _ = setup
    authority = admit(setup)
    original = authority.reserve
    def advance_frontier(port_req):
        grant = original(port_req)
        snap = store.snapshot(work.work_id)
        store.append(work.work_id, expected_revision=snap.revision,
                     event=WorkEvent.create(work_id=work.work_id, sequence=snap.revision+1,
                                            previous_event_digest=snap.last_event_digest,
                                            kind="test.interruption", payload={}))
        return grant
    monkeypatch.setattr(authority, "reserve", advance_frontier)
    transport = FakeTransport()
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, PersistentCognitionPort(authority, transport))
    assert transport.calls == 0


def test_missing_ledger_does_not_create_new_authority(setup):
    store, _, _, _, path = setup
    with pytest.raises(FileNotFoundError):
        SingleTurnCognitionAuthority(path, store)
    assert not path.exists()


def test_tampered_receipt_is_not_recoverable(setup):
    store, _, request, _, path = setup
    authority = admit(setup)
    CognitionTransportBridge(store).dispatch_once(request, PersistentCognitionPort(authority, FakeTransport()))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE single_turn SET receipt_json='{}'")
    with pytest.raises(CognitionAdmissionError, match="INTEGRITY"):
        authority.read_outcome(port_request(store, request))


def test_alternate_ledger_path_not_authorized(setup, tmp_path):
    store, _, request, grant, path = setup
    alternative = tmp_path / "another-grant.sqlite"
    with pytest.raises(CognitionAdmissionError, match="LEDGER_PATH"):
        SingleTurnCognitionAuthority.admit(alternative, store, grant, approved_digest=grant.digest)
    assert not alternative.exists()
    admit(setup)
    alternative.write_bytes(path.read_bytes())
    with pytest.raises(CognitionAdmissionError, match="LEDGER_PATH"):
        SingleTurnCognitionAuthority(alternative, store)


def test_concurrent_reservations_one_winner(setup):
    store, _, request, _, path = setup
    authority = admit(setup)
    class HoldPort:
        port_id = PersistentCognitionPort.port_id
        def complete(self, request):
            return None
    CognitionTransportBridge(store).dispatch_once(request, HoldPort())
    pending = port_request(store, request)
    barrier = Barrier(2)
    def try_reserve():
        local = SingleTurnCognitionAuthority(path, SqliteWorkStore(store.path))
        barrier.wait(timeout=5)
        try:
            local.reserve(pending)
            return True
        except CognitionAdmissionError as exc:
            assert "NO_REPLAY" in str(exc)
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(try_reserve) for _ in range(2)]
        assert sorted(f.result(timeout=10) for f in futures) == [False, True]
    assert authority.read_outcome(pending) is None


def test_expiry_after_reservation_fences_attempt(setup, monkeypatch):
    store, _, request, grant, _ = setup
    authority = admit(setup)
    original = authority.reserve
    def expire(port_req):
        result = original(port_req)
        monkeypatch.setattr("codexia_manual_agent.standalone_host.persistent_cognition.time.time", lambda: grant.expires_unix)
        return result
    monkeypatch.setattr(authority, "reserve", expire)
    transport = FakeTransport()
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, PersistentCognitionPort(authority, transport))
    assert authority.read_outcome(port_request(store, request)) is None
    assert transport.calls == 0

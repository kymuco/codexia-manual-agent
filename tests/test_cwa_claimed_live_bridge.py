from __future__ import annotations

import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

pytest.importorskip("chatgpt_web_adapter")

from test_g2_14_model_provider_cognition_port import _requested
from test_g2_cwa_durable_cognition import _runtime

from codexia_manual_agent.providers.cwa_claimed_live_bridge import ClaimedCwaLiveBridge
from codexia_manual_agent.providers.cwa_durable_cognition import (
    DispatchJournal,
    DurableCwaCognitionPort,
)
from codexia_manual_agent.reconciliation.claimed_outcome import ClaimedOutcomeAdmission
from codexia_manual_agent.reconciliation.experimental_claim_gate import (
    install_experimental_claim_gate,
)
from codexia_manual_agent.reconciliation.outcome_write_quarantine import (
    install_outcome_write_quarantine,
)
from codexia_manual_agent.reconciliation.provider_claim_index import (
    ProviderResultClaimIndex,
    ProviderResultIdentity,
)
from codexia_manual_agent.role_core import (
    COGNITION_HANDOFF_ADMITTED_EVENT,
    CognitionOutcome,
    CognitionTransportPortError,
    RoleRunState,
)
from codexia_manual_agent.work_core import SqliteWorkStore
from tools.dw_g2_cwa_supervisor_v0 import inspect_handoff


def _identity(_handoff, observation):
    return ProviderResultIdentity(
        "chatgpt",
        "synthetic-account",
        observation.conversation_id,
        observation.assistant_message_id,
    )


def _fixture(tmp_path, monkeypatch, send, *, verifier=None, attestor=_identity):
    runtime = _runtime(monkeypatch, send)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)
    index = ProviderResultClaimIndex.create_in_work_store(store)
    ClaimedOutcomeAdmission(store, index)
    install_outcome_write_quarantine(store)
    install_experimental_claim_gate(store)
    journal = DispatchJournal(tmp_path / "journal.sqlite")
    port = DurableCwaCognitionPort(
        runtime,
        journal,
        conversation_id="synthetic-chat",
        response_verifier=verifier or (lambda *_: None),
    )
    bridge = ClaimedCwaLiveBridge(
        store, journal=journal, index=index, identity_attestor=attestor
    )
    return store, work, request, port, bridge, journal


def _identity_event(hook):
    hook(
        {
            "conversation_id": "synthetic-chat",
            "user_message_id": "synthetic-user",
            "parent_message_id": "synthetic-parent",
            "temporary": False,
        }
    )


def _response():
    return SimpleNamespace(
        text="synthetic answer",
        conversation=SimpleNamespace(
            conversation_id="synthetic-chat",
            message_id="synthetic-response",
            parent_message_id="synthetic-response",
            finish_reason="stop",
        ),
        request=None,
        metrics=None,
    )


def test_live_success_claims_and_admits_once_without_second_post(tmp_path, monkeypatch):
    sends, checks, attests = [], [], []

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        _identity_event(on_dispatch_identity)
        sends.append(1)
        return _response()

    def attest(handoff, observation):
        attests.append(1)
        return _identity(handoff, observation)

    store, work, request, port, bridge, journal = _fixture(
        tmp_path,
        monkeypatch,
        send,
        verifier=lambda *_: checks.append(1),
        attestor=attest,
    )
    assert bridge.dispatch_once(request, port).state is RoleRunState.COMPLETED
    assert bridge.dispatch_once(request, port).state is RoleRunState.COMPLETED
    assert sends == checks == attests == [1]
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute(
            "SELECT count(*) FROM provider_result_claim_v1"
        ).fetchone() == (1,)
        assert db.execute(
            "SELECT count(*) FROM g2_claimed_outcome_link_v1"
        ).fetchone() == (1,)
    report = inspect_handoff(
        work_store=store.path, journal=journal.path, work_id=work.work_id
    )
    assert (
        report["response_observation_saved"]
        and not report["transport_failure_recorded"]
    )


def test_verifier_cannot_admit_before_port_returns(tmp_path, monkeypatch):
    context, denied = {}, []

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        _identity_event(on_dispatch_identity)
        return _response()

    def verify(*_):
        with pytest.raises(RuntimeError, match="external callbacks or readbacks"):
            context["bridge"].record_outcome(
                CognitionOutcome.succeeded(
                    context["request"], output_text="synthetic answer"
                ),
                port_id=context["port"].port_id,
            )
        denied.append(1)

    _, _, request, port, bridge, _ = _fixture(
        tmp_path, monkeypatch, send, verifier=verify
    )
    context.update(request=request, port=port, bridge=bridge)
    assert bridge.dispatch_once(request, port).state is RoleRunState.COMPLETED
    assert denied == [1]


def test_timeout_stays_pending_with_failure_evidence_and_no_retry(
    tmp_path, monkeypatch
):
    sends = []

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        _identity_event(on_dispatch_identity)
        sends.append(1)
        raise TimeoutError("private synthetic exception")

    store, work, request, port, bridge, journal = _fixture(tmp_path, monkeypatch, send)
    with pytest.raises(CognitionTransportPortError):
        bridge.dispatch_once(request, port)
    assert bridge.dispatch_once(request, port).state is RoleRunState.REQUESTED
    assert sends == [1]
    report = inspect_handoff(
        work_store=store.path, journal=journal.path, work_id=work.work_id
    )
    assert (
        report["transport_failure_recorded"]
        and not report["response_observation_saved"]
    )
    assert report["role_state"] == "requested" and not report["automatic_replay"]
    assert report["transport_failure"]["category"] == "TimeoutError"
    assert "private synthetic exception" not in str(report)
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute(
            "SELECT count(*) FROM provider_result_claim_v1"
        ).fetchone() == (0,)
        assert db.execute(
            "SELECT count(*) FROM g2_claimed_outcome_link_v1"
        ).fetchone() == (0,)
    with closing(sqlite3.connect(journal.path)) as db, db:
        db.execute(
            "UPDATE cwa_dispatch_failure_v1 SET error_category='private', request_stage='sensitive'"
        )
    safe_report = inspect_handoff(
        work_store=store.path, journal=journal.path, work_id=work.work_id
    )
    assert safe_report["transport_failure"] == {"category": "other", "stage": "unknown"}
    assert "private" not in str(safe_report) and "sensitive" not in str(safe_report)


def test_failed_response_verification_stays_pending_with_saved_observation(
    tmp_path, monkeypatch
):
    sends = []

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        _identity_event(on_dispatch_identity)
        sends.append(1)
        return _response()

    def reject(*_):
        raise ValueError("private verification details")

    store, work, request, port, bridge, journal = _fixture(
        tmp_path, monkeypatch, send, verifier=reject
    )
    with pytest.raises(CognitionTransportPortError):
        bridge.dispatch_once(request, port)
    assert bridge.dispatch_once(request, port).state is RoleRunState.REQUESTED
    assert sends == [1]
    report = inspect_handoff(
        work_store=store.path, journal=journal.path, work_id=work.work_id
    )
    assert report["response_observation_saved"] and report["transport_failure_recorded"]
    assert "private verification details" not in str(report)
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute(
            "SELECT count(*) FROM provider_result_claim_v1"
        ).fetchone() == (0,)


def test_failure_diagnostics_unavailable_does_not_authorize_replay(
    tmp_path, monkeypatch
):
    sends = []

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        _identity_event(on_dispatch_identity)
        sends.append(1)
        raise TimeoutError("private error")

    store, work, request, port, bridge, journal = _fixture(tmp_path, monkeypatch, send)

    def fail_journal(*_args):
        raise OSError("diagnostics unavailable")

    monkeypatch.setattr(journal, "record_failure", fail_journal)
    with pytest.raises(CognitionTransportPortError):
        bridge.dispatch_once(request, port)
    assert bridge.dispatch_once(request, port).state is RoleRunState.REQUESTED
    assert sends == [1]
    report = inspect_handoff(
        work_store=store.path, journal=journal.path, work_id=work.work_id
    )
    assert (
        not report["transport_failure_recorded"] and report["role_state"] == "requested"
    )


def test_unverified_identity_stays_pending_and_cannot_replay(tmp_path, monkeypatch):
    sends = []

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        _identity_event(on_dispatch_identity)
        sends.append(1)
        return _response()

    def bad_attestor(_handoff, _observation):
        return ProviderResultIdentity(
            "chatgpt", "synthetic-account", "other-chat", "synthetic-response"
        )

    store, work, request, port, bridge, journal = _fixture(
        tmp_path, monkeypatch, send, attestor=bad_attestor
    )
    with pytest.raises(ValueError, match="attestor"):
        bridge.dispatch_once(request, port)
    assert bridge.dispatch_once(request, port).state is RoleRunState.REQUESTED
    assert sends == [1]
    report = inspect_handoff(
        work_store=store.path, journal=journal.path, work_id=work.work_id
    )
    assert report["response_observation_saved"] and not report["result_admission"]
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute(
            "SELECT count(*) FROM provider_result_claim_v1"
        ).fetchone() == (0,)


@pytest.mark.parametrize("complete_loss", [False, True])
def test_gate_loss_after_post_rejects_result_and_keeps_claim(
    tmp_path, monkeypatch, complete_loss
):
    sends = []
    database = tmp_path / "work.sqlite"

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        _identity_event(on_dispatch_identity)
        sends.append(1)
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("DROP TRIGGER g2_quarantine_outcome_delete")
            if complete_loss:
                db.execute("DROP TRIGGER g2_quarantine_outcome_insert")
                db.execute("DROP TRIGGER g2_quarantine_outcome_update")
                db.execute("DROP TABLE g2_experimental_claim_gate_v1")
        return _response()

    store, work, request, port, bridge, journal = _fixture(tmp_path, monkeypatch, send)
    with pytest.raises(ValueError, match="claim gate"):
        bridge.dispatch_once(request, port)
    with pytest.raises(ValueError, match="claim gate"):
        bridge.dispatch_once(request, port)
    assert sends == [1]
    assert (
        inspect_handoff(
            work_store=store.path, journal=journal.path, work_id=work.work_id
        )["role_state"]
        == "requested"
    )
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute(
            "SELECT count(*) FROM provider_result_claim_v1"
        ).fetchone() == (1,)
        assert db.execute(
            "SELECT count(*) FROM g2_claimed_outcome_link_v1"
        ).fetchone() == (0,)


def test_bridge_refuses_external_or_recovered_outcome(tmp_path, monkeypatch):
    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        raise AssertionError("must not dispatch")

    store, work, request, port, bridge, _ = _fixture(tmp_path, monkeypatch, send)
    with pytest.raises(RuntimeError, match="external callbacks or readbacks"):
        bridge.record_outcome(
            CognitionOutcome.succeeded(request, output_text="synthetic"),
            port_id=port.port_id,
        )
    assert not any(
        event.kind == "role.completed" for event in store.events(work.work_id)
    )


def test_missing_gate_is_rejected_before_any_handoff_or_send(tmp_path, monkeypatch):
    sends = []

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        sends.append(1)
        return _response()

    runtime = _runtime(monkeypatch, send)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, _ = _requested(store)
    index = ProviderResultClaimIndex.create_in_work_store(store)
    ClaimedOutcomeAdmission(store, index)
    journal = DispatchJournal(tmp_path / "journal.sqlite")
    DurableCwaCognitionPort(runtime, journal, response_verifier=lambda *_: None)
    with pytest.raises(ValueError, match="claim gate"):
        ClaimedCwaLiveBridge(
            store, journal=journal, index=index, identity_attestor=_identity
        )
    assert not sends
    assert not any(
        event.kind == COGNITION_HANDOFF_ADMITTED_EVENT
        for event in store.events(work.work_id)
    )

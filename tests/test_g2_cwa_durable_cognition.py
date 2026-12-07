"""Offline contract tests for the opt-in CWA durable Gen2 port."""

import hashlib
import sqlite3
import subprocess
import sys
from contextlib import closing
from types import SimpleNamespace

import pytest

pytest.importorskip("chatgpt_web_adapter")
from chatgpt_web_adapter import BrowserlessHTTPClient
from test_g2_14_model_provider_cognition_port import _requested

from codexia_manual_agent.providers.chatgpt_http import ChatGPTHttpProvider
from codexia_manual_agent.providers.cwa_durable_cognition import (
    DispatchAlreadyAdmitted,
    DispatchJournal,
    DurableCwaCognitionPort,
)
from codexia_manual_agent.role_core import (
    CognitionPortRequest,
    CognitionTransportBridge,
    CognitionTransportPortError,
    RoleRunState,
    project_cognition_handoff,
)
from codexia_manual_agent.work_core import SqliteWorkStore


def _runtime(monkeypatch, send):
    client = object.__new__(BrowserlessHTTPClient)
    monkeypatch.setattr(BrowserlessHTTPClient, "send", send)
    monkeypatch.setattr(ChatGPTHttpProvider, "preflight_read_only", lambda self: None)
    return client


def test_persists_handoff_before_send_and_does_not_retry(tmp_path, monkeypatch):
    journal = DispatchJournal(tmp_path / "journal.sqlite")
    calls = []

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "synthetic-chat",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
        with closing(sqlite3.connect(journal.path)) as db:
            row = db.execute(
                "SELECT stage,user_message_id FROM cwa_dispatch_identity_v1"
            ).fetchone()
        assert row == ("identity_saved", "synthetic-user")
        calls.append(1)
        raise TimeoutError("synthetic uncertain")

    runtime = _runtime(monkeypatch, send)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)
    port = DurableCwaCognitionPort(runtime, journal, response_verifier=lambda *_: None)
    bridge = CognitionTransportBridge(store)
    with pytest.raises(CognitionTransportPortError):
        bridge.dispatch_once(request, port)
    assert calls == [1]
    assert (
        CognitionTransportBridge(SqliteWorkStore(store.path))
        .dispatch_once(request, port)
        .state
        is RoleRunState.REQUESTED
    )
    handoff = project_cognition_handoff(store.events(work.work_id), request.request_id)
    with pytest.raises(DispatchAlreadyAdmitted):
        port.complete(CognitionPortRequest(handoff=handoff, request=request))
    assert calls == [1]
    assert b"artifact=A; evidence=B" not in journal.path.read_bytes()


def test_verification_is_required_before_role_result(tmp_path, monkeypatch):
    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "synthetic-chat",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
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

    runtime = _runtime(monkeypatch, send)
    journal = DispatchJournal(tmp_path / "journal.sqlite")
    with pytest.raises(TypeError, match="verifier"):
        DurableCwaCognitionPort(runtime, journal)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)

    def reject(*_):
        raise ValueError("unverified")

    port = DurableCwaCognitionPort(runtime, journal, response_verifier=reject)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, port)
    assert not any(e.kind == "role.completed" for e in store.events(work.work_id))
    handoff = project_cognition_handoff(store.events(work.work_id), request.request_id)
    observation = DispatchJournal.open_existing_read_only(
        journal.path
    ).lookup_response_observation(handoff.handoff_id)
    assert observation.conversation_id == "synthetic-chat"
    assert observation.assistant_message_id == "synthetic-response"
    assert (
        observation.response_sha256 == hashlib.sha256(b"synthetic answer").hexdigest()
    )
    assert "synthetic-response" not in repr(observation)
    assert b"synthetic answer" not in journal.path.read_bytes()
    from tools.dw_g2_cwa_supervisor_v0 import inspect_handoff

    report = inspect_handoff(
        work_store=store.path, journal=journal.path, work_id=work.work_id
    )
    assert report["response_observation_saved"] is True
    assert report["result_admission"] is False
    assert "synthetic-response" not in str(report) and "synthetic answer" not in str(
        report
    )


def test_failed_observation_blocks_admission_without_second_send(tmp_path, monkeypatch):
    calls, verified = [], []

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "synthetic-chat",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
        calls.append(1)
        return SimpleNamespace(
            text="synthetic answer",
            request=None,
            metrics=None,
            conversation=SimpleNamespace(
                conversation_id="synthetic-chat", message_id="synthetic-response"
            ),
        )

    runtime = _runtime(monkeypatch, send)
    journal = DispatchJournal(tmp_path / "journal.sqlite")
    monkeypatch.setattr(
        journal,
        "observe_response",
        lambda *_: (_ for _ in ()).throw(OSError("synthetic")),
    )
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)
    port = DurableCwaCognitionPort(
        runtime, journal, response_verifier=lambda *_: verified.append(1)
    )
    bridge = CognitionTransportBridge(store)
    with pytest.raises(CognitionTransportPortError):
        bridge.dispatch_once(request, port)
    bridge.dispatch_once(request, port)
    assert calls == [1] and not verified
    assert not any(e.kind == "role.completed" for e in store.events(work.work_id))


def test_response_observation_rejects_different_conversation(tmp_path, monkeypatch):
    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "original-chat",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
        return SimpleNamespace(
            text="synthetic answer",
            request=None,
            metrics=None,
            conversation=SimpleNamespace(
                conversation_id="other-chat", message_id="synthetic-response"
            ),
        )

    runtime = _runtime(monkeypatch, send)
    journal = DispatchJournal(tmp_path / "journal.sqlite")
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)
    port = DurableCwaCognitionPort(runtime, journal, response_verifier=lambda *_: None)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, port)
    handoff = project_cognition_handoff(store.events(work.work_id), request.request_id)
    assert journal.lookup_response_observation(handoff.handoff_id) is None
    assert not any(e.kind == "role.completed" for e in store.events(work.work_id))


def test_response_observation_survives_abrupt_exit_before_verification(tmp_path):
    path = tmp_path / "journal.sqlite"
    script = """
import os,sys
from types import SimpleNamespace
from codexia_manual_agent.providers.cwa_durable_cognition import DispatchJournal
j=DispatchJournal(sys.argv[1])
h=SimpleNamespace(handoff_id='handoff',handoff_digest='digest',request_id='request',work_id='work')
j.reserve(h)
j.save_identity(h,{'conversation_id':'chat','user_message_id':'user','parent_message_id':'parent','temporary':False})
j.observe_response(h,SimpleNamespace(text='synthetic private response',conversation=SimpleNamespace(conversation_id='chat',message_id='assistant')))
os._exit(23)
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", script, str(path)],
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 23
    observation = DispatchJournal.open_existing_read_only(
        path
    ).lookup_response_observation("handoff")
    assert observation.assistant_message_id == "assistant"
    assert (
        observation.response_sha256
        == hashlib.sha256(b"synthetic private response").hexdigest()
    )
    assert b"synthetic private response" not in path.read_bytes()


def test_reading_legacy_journal_does_not_create_observation_table(tmp_path):
    path = tmp_path / "legacy.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE cwa_dispatch_identity_v1 (handoff_id TEXT)")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    reader = DispatchJournal.open_existing_read_only(path)
    assert reader.lookup_response_observation("handoff") is None
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_wrong_cwa_implementation_rejected(tmp_path):
    with pytest.raises(TypeError, match="Direct HTTP"):
        DurableCwaCognitionPort(
            object(),
            DispatchJournal(tmp_path / "journal.sqlite"),
            response_verifier=lambda *_: None,
        )


def test_changed_chat_stops_before_fake_post(tmp_path, monkeypatch):
    calls = []

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "wrong-chat",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
        calls.append(1)

    runtime = _runtime(monkeypatch, send)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)
    journal = DispatchJournal(tmp_path / "journal.sqlite")
    port = DurableCwaCognitionPort(
        runtime,
        journal,
        conversation_id="expected-chat",
        response_verifier=lambda *_: None,
    )
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, port)
    assert calls == []
    with closing(sqlite3.connect(journal.path)) as db:
        assert db.execute(
            "SELECT stage,user_message_id FROM cwa_dispatch_identity_v1"
        ).fetchone() == ("admitted", None)
    assert not any(e.kind == "role.completed" for e in store.events(work.work_id))


def test_interpreter_opt_in_requires_both_flags(tmp_path, monkeypatch):
    from tools import dw_chat_plan_v1, dw_chatgpt_http_bootstrap_v0

    monkeypatch.setattr(
        dw_chatgpt_http_bootstrap_v0, "_assert_cwa_source", lambda _: None
    )
    auth = tmp_path / "fake-auth"
    auth.touch()
    args = SimpleNamespace(
        cwa_root=str(tmp_path),
        auth_file=str(auth),
        model="gpt-6",
        reasoning_effort="high",
        dispatch_journal=str(tmp_path / "journal.sqlite"),
        dispatch_conversation=None,
    )
    with pytest.raises(ValueError, match="must be provided together"):
        dw_chat_plan_v1._port(args)
    assert not (tmp_path / "journal.sqlite").exists()


def test_interpreter_opt_in_selects_durable_port(tmp_path, monkeypatch):
    from tools import dw_chat_plan_v1, dw_chatgpt_http_bootstrap_v0

    monkeypatch.setattr(
        dw_chatgpt_http_bootstrap_v0, "_assert_cwa_source", lambda _: None
    )
    monkeypatch.setattr(BrowserlessHTTPClient, "__init__", lambda self, **kwargs: None)
    auth = tmp_path / "fake-auth"
    auth.touch()
    args = SimpleNamespace(
        cwa_root=None,
        auth_file=str(auth),
        model="gpt-6",
        reasoning_effort="high",
        dispatch_journal=str(tmp_path / "journal.sqlite"),
        dispatch_conversation="synthetic-chat",
    )
    port = dw_chat_plan_v1._port(args)
    assert isinstance(port, DurableCwaCognitionPort)
    assert port.port_id == "model-provider:chatgpt-http-durable-experimental"


def test_journal_readback_keeps_identity_out_of_repr(tmp_path, monkeypatch):
    journal = DispatchJournal(tmp_path / "journal.sqlite")

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "synthetic-chat",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
        raise TimeoutError("synthetic")

    runtime = _runtime(monkeypatch, send)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)
    port = DurableCwaCognitionPort(runtime, journal, response_verifier=lambda *_: None)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, port)
    handoff = project_cognition_handoff(store.events(work.work_id), request.request_id)
    found = journal.lookup(handoff.handoff_id)
    assert found.stage == "identity_saved"
    assert found.user_message_id == "synthetic-user"
    assert found.conversation_id == "synthetic-chat"
    assert "synthetic-user" not in repr(found)
    assert journal.lookup("not-present") is None


def test_successful_verifier_runs_before_role_completion(tmp_path, monkeypatch):
    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "synthetic-chat",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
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

    runtime = _runtime(monkeypatch, send)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)

    def verify(_provider, response):
        assert response.text == "synthetic answer"
        assert not any(e.kind == "role.completed" for e in store.events(work.work_id))

    port = DurableCwaCognitionPort(
        runtime, DispatchJournal(tmp_path / "journal.sqlite"), response_verifier=verify
    )
    assert (
        CognitionTransportBridge(store).dispatch_once(request, port).state
        is RoleRunState.COMPLETED
    )


def test_readback_finds_exact_response_without_admission(tmp_path, monkeypatch):
    from codexia_manual_agent.providers.cwa_durable_cognition import observe_cwa_handoff

    journal = DispatchJournal(tmp_path / "journal.sqlite")

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "synthetic-chat",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
        raise TimeoutError("uncertain")

    runtime = _runtime(monkeypatch, send)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)
    port = DurableCwaCognitionPort(runtime, journal, response_verifier=lambda *_: None)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, port)
    handoff = project_cognition_handoff(store.events(work.work_id), request.request_id)

    def node(mid, parent, role, text, **extra):
        return {
            "id": mid,
            "parent": parent,
            "message": {
                "id": mid,
                "author": {"role": role},
                "content": {"content_type": "text", "parts": [text]},
                **extra,
            },
        }

    payload = {
        "current_node": "answer",
        "mapping": {
            "synthetic-parent": node("synthetic-parent", None, "assistant", "previous"),
            "synthetic-user": node("synthetic-user", "synthetic-parent", "user", "synthetic prompt"),
            "answer": node(
                "answer",
                "synthetic-user",
                "assistant",
                "synthetic result",
                end_turn=True,
                channel="final",
                metadata={"finish_details": {"type": "stop"}},
            ),
        },
    }
    monkeypatch.setattr(runtime, "_get_conversation_payload", lambda cid: payload)
    observation = observe_cwa_handoff(runtime, journal, handoff)
    assert observation.assistant_message_id == "answer"
    assert observation.text == "synthetic result"
    assert "synthetic result" not in repr(observation)
    assert not any(e.kind == "role.completed" for e in store.events(work.work_id))
    payload["mapping"]["answer"]["message"]["end_turn"] = False
    assert observe_cwa_handoff(runtime, journal, handoff) is None
    payload["mapping"]["answer"]["message"]["end_turn"] = True
    payload["mapping"]["synthetic-parent"]["message"]["id"] = "wrong-parent"
    assert observe_cwa_handoff(runtime, journal, handoff) is None


def test_readback_rejects_changed_local_handoff_binding(tmp_path, monkeypatch):
    from codexia_manual_agent.providers.cwa_durable_cognition import observe_cwa_handoff

    journal = DispatchJournal(tmp_path / "journal.sqlite")

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "synthetic-chat",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
        raise TimeoutError("uncertain")

    runtime = _runtime(monkeypatch, send)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)
    port = DurableCwaCognitionPort(runtime, journal, response_verifier=lambda *_: None)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, port)
    handoff = project_cognition_handoff(store.events(work.work_id), request.request_id)
    with closing(sqlite3.connect(journal.path)) as db, db:
        db.execute("UPDATE cwa_dispatch_identity_v1 SET handoff_digest=?", ("0" * 64,))
    with pytest.raises(ValueError, match="does not match handoff"):
        observe_cwa_handoff(runtime, journal, handoff)


def test_interpreter_never_dispatches_into_source_chat():
    from tools import dw_chat_plan_v1

    source = "00000000-0000-4000-8000-000000000001"
    args = SimpleNamespace(dispatch_conversation=source)
    with pytest.raises(ValueError, match="differ from source"):
        dw_chat_plan_v1._require_distinct_dispatch_chat(args, source)
    args.dispatch_conversation = "https://chatgpt.com/c/" + source
    with pytest.raises(ValueError, match="canonical UUID"):
        dw_chat_plan_v1._require_distinct_dispatch_chat(args, source)
    args.dispatch_conversation = "00000000-0000-4000-8000-000000000002"
    dw_chat_plan_v1._require_distinct_dispatch_chat(args, source)


def test_journal_reservation_survives_process_exit(tmp_path):
    import subprocess
    import sys

    path = tmp_path / "journal.sqlite"
    script = """
from types import SimpleNamespace
from codexia_manual_agent.providers.cwa_durable_cognition import DispatchJournal
import os,sys
h=SimpleNamespace(handoff_id="synthetic-h",handoff_digest="synthetic-d",request_id="synthetic-r",work_id="synthetic-w")
DispatchJournal(sys.argv[1]).reserve(h)
os._exit(0)
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", script, str(path)],
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0
    journal = DispatchJournal(path)
    handoff = SimpleNamespace(
        handoff_id="synthetic-h",
        handoff_digest="synthetic-d",
        request_id="synthetic-r",
        work_id="synthetic-w",
    )
    with pytest.raises(DispatchAlreadyAdmitted):
        journal.reserve(handoff)
    assert journal.lookup("synthetic-h").stage == "admitted"


def test_concurrent_journal_reservation_allows_one(tmp_path):
    import threading

    journal = DispatchJournal(tmp_path / "journal.sqlite")
    handoff = SimpleNamespace(
        handoff_id="synthetic-h",
        handoff_digest="synthetic-d",
        request_id="synthetic-r",
        work_id="synthetic-w",
    )
    barrier = threading.Barrier(2)
    outcomes = []

    def reserve():
        barrier.wait()
        try:
            journal.reserve(handoff)
            outcomes.append("admitted")
        except DispatchAlreadyAdmitted:
            outcomes.append("blocked")

    threads = [threading.Thread(target=reserve) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(8)
    assert all(not thread.is_alive() for thread in threads)
    assert sorted(outcomes) == ["admitted", "blocked"]


def test_preflight_failure_does_not_create_handoff_or_journal_admission(
    tmp_path, monkeypatch
):
    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        raise AssertionError("send must not run")

    runtime = _runtime(monkeypatch, send)

    def fail(_provider):
        raise RuntimeError("synthetic preflight failure")

    monkeypatch.setattr(ChatGPTHttpProvider, "preflight_read_only", fail)
    journal = DispatchJournal(tmp_path / "journal.sqlite")
    port = DurableCwaCognitionPort(runtime, journal, response_verifier=lambda *_: None)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)
    with pytest.raises(RuntimeError, match="preflight failure"):
        CognitionTransportBridge(store).dispatch_once(request, port)
    assert not any("handoff-admitted" in e.kind for e in store.events(work.work_id))
    with closing(sqlite3.connect(journal.path)) as db:
        assert (
            db.execute("SELECT count(*) FROM cwa_dispatch_identity_v1").fetchone()[0]
            == 0
        )


def test_observer_is_read_only_and_redacted(tmp_path, monkeypatch):
    import hashlib

    from tools import dw_g2_cwa_supervisor_v0 as supervisor

    journal = DispatchJournal(tmp_path / "journal.sqlite")

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "synthetic-chat",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
        raise TimeoutError("uncertain")

    runtime = _runtime(monkeypatch, send)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)
    port = DurableCwaCognitionPort(runtime, journal, response_verifier=lambda *_: None)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, port)
    paths = (store.path, journal.path)
    before = [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
    report = supervisor.inspect_handoff(
        work_store=store.path,
        journal=journal.path,
        work_id=work.work_id,
        request_id=request.request_id,
    )
    after = [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
    assert before == after
    assert report["role_state"] == "requested"
    assert report["journal_state"] == "identity_saved"
    assert report["observation"] == "not_requested"
    assert report["automatic_replay"] is False and report["result_admission"] is False
    assert "synthetic-user" not in str(report) and "synthetic-chat" not in str(report)
    assert (
        supervisor.inspect_handoff(
            work_store=store.path, journal=journal.path, work_id=work.work_id
        )
        == report
    )
    readonly = DispatchJournal.open_existing_read_only(journal.path)
    handoff = project_cognition_handoff(store.events(work.work_id), request.request_id)
    with pytest.raises(PermissionError):
        readonly.reserve(handoff)


def test_read_only_journal_refuses_missing_or_unrelated_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        DispatchJournal.open_existing_read_only(tmp_path / "missing.sqlite")
    path = tmp_path / "other.sqlite"
    with closing(sqlite3.connect(path)):
        pass
    with pytest.raises(ValueError, match="schema"):
        DispatchJournal.open_existing_read_only(path)


def test_durable_dispatch_rejects_wrong_revision(monkeypatch):
    import importlib.metadata
    import json

    from tools import dw_chat_plan_v1

    class FakeDistribution:
        def read_text(self, name):
            return json.dumps({"vcs_info": {"vcs": "git", "commit_id": "old"}})

    monkeypatch.setattr(
        importlib.metadata, "distribution", lambda _: FakeDistribution()
    )
    with pytest.raises(ValueError, match="commit"):
        dw_chat_plan_v1._assert_pinned_dispatch_cwa()


def test_durable_dispatch_rejects_mixed_source_import(monkeypatch, tmp_path):
    import importlib.metadata
    import json

    from tools import dw_chat_plan_v1

    class FakeDistribution:
        def read_text(self, name):
            return json.dumps(
                {
                    "vcs_info": {
                        "vcs": "git",
                        "commit_id": "a99e6df6317651649e6b3cad601c6ea4ec8604f6",
                    }
                }
            )

        def locate_file(self, name):
            return tmp_path / name

    monkeypatch.setattr(
        importlib.metadata, "distribution", lambda _: FakeDistribution()
    )
    with pytest.raises(ValueError, match="does not match"):
        dw_chat_plan_v1._assert_pinned_dispatch_cwa()


def test_interpreter_cli_opt_in_runs_through_durable_port(
    tmp_path, monkeypatch, capsys
):
    import json

    from test_dw5_semantic_chat_plan_v1 import _plan, _source

    from tools import dw_chat_plan_v1, dw_chatgpt_http_bootstrap_v0

    source = _source()
    calls = []

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "22222222-2222-4222-8222-222222222222",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
        calls.append(1)
        return SimpleNamespace(
            text=json.dumps(_plan(source)),
            conversation=SimpleNamespace(
                conversation_id="22222222-2222-4222-8222-222222222222",
                message_id="synthetic-response",
                parent_message_id="synthetic-response",
                finish_reason="stop",
            ),
            request=None,
            metrics=None,
        )

    _runtime(monkeypatch, send)
    monkeypatch.setattr(BrowserlessHTTPClient, "__init__", lambda self, **kwargs: None)
    monkeypatch.setattr(dw_chat_plan_v1, "_source_from_message", lambda *_: source)
    monkeypatch.setattr(dw_chat_plan_v1, "_read_port", lambda *_: None)
    monkeypatch.setattr(dw_chat_plan_v1, "_confirm_send", lambda: None)
    monkeypatch.setattr(
        dw_chatgpt_http_bootstrap_v0, "_verify_canonical", lambda *_: None
    )
    auth = tmp_path / "fake-auth"
    auth.touch()
    journal = tmp_path / "journal.sqlite"
    code = dw_chat_plan_v1.main(
        [
            "--store",
            str(tmp_path / "work.sqlite"),
            "plan",
            "--project",
            source.project,
            "--repo",
            source.repo,
            "--conversation",
            source.conversation_id,
            "--workspace",
            str(tmp_path),
            "--auth-file",
            str(auth),
            "--send",
            "--dispatch-journal",
            str(journal),
            "--dispatch-conversation",
            "22222222-2222-4222-8222-222222222222",
        ]
    )
    output = capsys.readouterr()
    assert code == 0, output.err
    assert calls == [1]
    with closing(sqlite3.connect(journal)) as db:
        assert db.execute(
            "SELECT stage, conversation_id FROM cwa_dispatch_identity_v1"
        ).fetchone() == ("identity_saved", "22222222-2222-4222-8222-222222222222")


def test_storage_failure_stops_before_send_and_keeps_fence(tmp_path, monkeypatch):
    calls = []

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "synthetic-chat",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
        calls.append(1)

    runtime = _runtime(monkeypatch, send)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)
    journal = DispatchJournal(tmp_path / "journal.sqlite")

    def fail(*args, **kwargs):
        raise OSError("synthetic storage failure")

    monkeypatch.setattr(journal, "save_identity", fail)
    port = DurableCwaCognitionPort(runtime, journal, response_verifier=lambda *_: None)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, port)
    assert calls == []
    with closing(sqlite3.connect(journal.path)) as db:
        assert db.execute(
            "SELECT stage,user_message_id FROM cwa_dispatch_identity_v1"
        ).fetchone() == ("admitted", None)
        assert db.execute(
            "SELECT error_category FROM cwa_dispatch_failure_v1"
        ).fetchone() == ("OSError",)
    assert not any(e.kind == "role.completed" for e in store.events(work.work_id))


def test_failure_diagnostics_exclude_exception_content(tmp_path, monkeypatch):
    from chatgpt_web_adapter.exceptions import RequestError

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        raise RequestError(
            "SYNTHETIC_PRIVATE_TOKEN", request_stage="conversation_prepare"
        )

    runtime = _runtime(monkeypatch, send)
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    _, _, request = _requested(store)
    journal = DispatchJournal(tmp_path / "journal.sqlite")
    port = DurableCwaCognitionPort(runtime, journal, response_verifier=lambda *_: None)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, port)
    with closing(sqlite3.connect(journal.path)) as db:
        assert db.execute(
            "SELECT error_category,request_stage FROM cwa_dispatch_failure_v1"
        ).fetchone() == ("RequestError", "conversation_prepare")
    assert b"SYNTHETIC_PRIVATE_TOKEN" not in journal.path.read_bytes()


def test_observer_does_not_guess_when_no_handoff_exists(tmp_path):
    from tools import dw_g2_cwa_supervisor_v0 as supervisor

    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, _ = _requested(store)
    journal = DispatchJournal(tmp_path / "journal.sqlite")
    with pytest.raises(ValueError, match="exact request ID"):
        supervisor.inspect_handoff(
            work_store=store.path, journal=journal.path, work_id=work.work_id
        )


@pytest.mark.parametrize("matching", [True, False])
def test_existing_canonical_verifier_gates_actual_durable_port(
    tmp_path, monkeypatch, matching
):
    from chatgpt_web_adapter import ChatMessage

    from tools.dw_chatgpt_http_bootstrap_v0 import _verify_canonical

    def send(self, prompt, *, on_dispatch_identity, **kwargs):
        on_dispatch_identity(
            {
                "conversation_id": "synthetic-chat",
                "user_message_id": "synthetic-user",
                "parent_message_id": "synthetic-parent",
                "temporary": False,
            }
        )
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

    runtime = _runtime(monkeypatch, send)
    runtime.get_messages = lambda *args, **kwargs: [
        ChatMessage(
            node_id="node",
            message_id="synthetic-response",
            role="assistant",
            text="synthetic answer" if matching else "different",
        )
    ]
    store = SqliteWorkStore(tmp_path / "work.sqlite")
    work, _, request = _requested(store)
    port = DurableCwaCognitionPort(
        runtime,
        DispatchJournal(tmp_path / "journal.sqlite"),
        response_verifier=_verify_canonical,
    )
    if matching:
        assert (
            CognitionTransportBridge(store).dispatch_once(request, port).state
            is RoleRunState.COMPLETED
        )
    else:
        with pytest.raises(CognitionTransportPortError):
            CognitionTransportBridge(store).dispatch_once(request, port)
        assert not any(e.kind == "role.completed" for e in store.events(work.work_id))

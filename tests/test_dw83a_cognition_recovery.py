"""Offline recovery tests using real ledger, journal and Gen2 chronology."""
import json

import pytest

from codexia_manual_agent.role_core import CognitionTransportBridge, CognitionTransportPortError, RoleRunState
from codexia_manual_agent.standalone_host.persistent_cognition import (
    PersistentCognitionPort, SingleTurnCognitionAuthority,
)
from codexia_manual_agent.work_core import SqliteWorkStore, WorkEvent
from tools import dw6_supervised_send_v1 as supervised
from tools.dw83a_cognition_recovery_v1 import reconcile
from test_dw83a_persistent_cognition import setup, port_request, admit
from test_dw83a_supervisor_cognition import compose


def interrupt(setup, monkeypatch, tmp_path, *, fault=None, after_receipt=False):
    store, _, request, grant, path = setup
    authority, fake, transport = compose(setup, monkeypatch, tmp_path, fault=fault)
    preflight = fake.preflight
    def real_baseline(args):
        return dict(preflight(args), model=args.model, effort=args.effort)
    monkeypatch.setattr(fake, 'preflight', real_baseline)
    class InterruptedPort(PersistentCognitionPort):
        def complete(self, pending):
            if after_receipt:
                super().complete(pending)
            else:
                admitted = self._authority.reserve(pending)
                from codexia_manual_agent.standalone_host.persistent_cognition import render_prompt
                self._transport.send_once(admitted, render_prompt(pending.request))
            raise RuntimeError('simulated process interruption')
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, InterruptedPort(authority, transport))
    reopened = SqliteWorkStore(store.path)
    authority = SingleTurnCognitionAuthority(path, reopened)
    journal, = tmp_path.glob('dw6_supervised_journals/gen2_cognition/*.jsonl')
    # Recovery must not even load a Supervisor, let alone launch a sender.
    monkeypatch.setattr(supervised, '_supervisor_from_file', lambda *_: pytest.fail('unexpected Supervisor load'))
    return reopened, authority, fake, journal


def test_recover_verified_journal_after_expiry(setup, monkeypatch, tmp_path):
    _, _, request, grant, _ = setup
    store, authority, fake, journal = interrupt(setup, monkeypatch, tmp_path)
    raw = journal.read_bytes()
    pending = port_request(store, request)
    assert authority.read_outcome(pending) is None
    monkeypatch.setattr('codexia_manual_agent.standalone_host.persistent_cognition.time.time', lambda: grant.expires_unix + 1)
    result = reconcile(store=store, request=request, authority=authority, client=fake)
    assert result.state is RoleRunState.COMPLETED and result.output_text == 'reply'
    receipt = authority.read_outcome(pending)
    assert receipt.outcome_id == result.terminal_event_id
    assert fake.spawns == 1 and fake.reads == 2
    assert journal.read_bytes() == raw
    n = store.snapshot(request.work_id).revision
    assert reconcile(store=store, request=request, authority=authority, client=fake) == result
    assert store.snapshot(request.work_id).revision == n and fake.reads == 2 and fake.spawns == 1


def test_existing_receipt_no_get(setup, monkeypatch, tmp_path):
    _, _, request, _, _ = setup
    store, authority, fake, journal = interrupt(setup, monkeypatch, tmp_path, after_receipt=True)
    receipt = authority.read_outcome(port_request(store, request))
    assert receipt is not None
    journal.unlink()  # simulates missing external journal after receipt persistence
    result = reconcile(store=store, request=request, authority=authority, client=None)
    assert result.terminal_event_id == receipt.outcome_id and fake.reads == fake.spawns == 1


@pytest.mark.parametrize('fault', ['ambiguous', 'missing_identity', 'wrong_ack', 'wrong_user', 'wrong_readback'])
def test_unverified_journal_or_readback_never_admitted(setup, monkeypatch, tmp_path, fault):
    _, _, request, _, _ = setup
    store, authority, fake, journal = interrupt(setup, monkeypatch, tmp_path, fault=fault)
    with pytest.raises(RuntimeError):
        reconcile(store=store, request=request, authority=authority, client=fake)
    assert authority.read_outcome(port_request(store, request)) is None
    assert fake.spawns == 1


@pytest.mark.parametrize('mutation', ['grant', 'handoff', 'request', 'prompt', 'model', 'ack', 'summary', 'order', 'partial', 'trailing', 'missing'])
def test_corrupt_journal_blocks_before_get(setup, monkeypatch, tmp_path, mutation):
    _, _, request, _, _ = setup
    store, authority, fake, journal = interrupt(setup, monkeypatch, tmp_path)
    events = [json.loads(x) for x in journal.read_bytes().splitlines()]
    fence = next(e for e in events if e['event']=='dw6_external_fence_committed')
    baseline = events[0]
    if mutation in ('grant','handoff','request'):
        fence[mutation+'_digest'] = '0'*64
    elif mutation == 'prompt':
        baseline['prompt_sha256'] = '0'*64
    elif mutation == 'model':
        baseline['model'] = 'other'
    elif mutation == 'ack':
        baseline['dispatch_ack_required'] = False
    elif mutation == 'summary':
        events.append(events[-1])
    elif mutation == 'order':
        events[0], events[1] = events[1], events[0]
    elif mutation == 'trailing':
        events.append({'event':'read_only_resumed'})
    if mutation == 'missing':
        journal.unlink()
    else:
        raw = ('\n'.join(json.dumps(e) for e in events)+'\n').encode()
        journal.write_bytes(raw[:-1] if mutation=='partial' else raw)
    with pytest.raises(RuntimeError):
        reconcile(store=store, request=request, authority=authority, client=fake)
    assert fake.reads == fake.spawns == 1
    assert authority.read_outcome(port_request(store, request)) is None


def test_journal_changes_during_readback(setup, monkeypatch, tmp_path):
    _, _, request, _, _ = setup
    store, authority, fake, journal = interrupt(setup, monkeypatch, tmp_path)
    get = fake.get_messages
    def change(*args, **kwargs):
        with journal.open('ab') as f:
            f.write(b'\n')
        return get(*args, **kwargs)
    monkeypatch.setattr(fake, 'get_messages', change)
    with pytest.raises(RuntimeError, match='JOURNAL_CHANGED'):
        reconcile(store=store, request=request, authority=authority, client=fake)
    assert authority.read_outcome(port_request(store, request)) is None


def test_frontier_changes_during_readback(setup, monkeypatch, tmp_path):
    _, work, request, _, _ = setup
    store, authority, fake, _ = interrupt(setup, monkeypatch, tmp_path)
    get = fake.get_messages
    def change(*args, **kwargs):
        snap = store.snapshot(work.work_id)
        store.append(work.work_id, expected_revision=snap.revision, event=WorkEvent.create(
            work_id=work.work_id, sequence=snap.revision+1, previous_event_digest=snap.last_event_digest,
            kind='test.interruption', payload={}))
        return get(*args, **kwargs)
    monkeypatch.setattr(fake, 'get_messages', change)
    with pytest.raises(RuntimeError, match='FRONTIER_MOVED'):
        reconcile(store=store, request=request, authority=authority, client=fake)
    assert authority.read_outcome(port_request(store, request)) is None


def test_no_reservation_no_get(setup):
    store, _, request, _, _ = setup
    authority = admit(setup)
    class HoldPort:
        port_id = PersistentCognitionPort.port_id
        def complete(self, request):
            return None
    CognitionTransportBridge(store).dispatch_once(request, HoldPort())
    with pytest.raises(RuntimeError, match='NO_MATCHING_RESERVATION'):
        reconcile(store=store, request=request, authority=authority, client=None)


def test_recovery_interrupted_after_receipt(setup, monkeypatch, tmp_path):
    _, _, request, _, _ = setup
    store, authority, fake, _ = interrupt(setup, monkeypatch, tmp_path)
    with monkeypatch.context() as mp:
        def fail(*args, **kwargs):
            raise RuntimeError('before core admission')
        mp.setattr(CognitionTransportBridge, 'record_outcome', fail)
        with pytest.raises(RuntimeError, match='before core'):
            reconcile(store=store, request=request, authority=authority, client=fake)
    receipt = authority.read_outcome(port_request(store, request))
    assert receipt is not None
    result = reconcile(store=store, request=request, authority=authority, client=None)
    assert result.terminal_event_id == receipt.outcome_id
    assert fake.spawns == 1 and fake.reads == 2

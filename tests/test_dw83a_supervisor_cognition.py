"""Real Gen2 + DW6 adapter, fake external Supervisor and canonical client only."""
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from codexia_manual_agent.role_core import CognitionTransportBridge, CognitionTransportPortError, RoleRunState
from codexia_manual_agent.standalone_host.persistent_cognition import PersistentCognitionPort, render_prompt
from codexia_manual_agent.work_core import WorkEvent
from tools import dw6_supervised_send_v1 as supervised
from tools.dw83a_supervisor_cognition_v1 import SupervisorCognitionTransport
from test_dw83a_persistent_cognition import setup, admit, port_request, sha


class FakeSupervisor:
    DISPATCH_ACK_PROTOCOL = 1
    dispatch_identity = staticmethod(lambda: None)

    def __init__(self, grant, *, fault=None, before_spawn=None):
        self.grant = grant
        self.fault = fault
        self.before_spawn = before_spawn
        self.spawns = 0
        self.reads = 0
        self.prompt = None
        outer = self

        class Journal:
            def __init__(self, path, *, create):
                assert create
                self.path = Path(path)
                self.file = self.path.open('x', encoding='utf-8')
            def record(self, event, **fields):
                self.file.write(json.dumps(dict(event=event, **fields))+'\n')
                self.file.flush()
                if event == 'dw6_external_fence_committed' and outer.before_spawn:
                    outer.before_spawn()
            def close(self):
                self.file.close()
        self.Journal = Journal

    def preflight(self, args):
        self.prompt = Path(args.prompt_file).read_bytes().decode('utf-8')
        result = dict(conversation_id=args.chat_id, baseline_assistant_id=self.grant.parent_message_id,
                      prompt_sha256=sha(self.prompt))
        if self.fault == 'wrong_baseline':
            result['baseline_assistant_id'] = 'other'
        if self.fault == 'prompt_mutated':
            Path(args.prompt_file).write_bytes(b'changed')
        return result

    def start_sender(self, args, prompt_sha, baseline):
        assert sha(Path(args.prompt_file).read_bytes().decode('utf-8')) == prompt_sha
        assert baseline == self.grant.parent_message_id
        self.spawns += 1
        return NS(pid=42, poll=lambda: 0)

    def run_observer(self, args, journal, baseline, *, process):
        if self.fault == 'ambiguous':
            return 2
        if self.fault != 'missing_identity':
            journal.record('dispatch_identity', request_message_id='user-1',
                           dispatch_ack_protocol=1 if self.fault != 'wrong_ack' else 0,
                           conversation_id=args.chat_id, parent_message_id=self.grant.parent_message_id)
        journal.record('summary', result='VERIFIED', assistant_id='assistant-1', verification={
            'state':'verified', 'finish_reason':'stop', 'assistant_id':'assistant-1',
            'user_id':'wrong-user' if self.fault == 'wrong_user' else 'user-1',
            'response_digest':sha('reply')})
        return 0

    def terminate_tree(self, *args, **kwargs):
        pytest.fail('fake sender is already stopped')

    def get_messages(self, chat_id, **kwargs):
        self.reads += 1
        assert chat_id == self.grant.conversation_id
        return [NS(message_id=self.grant.parent_message_id, role='assistant', text='prior'),
                NS(message_id='user-1', role='user', text=self.prompt),
                NS(message_id='assistant-1', role='assistant',
                   text='bad' if self.fault == 'wrong_readback' else 'reply', finish_reason='stop')]


def compose(setup, monkeypatch, tmp_path, *, fault=None, before_spawn=None):
    store, _, request, grant, _ = setup
    authority = admit(setup)
    fake = FakeSupervisor(grant, fault=fault, before_spawn=before_spawn)
    monkeypatch.delenv('CODEXIA_OWNED_ATTEMPT_TEMP', raising=False)
    monkeypatch.setattr(supervised, '_supervisor_from_file', lambda _: fake)
    auth = tmp_path / 'dummy-auth.json'
    auth.write_text('{}')
    transport = SupervisorCognitionTransport(store=store, request=request, authority=authority,
                                            client=fake, supervisor_file='unused', auth_file=auth)
    return authority, fake, transport


def test_gen2_supervisor_success(setup, monkeypatch, tmp_path):
    store, _, request, grant, _ = setup
    authority, fake, transport = compose(setup, monkeypatch, tmp_path)
    result = CognitionTransportBridge(store).dispatch_once(request, PersistentCognitionPort(authority, transport))
    assert result.state is RoleRunState.COMPLETED
    assert fake.spawns == fake.reads == 1
    outcome = authority.read_outcome(port_request(store, request))
    assert outcome.output_text == 'reply'
    journal, = tmp_path.glob('dw6_supervised_journals/gen2_cognition/*.jsonl')
    events = [json.loads(x) for x in journal.read_text().splitlines()]
    fence, = [x for x in events if x['event'] == 'dw6_external_fence_committed']
    assert fence['grant_digest'] == grant.digest
    assert fence['request_digest'] == request.request_digest
    assert fence['handoff_digest'] == port_request(store, request).handoff.handoff_digest
    assert fence['role'] == 'gen2_cognition'
    assert CognitionTransportBridge(store).dispatch_once(request, PersistentCognitionPort(authority, transport)).state is RoleRunState.COMPLETED
    assert fake.spawns == 1


@pytest.mark.parametrize('fault,spawns', [('wrong_baseline',0),('prompt_mutated',0),('ambiguous',1),
    ('missing_identity',1),('wrong_ack',1),('wrong_user',1),('wrong_readback',1)])
def test_fail_closed(setup, monkeypatch, tmp_path, fault, spawns):
    store, _, request, _, _ = setup
    authority, fake, transport = compose(setup, monkeypatch, tmp_path, fault=fault)
    port = PersistentCognitionPort(authority, transport)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, port)
    assert fake.spawns == spawns
    pending = port_request(store, request)
    assert authority.read_outcome(pending) is None
    assert CognitionTransportBridge(store).dispatch_once(request, port).state is RoleRunState.REQUESTED
    with pytest.raises(RuntimeError, match='NO_REPLAY'):
        port.complete(pending)
    assert fake.spawns == spawns


def test_frontier_moves_after_journal_before_spawn(setup, monkeypatch, tmp_path):
    store, work, request, _, _ = setup
    def move():
        snap = store.snapshot(work.work_id)
        store.append(work.work_id, expected_revision=snap.revision, event=WorkEvent.create(
            work_id=work.work_id, sequence=snap.revision+1, previous_event_digest=snap.last_event_digest,
            kind='test.interruption', payload={}))
    authority, fake, transport = compose(setup, monkeypatch, tmp_path, before_spawn=move)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, PersistentCognitionPort(authority, transport))
    assert fake.spawns == 0


def test_transport_without_reservation_cannot_spawn(setup, monkeypatch, tmp_path):
    store, _, request, grant, _ = setup
    authority, fake, transport = compose(setup, monkeypatch, tmp_path)
    class HoldPort:
        port_id = PersistentCognitionPort.port_id
        def complete(self, request):
            return None
    CognitionTransportBridge(store).dispatch_once(request, HoldPort())
    with pytest.raises(RuntimeError, match='RESERVATION_CHANGED'):
        transport.send_once(grant, render_prompt(request))
    assert fake.spawns == 0


def test_existing_supervisor_journal_blocks_spawn(setup, monkeypatch, tmp_path):
    store, _, request, grant, _ = setup
    authority, fake, transport = compose(setup, monkeypatch, tmp_path)
    path = tmp_path / 'dw6_supervised_journals' / 'gen2_cognition' / (sha(grant.conversation_id+'|'+grant.parent_message_id)+'.jsonl')
    path.parent.mkdir(parents=True)
    path.write_bytes(b'prior admitted attempt\n')
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, PersistentCognitionPort(authority, transport))
    assert fake.spawns == 0
    assert path.read_bytes() == b'prior admitted attempt\n'


def test_expiry_after_journal_blocks_spawn(setup, monkeypatch, tmp_path):
    store, _, request, grant, _ = setup
    def expire():
        monkeypatch.setattr('codexia_manual_agent.standalone_host.persistent_cognition.time.time',
                            lambda: grant.expires_unix)
    authority, fake, transport = compose(setup, monkeypatch, tmp_path, before_spawn=expire)
    with pytest.raises(CognitionTransportPortError):
        CognitionTransportBridge(store).dispatch_once(request, PersistentCognitionPort(authority, transport))
    assert fake.spawns == 0

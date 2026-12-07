"""DW6 one-shot supervised transport; the DW5/DW6 SQLite fence owns authorization.

This module never arms or clears a grant, never creates a second model send,
and never performs an automatic retry. The caller MUST execute its preexisting
SQLite `send_admitted` transition between prepare() and execute().

`chat_turn_supervisor.py` v1.6.1 is used as an implementation module; its
standalone interactive `run` command is deliberately NOT invoked.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import importlib.util
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from typing import Any, Iterator


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _supervisor_from_file(path: str | Path):
    path = Path(path).resolve(strict=True)
    if path.name != 'chat_turn_supervisor.py' or not (path.parent / 'http_probe.py').is_file():
        raise ValueError('expected complete ChatTurnSupervisor v1.6.1 laboratory folder')
    # The Supervisor module imports sibling http_probe. No CWA client is sent here.
    parent = str(path.parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)
    spec = importlib.util.spec_from_file_location('_dw6_chat_turn_supervisor_v161', path)
    if spec is None or spec.loader is None:
        raise ValueError('failed to load Supervisor module')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ('preflight', 'start_sender', 'run_observer', 'Journal',
                 'terminate_tree', 'digest'):
        if not callable(getattr(module, name, None)):
            raise ValueError('Supervisor is missing required function: ' + name)
    return module


@dataclass(frozen=True)
class Receipt:
    conversation_id: str
    assistant_id: str
    assistant_text: str
    assistant_sha256: str
    journal: str
    user_message_id: str | None = None

    def as_cwa_result(self):
        """Existing DW6 code still verifies the canonical readback itself."""
        return SimpleNamespace(
            conversation=SimpleNamespace(conversation_id=self.conversation_id,
                                         message_id=self.assistant_id),
            text=self.assistant_text,
        )


def _settings(*, auth_file: str, chat_id: str, prompt_file: Path, journal: Path,
              model: str, effort: str, expected_baseline: str):
    if not auth_file or not Path(auth_file).is_file():
        raise ValueError('auth file does not exist')
    if not expected_baseline or not chat_id:
        raise ValueError('exact chat and baseline IDs are required')
    if model != 'gpt-6' or effort not in ('high', 'medium'):
        raise ValueError('DW6 supervised adapter only permits gpt-6 medium/high')
    return SimpleNamespace(
        auth=str(auth_file), chat_id=chat_id, prompt_file=str(prompt_file),
        journal=str(journal), model=model, effort=effort,
        send_timeout=120, attach_read_timeout=300, attach_read_attempts=1,
        status_hint=10, read_timeout=300, read_budget_seconds=840,
        read_attempts=2, recovery_budget_seconds=1740,
        retry_delay_seconds=5, interval=5, silence_seconds=15,
        prepare_seconds=900, audit_seconds=120, limit=10, max_seconds=3600,
    )


def _read_verified_lineage(client, *, chat_id: str, baseline: str,
                           expected_prompt_sha: str, expected_assistant_id: str,
                           expected_response_sha: str,
                           expected_user_id: str | None = None):
    """Read-only exact lineage across bounded windows, not a strict 3-row tail.

    Expand only if baseline is absent. Fail closed on duplicate IDs, additional
    human turns, wrong output or missing completion. NEVER send or clear a fence.
    """
    for limit in (10, 40, 80):
        messages = client.get_messages(chat_id, limit=limit,
                                       roles=('user', 'assistant'), include_empty=False)
        positions = [i for i, m in enumerate(messages) if m.message_id == baseline]
        if not positions:
            continue
        if len(positions) != 1:
            raise RuntimeError('DW6 supervised canonical response differs: duplicate baseline; DO NOT RETRY')
        j = positions[0]
        users = [(i, m) for i, m in enumerate(messages)
                 if i > j and m.role == 'user']
        if len(users) != 1:
            raise RuntimeError('DW6 supervised canonical response differs: unexpected new user count; DO NOT RETRY')
        i, request = users[0]
        responses = [(k, m) for k, m in enumerate(messages)
                     if k > i and m.role == 'assistant'
                     and m.message_id == expected_assistant_id]
        if len(responses) != 1:
            raise RuntimeError('DW6 supervised canonical response differs: final ID missing or repeated; DO NOT RETRY')
        k, response = responses[0]
        if (j >= i or i >= k or messages[j].role != 'assistant'
                or not isinstance(request.text, str)
                or _sha(request.text) != expected_prompt_sha
                or (expected_user_id and request.message_id != expected_user_id)
                or not isinstance(response.text, str)
                or response.finish_reason != 'stop'
                or _sha(response.text) != expected_response_sha
                or not messages or messages[-1].message_id != expected_assistant_id):
            raise RuntimeError('DW6 supervised canonical response differs: lineage mismatch; DO NOT RETRY')
        return response
    raise RuntimeError('DW6 supervised canonical response differs: baseline outside 80-message window; DO NOT RETRY')


def _require_request_identity(events: list[dict], verified: dict) -> str:
    baselines = [event for event in events if event.get('event') == 'baseline']
    identities = [event.get('request_message_id') for event in events
                  if event.get('event') == 'dispatch_identity']
    if (len(baselines) != 1 or baselines[0].get('dispatch_identity_required') is not True
            or len(identities) != 1 or not isinstance(identities[0], str)
            or not identities[0] or verified.get('user_id') != identities[0]):
        raise RuntimeError('exact Supervisor request identity not proven; DO NOT RETRY')
    if baselines[0].get('dispatch_ack_required') is True:
        identity = next(event for event in events if event.get('event') == 'dispatch_identity')
        if (identity.get('dispatch_ack_protocol') != 1
                or identity.get('conversation_id') != baselines[0].get('conversation_id')
                or identity.get('parent_message_id') != baselines[0].get('baseline_assistant_id')):
            raise RuntimeError('durable dispatch ACK evidence differs; DO NOT RETRY')
    return identities[0]


class PreparedTurn:
    def __init__(self, *, supervisor, args, baseline: dict,
                 expected_baseline: str, expected_prompt_sha: str, role: str | None = None):
        self.supervisor = supervisor
        self.args = args
        self.baseline = baseline
        self.expected_baseline = expected_baseline
        self.expected_prompt_sha = expected_prompt_sha
        self.used = False
        self.fence = None
        self.role = role

    def bind_fence(self, *, role: str, registry: str | Path, project: str,
                   controller_id: str, worker_id: str, worker_sha256: str):
        """Bind the exact DW6 record to check immediately before spawning."""
        if self.fence is not None or self.used:
            raise RuntimeError('durable fence already bound or turn already used')
        if role not in ('worker','controller') or self.role not in (None, role):
            raise ValueError('invalid durable fence role')
        self.fence = (role, Path(registry).resolve(strict=True), project,
                      controller_id, worker_id, worker_sha256)
        return self

    def bind_post_fence(self, *, store_path: str | Path, work_id: str,
                        handoff):
        """Use the existing Work handoff, never a second send authorization."""
        if self.fence is not None or self.used or self.role != 'result_post':
            raise RuntimeError('post fence cannot be bound to this turn; NO SEND')
        payload = {
            'conversation_id': self.args.chat_id,
            'source_message_id': self.expected_baseline,
            'text_sha256': self.expected_prompt_sha,
        }
        if (handoff.work_id != work_id
                or handoff.kind != 'external.shell-result-handoff'
                or dict(handoff.payload) != payload):
            raise RuntimeError('result handoff identity differs; NO SEND')
        self.fence = ('result_post', Path(store_path).resolve(strict=True), work_id,
                      handoff.event_id, handoff.event_digest, handoff.sequence)
        return self

    def bind_cognition_fence(self, *, authority, request, grant):
        """Bind an already reserved Gen2 turn, never authorize or reserve it here."""
        from codexia_manual_agent.standalone_host.persistent_cognition import (
            SingleTurnCognitionAuthority, SingleTurnGrant,
        )
        from codexia_manual_agent.role_core import CognitionPortRequest

        if (self.fence is not None or self.used or self.role != 'gen2_cognition'
                or not isinstance(authority, SingleTurnCognitionAuthority)
                or not isinstance(request, CognitionPortRequest)
                or not isinstance(grant, SingleTurnGrant)):
            raise RuntimeError('invalid Gen2 cognition fence; NO SEND')
        self.fence = ('gen2_cognition', authority, request, grant)
        self._assert_admitted()
        return self

    def _assert_cognition_admitted(self):
        _, authority, request, grant = self.fence
        args = self.args
        expected_journal = (authority.path.parent / 'dw6_supervised_journals'
                            / 'gen2_cognition'
                            / (_sha(grant.conversation_id + '|' + grant.parent_message_id) + '.jsonl'))
        if (args.chat_id != grant.conversation_id
                or self.expected_baseline != grant.parent_message_id
                or self.expected_prompt_sha != grant.prompt_sha256
                or args.model != grant.model or args.effort != grant.reasoning_effort
                or Path(args.journal) != expected_journal
                or hashlib.sha256(Path(args.prompt_file).read_bytes()).hexdigest() != grant.prompt_sha256
                or self.baseline.get('conversation_id') != grant.conversation_id
                or self.baseline.get('baseline_assistant_id') != grant.parent_message_id
                or self.baseline.get('prompt_sha256') != grant.prompt_sha256
                or self.baseline.get('dispatch_identity_required') is not True
                or self.baseline.get('dispatch_ack_required') is not True):
            raise RuntimeError('Gen2 cognition transport identity differs; NO SEND')
        authority.assert_reserved(request, grant)

    def _assert_post_admitted(self):
        _, path, work_id, event_id, digest, sequence = self.fence
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN')
            # One snapshot: the existing handoff must be unique and the exact
            # Work head. Any receipt or subsequent event fences this attempt.
            rows = db.execute(
                'SELECT event_id,work_id,sequence,kind,payload_json,event_digest '
                'FROM g2_work_event_v1 WHERE work_id=? ORDER BY sequence',
                (work_id,),
            ).fetchall()
            work = db.execute('SELECT work_id FROM g2_work_v1 WHERE work_id=?',
                              (work_id,)).fetchone()
            if (work is None or not rows or len(rows) != sequence
                    or any(r['sequence'] != i for i, r in enumerate(rows, 1))
                    or sum(r['kind'] == 'external.shell-result-handoff' for r in rows) != 1
                    or any(r['kind'] in ('external.shell-result-readback',
                                         'work.completed', 'work.cancelled') for r in rows)):
                raise RuntimeError('result handoff is not the unique active Work head; NO SEND')
            head = rows[-1]
            if (head['event_id'] != event_id or head['event_digest'] != digest
                    or head['kind'] != 'external.shell-result-handoff'
                    or json.loads(head['payload_json']) != {
                        'conversation_id': self.args.chat_id,
                        'source_message_id': self.expected_baseline,
                        'text_sha256': self.expected_prompt_sha,
                    }):
                raise RuntimeError('result handoff identity differs; NO SEND')

    def _assert_admitted(self):
        if self.fence is None:
            raise RuntimeError('missing explicit DW6 durable fence identity; NO SEND')
        if self.fence[0] == 'gen2_cognition':
            self._assert_cognition_admitted()
            return
        if self.fence[0] == 'result_post':
            self._assert_post_admitted()
            return
        role, path, project, controller_id, worker_id, worker_sha = self.fence
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory=sqlite3.Row
            if role == 'worker':
                row=db.execute('SELECT * FROM dw6_worker_continuation_v1 '
                               'WHERE project=? AND controller_message_id=?',
                               (project,controller_id)).fetchone()
                valid=(row is not None and row['phase']=='send_admitted'
                       and row['worker_message_id']==worker_id
                       and row['worker_sha256']==worker_sha
                       and worker_id==self.expected_baseline
                       and row['result_worker_message_id'] is None)
            else:
                row=db.execute('SELECT * FROM dw5_controller_turn_v1 '
                               'WHERE project=? AND predecessor_message_id=?',
                               (project,controller_id)).fetchone()
                valid=(row is not None and row['phase']=='send_admitted'
                       and row['worker_message_id']==worker_id
                       and row['worker_sha256']==worker_sha
                       and controller_id==self.expected_baseline
                       and row['controller_message_id'] is None)
        if not valid:
            raise RuntimeError('DW6 durable send_admitted identity differs; NO SEND')

    def execute(self, client: Any) -> Receipt:
        """Call once, only after the caller committed the corresponding durable fence."""
        if self.used:
            raise RuntimeError('supervised turn is single-use; never retry')
        self.used = True  # fail closed even if journal creation/spawn fails
        self._assert_admitted()  # SQLite mode=ro, independently checked before POST
        sup, args = self.supervisor, self.args
        # Exclusive creation is an additional journal fence, not an alternative
        # to the already-committed DW6 SQLite fence.
        journal = sup.Journal(args.journal, create=True)
        sender = None
        try:
            journal.record('baseline', **self.baseline)
            post_binding = {}
            if self.fence[0] == 'result_post':
                _, _, work_id, event_id, event_digest, revision = self.fence
                post_binding = dict(work_id=work_id, handoff_event_id=event_id,
                                    handoff_event_digest=event_digest,
                                    handoff_revision=revision, role='result_post')
            if self.fence[0] == 'gen2_cognition':
                _, _, request, grant = self.fence
                post_binding = dict(role='gen2_cognition', work_id=grant.work_id,
                                    request_id=grant.request_id,
                                    request_digest=grant.request_digest,
                                    grant_digest=grant.digest,
                                    handoff_digest=request.handoff.handoff_digest)
            journal.record('dw6_external_fence_committed',
                           baseline_assistant_id=self.expected_baseline,
                           prompt_sha256=self.expected_prompt_sha,
                           chat_id=args.chat_id, model_sends=0, **post_binding)
            # Recheck after journal creation, immediately before spawn.
            self._assert_admitted()
            sender = sup.start_sender(args, self.expected_prompt_sha,
                                      self.expected_baseline)
            journal.record('sender_spawned', pid=sender.pid)
            outcome = sup.run_observer(args, journal, self.baseline, process=sender)
        finally:
            # If observer failed unexpectedly, do not leave a running sender
            # that could be confused with a *new* attempt. This cannot cancel
            # an already-submitted server request; DW6's fence remains.
            try:
                if sender is not None and sender.poll() is None:
                    sup.terminate_tree(sender, journal, reason='dw6_observer_exit')
            finally:
                journal.close()
        # The observer succeeded, but the durable fence remains send_admitted
        # until *all* the independent checks below succeed.
        if outcome != 0:
            raise RuntimeError('supervised result unresolved; DO NOT RETRY; journal=' + args.journal)
        lines = Path(args.journal).read_text(encoding='utf-8').splitlines()
        events = [json.loads(line) for line in lines if line.strip()]
        summaries = [event for event in events if event.get('event') == 'summary']
        if len(summaries) != 1 or summaries[0].get('result') != 'VERIFIED':
            raise RuntimeError('Supervisor did not verify exactly one final response')
        verified = summaries[0].get('verification') or {}
        if verified.get('state') != 'verified' or verified.get('finish_reason') != 'stop':
            raise RuntimeError('canonical assistant completion was not a final stop')
        user_id = _require_request_identity(events, verified)
        assistant_id = verified.get('assistant_id')
        if not assistant_id or assistant_id == self.expected_baseline:
            raise RuntimeError('Supervisor response identity invalid')
        if summaries[0].get('assistant_id') != assistant_id:
            raise RuntimeError('Supervisor result assistant ID mismatch')
        # Independent canonical GET, with bounded non-consecutive lineage.
        # Tool/partial assistant messages may legitimately intervene. Never POST.
        response = _read_verified_lineage(
            client, chat_id=args.chat_id, baseline=self.expected_baseline,
            expected_prompt_sha=self.expected_prompt_sha,
            expected_assistant_id=assistant_id,
            expected_response_sha=verified.get('response_digest'),
            expected_user_id=verified.get('user_id'),
        )
        return Receipt(args.chat_id, assistant_id, response.text,
                       _sha(response.text), args.journal, user_id)


@contextmanager
def prepared_supervised_turn(*, supervisor_file: str | Path,
                             auth_file: str, client: Any, chat_id: str,
                             expected_baseline: str, prompt: str,
                             model: str, effort: str,
                             registry_directory: str | Path,
                             role: str) -> Iterator[PreparedTurn]:
    """Read-only preparation, then yield. NO model send until caller calls execute.

    Typical caller:
        with prepared_supervised_turn(...) as prepared:
            store.transition(... 'send_admitted' ...) # old authoritative fence
            response = prepared.bind_fence(
                role='worker',registry=registry.database,project=binding.project,
                controller_id=controller.message_id,worker_id=worker.message_id,
                worker_sha256=_sha(worker.text),
            ).execute(client).as_cwa_result()
    """
    if role not in ('worker', 'controller', 'result_post', 'gen2_cognition'):
        raise ValueError('invalid supervised turn role')
    if not isinstance(prompt, str) or not prompt.strip() or prompt.strip() != prompt:
        raise ValueError('prompt must be nonempty and exactly preserved')
    sup = _supervisor_from_file(supervisor_file)
    if not callable(getattr(sup, 'dispatch_identity', None)):
        raise RuntimeError('updated Supervisor request-identity support is required; NO SEND')
    if getattr(sup, 'DISPATCH_ACK_PROTOCOL', None) != 1:
        raise RuntimeError('Supervisor durable dispatch ACK protocol required; NO SEND')
    registry_directory = Path(registry_directory).resolve(strict=True)
    journal_root = registry_directory / 'dw6_supervised_journals' / role
    journal_root.mkdir(parents=True, exist_ok=True)
    # Deterministic journal scope is bound to the human-approved predecessor.
    # A second invocation for the same predecessor cannot create another journal.
    journal_file = journal_root / (_sha(chat_id + '|' + expected_baseline) + '.jsonl')
    if journal_file.exists():
        raise RuntimeError('supervised journal already exists; never resend: ' + str(journal_file))
    # The owner controls cleanup of this explicitly isolated attempt. A marker
    # is only a path check, never evidence of a send or provider result.
    payload_parent = registry_directory
    owned_temp = os.environ.get('CODEXIA_OWNED_ATTEMPT_TEMP')
    if owned_temp:
        candidate = Path(owned_temp)
        marker = candidate / '.codexia-owned-attempt'
        if (candidate.is_symlink() or not candidate.is_dir()
                or not candidate.name.startswith('codexia-cwa-attempt-')
                or getattr(candidate.lstat(), 'st_file_attributes', 0) & 0x400
                or marker.is_symlink() or not marker.is_file()
                or getattr(marker.lstat(), 'st_file_attributes', 0) & 0x400
                or any(os.environ.get(key) != owned_temp for key in ('TEMP', 'TMP', 'TMPDIR'))):
            raise RuntimeError('invalid owned attempt temporary directory; NO SEND')
        payload_parent = candidate
    with tempfile.TemporaryDirectory(prefix='dw6_payload_', dir=payload_parent) as temp_dir:
        prompt_file = Path(temp_dir) / 'prompt.txt'
        # Preserve exact UTF-8 bytes on Windows (no universal-newline translation).
        prompt_file.write_bytes(prompt.encode('utf-8'))
        args = _settings(auth_file=auth_file, chat_id=chat_id,
                         prompt_file=prompt_file, journal=journal_file,
                         model=model, effort=effort, expected_baseline=expected_baseline)
        baseline = sup.preflight(args)  # read-only; never posts
        if (baseline.get('conversation_id') != chat_id
                or baseline.get('baseline_assistant_id') != expected_baseline
                or baseline.get('prompt_sha256') != _sha(prompt)):
            raise RuntimeError('Supervisor preflight differs from exact DW6 source; NO SEND')
        baseline['dispatch_identity_required'] = True
        baseline['dispatch_ack_required'] = True
        yield PreparedTurn(supervisor=sup, args=args, baseline=baseline,
                           expected_baseline=expected_baseline,
                           expected_prompt_sha=_sha(prompt), role=role)

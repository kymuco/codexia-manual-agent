"""Human-attested recovery of one DW6 Controller result, without a model send.

This is scoped to the DW5 Controller registry, not Gen2 Work admission.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from tools.dw6_journal_evidence_v1 import bounded_messages, final_summary

from codexia_manual_agent.workflow_runtime.chat_command_plan_v1 import ChatCommandSource
from codexia_manual_agent.workflow_runtime.controller_command_v1 import ControllerCommandDecision


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def inspect(*, registry: str | Path, project: str, journal: str | Path, client):
    """Verify one journal against the current Controller branch, without effects."""
    path = Path(registry).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        binding = db.execute('SELECT * FROM dw5_project_binding_v1 WHERE project=?', (project,)).fetchone()
        fence = db.execute('SELECT * FROM dw5_controller_turn_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1', (project,)).fetchone()
        if not binding or binding['phase'] != 'ready' or not fence or fence['phase'] != 'send_admitted' or fence['controller_message_id'] is not None:
            raise ValueError('no exact ambiguous Controller frontier')
        binding, fence = dict(binding), dict(fence)
    if binding['controller_conversation'] == binding['worker_conversation']:
        raise ValueError('Controller and Worker must differ')
    journal = Path(journal).resolve(strict=True)
    expected = path.parent / 'dw6_supervised_journals' / 'controller' / (_sha(binding['controller_conversation'] + '|' + fence['predecessor_message_id']) + '.jsonl')
    if journal != expected.resolve():
        raise ValueError('journal does not belong to the durable frontier')
    raw = journal.read_bytes()
    events = [json.loads(line) for line in raw.splitlines() if line.strip()]
    def one(kind):
        found = [item for item in events if isinstance(item, dict) and item.get('event') == kind]
        if len(found) != 1:
            raise ValueError('expected exactly one ' + kind)
        return found[0]
    base, identity = one('baseline'), one('dispatch_identity')
    summary = final_summary(events)
    committed = one('dw6_external_fence_committed')
    if base.get('dispatch_ack_required') is True and (
            identity.get('dispatch_ack_protocol') != 1
            or identity.get('conversation_id') != base.get('conversation_id')
            or identity.get('parent_message_id') != base.get('baseline_assistant_id')):
        raise ValueError('durable dispatch ACK evidence differs')
    proof = summary.get('verification') or {}
    request_id = identity.get('request_message_id')
    if (base.get('dispatch_identity_required') is not True or base.get('conversation_id') != binding['controller_conversation']
        or base.get('baseline_assistant_id') != fence['predecessor_message_id'] or not request_id
        or committed.get('chat_id') != binding['controller_conversation']
        or committed.get('baseline_assistant_id') != fence['predecessor_message_id']
        or committed.get('prompt_sha256') != base.get('prompt_sha256')
        or not isinstance(request_id, str) or not isinstance(proof.get('assistant_id'), str)
        or summary.get('result') != 'VERIFIED' or proof.get('state') != 'verified'
        or proof.get('finish_reason') != 'stop' or proof.get('user_id') != request_id
        or summary.get('assistant_id') != proof.get('assistant_id')):
        raise ValueError('Supervisor identity or finality proof differs')
    worker = client.get_messages(binding['worker_conversation'], limit=1)
    if len(worker) != 1 or worker[0].role != 'assistant' or worker[0].message_id != fence['worker_message_id'] or _sha(worker[0].text) != fence['worker_sha256']:
        raise ValueError('Worker frontier changed')
    source = ChatCommandSource.for_controller_observation(project=project, repo=binding['repo'], workspace=binding['workspace'], conversation_id=binding['worker_conversation'], source_message_id=worker[0].message_id, source_text=worker[0].text, source_sha256=fence['worker_sha256'])
    messages = bounded_messages(client, binding['controller_conversation'], fence['predecessor_message_id'])
    ids = [m.message_id for m in messages]
    pred, response_id = fence['predecessor_message_id'], proof.get('assistant_id')
    if any(ids.count(i) != 1 for i in (pred, request_id, response_id)):
        raise ValueError('expected unique predecessor, request and answer')
    pi, qi, ai = (ids.index(i) for i in (pred, request_id, response_id))
    request, answer = messages[qi], messages[ai]
    if (qi != pi + 1 or not qi < ai or ai != len(messages)-1 or messages[pi].role != 'assistant'
        or request.role != 'user' or answer.role != 'assistant' or answer.finish_reason != 'stop'
        or any(m.role == 'user' for m in messages[qi+1:])
        or _sha(request.text) != base.get('prompt_sha256') or _sha(answer.text) != proof.get('response_digest')):
        raise ValueError('canonical lineage, content or finality differs')
    decision = ControllerCommandDecision.from_messages(source=source, controller_conversation_id=binding['controller_conversation'], controller_message_id=response_id, controller_text=answer.text)
    return {'status': 'OBSERVED_ONLY', 'project': project, 'request_id': request_id,
            'response_id': response_id, 'request_sha256': _sha(request.text),
            'response_sha256': _sha(answer.text), 'journal_sha256': hashlib.sha256(raw).hexdigest(),
            'decision': decision.plan.decision, 'plan_sha256': decision.plan.digest,
            'predecessor_id': pred, 'worker_id': worker[0].message_id,
            'worker_sha256': fence['worker_sha256'],
            'controller_conversation': binding['controller_conversation'],
            'worker_conversation': binding['worker_conversation'],
            'repo': binding['repo'], 'workspace': binding['workspace'],
            'effects': 'NONE', 'admission': 'DISABLED'}


def recover(*, registry: str | Path, project: str, journal: str | Path, client, confirm=input):
    """Admit verified Controller evidence once, after explicit human attestation.

    SQLite serializes the normal ControllerTurnStore.record callback and this
    operation. A database-wide unique index covers old and new Controller rows.
    This does not alter Gen2 Work or authorize execution of the resulting plan.
    """
    kwargs = dict(registry=registry, project=project, journal=journal, client=client)
    evidence = inspect(**kwargs)
    digest = _sha(json.dumps(evidence, sort_keys=True, separators=(',', ':')))
    approval = 'RECONCILE-DW6 ' + digest[:12]
    print(json.dumps({'evidence': evidence, 'evidence_sha256': digest}, ensure_ascii=False), file=sys.stderr)
    if confirm('Type ' + approval + ': ').strip() != approval:
        raise ValueError('human declined recovery')
    if inspect(**kwargs) != evidence:
        raise ValueError('evidence changed after approval')
    path = Path(registry).resolve(strict=True)
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute('BEGIN IMMEDIATE')
        binding = db.execute('SELECT * FROM dw5_project_binding_v1 WHERE project=?', (project,)).fetchone()
        fence = db.execute('SELECT * FROM dw5_controller_turn_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1', (project,)).fetchone()
        if (not binding or binding['phase'] != 'ready' or binding['controller_conversation'] != evidence['controller_conversation']
            or binding['worker_conversation'] != evidence['worker_conversation'] or binding['repo'] != evidence['repo']
            or binding['workspace'] != evidence['workspace'] or not fence or fence['phase'] != 'send_admitted'
            or fence['controller_message_id'] is not None or fence['predecessor_message_id'] != evidence['predecessor_id']
            or fence['worker_message_id'] != evidence['worker_id'] or fence['worker_sha256'] != evidence['worker_sha256']):
            raise ValueError('durable frontier changed before admission')
        if hashlib.sha256(Path(journal).read_bytes()).hexdigest() != evidence['journal_sha256']:
            raise ValueError('journal changed before admission')
        # Index creation also rejects existing duplicate Controller IDs. Every
        # legacy and current writer is constrained by SQLite after commit.
        db.execute('CREATE UNIQUE INDEX IF NOT EXISTS dw6_unique_controller_result_v1 ON dw5_controller_turn_v1(controller_message_id) WHERE controller_message_id IS NOT NULL')
        index = db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name='dw6_unique_controller_result_v1'").fetchone()
        expected_sql = 'CREATE UNIQUE INDEX dw6_unique_controller_result_v1 ON dw5_controller_turn_v1(controller_message_id) WHERE controller_message_id IS NOT NULL'
        if not index or index['sql'] != expected_sql:
            raise ValueError('Controller result uniqueness index differs')
        db.execute('''CREATE TABLE IF NOT EXISTS dw6_controller_recovery_audit_v1 (
            project TEXT NOT NULL, predecessor_id TEXT NOT NULL,
            request_id TEXT NOT NULL UNIQUE, response_id TEXT NOT NULL UNIQUE,
            request_sha256 TEXT NOT NULL, response_sha256 TEXT NOT NULL,
            journal_sha256 TEXT NOT NULL, evidence_sha256 TEXT NOT NULL,
            decision TEXT NOT NULL, plan_sha256 TEXT NOT NULL,
            recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(project, predecessor_id))''')
        db.execute('INSERT INTO dw6_controller_recovery_audit_v1 (project,predecessor_id,request_id,response_id,request_sha256,response_sha256,journal_sha256,evidence_sha256,decision,plan_sha256) VALUES (?,?,?,?,?,?,?,?,?,?)',
            (project, evidence['predecessor_id'], evidence['request_id'], evidence['response_id'], evidence['request_sha256'], evidence['response_sha256'], evidence['journal_sha256'], digest, evidence['decision'], evidence['plan_sha256']))
        changed = db.execute("UPDATE dw5_controller_turn_v1 SET controller_message_id=?, phase='ready' WHERE project=? AND predecessor_message_id=? AND worker_message_id=? AND worker_sha256=? AND controller_message_id IS NULL AND phase='send_admitted'", (evidence['response_id'], project, evidence['predecessor_id'], evidence['worker_id'], evidence['worker_sha256'])).rowcount
        if changed != 1:
            raise ValueError('Controller admission raced another writer')
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
    return {'status': 'CONTROLLER_RECOVERED_NO_SEND', 'project': project,
            'response_id': evidence['response_id'], 'evidence_sha256': digest,
            'effects': 'SQLITE_AUDIT_AND_READY_ONLY'}

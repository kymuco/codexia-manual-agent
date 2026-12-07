"""Human-attested, no-send recovery of a supervised DW6 Worker turn.

This handles a single DW5 registry, not Gen2 Work or arbitrary chat writes.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from tools.dw6_journal_evidence_v1 import bounded_messages, final_summary
from types import SimpleNamespace

from tools.dw6_worker_continuation_v1 import _prompt, _sha


def _snapshot(path: Path, project: str) -> tuple[dict, dict]:
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        binding = db.execute('SELECT * FROM dw5_project_binding_v1 WHERE project=?', (project,)).fetchone()
        grant = db.execute('SELECT * FROM dw6_worker_continuation_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1', (project,)).fetchone()
        if not binding or binding['phase'] != 'ready' or not grant or grant['phase'] not in ('send_admitted', 'worker_known'):
            raise ValueError('no ambiguous Worker continuation')
        if _sha(grant['task']) != grant['task_sha256']:
            raise ValueError('Worker task digest changed')
        if grant['phase'] == 'send_admitted' and grant['result_worker_message_id'] is not None:
            raise ValueError('unexpected Worker result identity')
        if grant['phase'] == 'worker_known' and not grant['result_worker_message_id']:
            raise ValueError('missing admitted Worker result identity')
        table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dw5_controller_turn_v1'").fetchone()
        controller = db.execute('SELECT phase,controller_message_id FROM dw5_controller_turn_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1', (project,)).fetchone() if table else None
        if controller:
            valid = controller['phase'] == 'ready' and controller['controller_message_id'] == grant['controller_message_id']
        else:
            valid = binding['controller_message_id'] == grant['controller_message_id']
        if not valid:
            raise ValueError('Controller frontier changed or is active')
        return dict(binding), dict(grant)


def inspect(*, registry: str | Path, project: str, journal: str | Path, client):
    path = Path(registry).resolve(strict=True)
    binding, grant = _snapshot(path, project)
    if binding['worker_conversation'] == binding['controller_conversation']:
        raise ValueError('Worker and Controller must differ')
    journal = Path(journal).resolve(strict=True)
    expected = path.parent / 'dw6_supervised_journals' / 'worker' / (_sha(binding['worker_conversation'] + '|' + grant['worker_message_id']) + '.jsonl')
    if journal != expected.resolve():
        raise ValueError('journal does not belong to the Worker frontier')
    raw = journal.read_bytes()
    events = [json.loads(line) for line in raw.splitlines() if line.strip()]
    def one(kind):
        found = [e for e in events if isinstance(e, dict) and e.get('event') == kind]
        if len(found) != 1:
            raise ValueError('expected exactly one ' + kind)
        return found[0]
    base, committed, identity = (one(name) for name in ('baseline', 'dw6_external_fence_committed', 'dispatch_identity'))
    summary = final_summary(events)
    if base.get('dispatch_ack_required') is True and (
            identity.get('dispatch_ack_protocol') != 1
            or identity.get('conversation_id') != base.get('conversation_id')
            or identity.get('parent_message_id') != base.get('baseline_assistant_id')):
        raise ValueError('durable dispatch ACK evidence differs')
    proof = summary.get('verification') or {}
    request_id, response_id = identity.get('request_message_id'), proof.get('assistant_id')
    expected_prompt = _prompt(binding=SimpleNamespace(**binding), record=grant)
    if (base.get('dispatch_identity_required') is not True or base.get('conversation_id') != binding['worker_conversation']
        or base.get('baseline_assistant_id') != grant['worker_message_id'] or base.get('prompt_sha256') != _sha(expected_prompt)
        or committed.get('chat_id') != binding['worker_conversation'] or committed.get('baseline_assistant_id') != grant['worker_message_id']
        or committed.get('prompt_sha256') != base.get('prompt_sha256') or not isinstance(request_id, str) or not request_id
        or not isinstance(response_id, str) or not response_id or summary.get('result') != 'VERIFIED'
        or proof.get('state') != 'verified' or proof.get('finish_reason') != 'stop'
        or proof.get('user_id') != request_id or summary.get('assistant_id') != response_id):
        raise ValueError('Supervisor identity or finality proof differs')
    if grant['phase'] == 'worker_known' and grant['result_worker_message_id'] != response_id:
        raise ValueError('Worker result differs from admitted identity')
    controller = client.get_messages(binding['controller_conversation'], limit=1)
    if len(controller) != 1 or controller[0].role != 'assistant' or controller[0].message_id != grant['controller_message_id'] or _sha(controller[0].text) != grant['controller_sha256']:
        raise ValueError('Controller canonical frontier changed')
    messages = bounded_messages(client, binding['worker_conversation'], grant['worker_message_id'])
    ids = [m.message_id for m in messages]
    if any(ids.count(i) != 1 for i in (grant['worker_message_id'], request_id, response_id)):
        raise ValueError('expected unique predecessor, request and response')
    pi, qi, ai = (ids.index(i) for i in (grant['worker_message_id'], request_id, response_id))
    predecessor, request, answer = messages[pi], messages[qi], messages[ai]
    if (qi != pi + 1 or not qi < ai or ai != len(messages)-1 or predecessor.role != 'assistant'
        or _sha(predecessor.text) != grant['worker_sha256'] or request.role != 'user' or request.text != expected_prompt
        or answer.role != 'assistant' or answer.finish_reason != 'stop' or not answer.text
        or any(m.role == 'user' for m in messages[qi+1:]) or _sha(answer.text) != proof.get('response_digest')):
        raise ValueError('canonical Worker lineage, content or finality differs')
    return {'status':'OBSERVED_ONLY', 'project':project, 'binding':binding,
            'controller_id':grant['controller_message_id'], 'controller_sha256':grant['controller_sha256'],
            'predecessor_id':grant['worker_message_id'], 'predecessor_sha256':grant['worker_sha256'],
            'task_sha256':grant['task_sha256'], 'grant_phase':grant['phase'], 'request_id':request_id,
            'response_id':response_id, 'request_sha256':_sha(request.text), 'response_sha256':_sha(answer.text),
            'journal_sha256':hashlib.sha256(raw).hexdigest(), 'effects':'NONE', 'admission':'DISABLED'}


def recover(*, registry: str | Path, project: str, journal: str | Path, client, confirm=input):
    kwargs = dict(registry=registry, project=project, journal=journal, client=client)
    evidence = inspect(**kwargs)
    digest = _sha(json.dumps(evidence, sort_keys=True, separators=(',', ':')))
    approval = 'RECONCILE-WORKER ' + digest[:12]
    print(json.dumps({'evidence':evidence, 'evidence_sha256':digest}, ensure_ascii=False), file=sys.stderr)
    if confirm('Type ' + approval + ': ').strip() != approval:
        raise ValueError('human declined Worker recovery')
    if inspect(**kwargs) != evidence:
        raise ValueError('Worker evidence changed after approval')
    path = Path(registry).resolve(strict=True)
    db = sqlite3.connect(path, timeout=10, isolation_level=None); db.row_factory = sqlite3.Row
    try:
        db.execute('BEGIN IMMEDIATE')
        binding = db.execute('SELECT * FROM dw5_project_binding_v1 WHERE project=?', (project,)).fetchone()
        grant = db.execute('SELECT * FROM dw6_worker_continuation_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1', (project,)).fetchone()
        if not binding or dict(binding) != evidence['binding'] or not grant or (
            grant['phase'] != evidence['grant_phase'] or grant['controller_message_id'] != evidence['controller_id']
            or grant['controller_sha256'] != evidence['controller_sha256'] or grant['worker_message_id'] != evidence['predecessor_id']
            or grant['worker_sha256'] != evidence['predecessor_sha256'] or grant['task_sha256'] != evidence['task_sha256']
            or _sha(grant['task']) != evidence['task_sha256'] or (grant['phase'] == 'worker_known' and grant['result_worker_message_id'] != evidence['response_id'])
            or (grant['phase'] == 'send_admitted' and grant['result_worker_message_id'] is not None)):
            raise ValueError('durable Worker frontier changed')
        has_controller = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dw5_controller_turn_v1'").fetchone()
        controller = db.execute('SELECT phase,controller_message_id FROM dw5_controller_turn_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1', (project,)).fetchone() if has_controller else None
        if controller and (controller['phase'] != 'ready' or controller['controller_message_id'] != evidence['controller_id']):
            raise ValueError('Controller changed before Worker recovery')
        if not controller and binding['controller_message_id'] != evidence['controller_id']:
            raise ValueError('Controller binding changed before Worker recovery')
        if hashlib.sha256(Path(journal).read_bytes()).hexdigest() != evidence['journal_sha256']:
            raise ValueError('Worker journal changed before admission')
        db.execute('CREATE UNIQUE INDEX IF NOT EXISTS dw6_unique_worker_result_v1 ON dw6_worker_continuation_v1(result_worker_message_id) WHERE result_worker_message_id IS NOT NULL')
        index = db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name='dw6_unique_worker_result_v1'").fetchone()
        if not index or index['sql'] != 'CREATE UNIQUE INDEX dw6_unique_worker_result_v1 ON dw6_worker_continuation_v1(result_worker_message_id) WHERE result_worker_message_id IS NOT NULL':
            raise ValueError('Worker result uniqueness index differs')
        db.execute('''CREATE TABLE IF NOT EXISTS dw6_worker_recovery_audit_v1 (
            project TEXT NOT NULL, controller_id TEXT NOT NULL, request_id TEXT NOT NULL UNIQUE,
            response_id TEXT NOT NULL UNIQUE, request_sha256 TEXT NOT NULL, response_sha256 TEXT NOT NULL,
            journal_sha256 TEXT NOT NULL, evidence_sha256 TEXT NOT NULL,
            recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(project, controller_id))''')
        db.execute('INSERT INTO dw6_worker_recovery_audit_v1 (project,controller_id,request_id,response_id,request_sha256,response_sha256,journal_sha256,evidence_sha256) VALUES (?,?,?,?,?,?,?,?)',
                   (project, evidence['controller_id'], evidence['request_id'], evidence['response_id'], evidence['request_sha256'], evidence['response_sha256'], evidence['journal_sha256'], digest))
        changed = db.execute("UPDATE dw6_worker_continuation_v1 SET phase='verified',result_worker_message_id=? WHERE project=? AND controller_message_id=? AND phase=? AND result_worker_message_id IS ?", (evidence['response_id'], project, evidence['controller_id'], evidence['grant_phase'], grant['result_worker_message_id'])).rowcount
        if changed != 1:
            raise ValueError('Worker recovery raced another writer')
        db.commit()
    except BaseException:
        db.rollback(); raise
    finally:
        db.close()
    return {'status':'WORKER_RECOVERED_NO_SEND', 'project':project, 'response_id':evidence['response_id'], 'evidence_sha256':digest, 'effects':'SQLITE_AUDIT_AND_VERIFIED_ONLY'}

"""DW6 project-bound read-only bridge to ChatTurnSupervisor.

Pilot boundary only: query the *existing* DW5 project binding, then run exactly
``probe`` or ``watch``. No sends, new grants, SQL writes, or filesystem cleanup.
Do not use this bridge to admit or replay a Worker/Controller model turn.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from types import SimpleNamespace

PROJECT_PATTERN = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}\Z")
ROLES = {"worker": ("worker_conversation", "worker_message_id"),
         "controller": ("controller_conversation", "controller_message_id")}


def project_frontier(*, registry: str, project: str, role: str) -> dict:
    """Open the existing registry in SQLite read-only mode, without migration."""
    if not PROJECT_PATTERN.fullmatch(project) or role not in ROLES:
        raise ValueError("invalid project or role")
    path = Path(registry).resolve()
    if not path.is_file():
        raise ValueError("registry does not exist")
    cid_col, mid_col = ROLES[role]  # fixed allowlisted column names
    connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            f'SELECT project, phase, {cid_col} AS cid, {mid_col} AS mid '
            'FROM dw5_project_binding_v1 WHERE project=?', (project,)
        ).fetchone()
    except sqlite3.Error as exc:
        raise ValueError('missing or unreadable DW5 binding') from exc
    finally:
        connection.close()
    if row is None or row['phase'] != 'ready' or not row['cid'] or not row['mid']:
        raise ValueError('project/role is not at a bound ready frontier')
    return {'project': project, 'role': role,
            'conversation_id': row['cid'], 'bound_message_id': row['mid']}


def worker_watch_frontier(*, registry: str, project: str) -> dict:
    """Bind a Worker watch to the latest durable dispatched continuation."""
    if not PROJECT_PATTERN.fullmatch(project):
        raise ValueError('invalid project')
    path = Path(registry).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        try:
            binding = db.execute('SELECT * FROM dw5_project_binding_v1 WHERE project=?', (project,)).fetchone()
            grant = db.execute('SELECT * FROM dw6_worker_continuation_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1', (project,)).fetchone()
        except sqlite3.Error as exc:
            raise ValueError('missing Worker grant or binding') from exc
    if (not binding or binding['phase'] != 'ready' or not binding['worker_conversation']
        or not grant or grant['phase'] not in ('send_admitted', 'worker_known', 'verified')
        or not grant['worker_message_id'] or not grant['controller_message_id']
        or not isinstance(grant['task'], str) or not grant['task']
        or hashlib.sha256(grant['task'].encode('utf-8')).hexdigest() != grant['task_sha256']):
        raise ValueError('no valid dispatched Worker grant')
    if (grant['phase'] == 'send_admitted' and grant['result_worker_message_id'] is not None
        or grant['phase'] in ('worker_known', 'verified') and not grant['result_worker_message_id']):
        raise ValueError('Worker grant result identity is inconsistent')
    from tools.dw6_worker_continuation_v1 import _prompt
    prompt = _prompt(binding=SimpleNamespace(**dict(binding)), record=dict(grant))
    return {'project': project, 'role': 'worker', 'conversation_id': binding['worker_conversation'],
            'bound_message_id': grant['worker_message_id'], 'controller_id': grant['controller_message_id'],
            'worker_sha256': grant['worker_sha256'], 'controller_sha256': grant['controller_sha256'],
            'task_sha256': grant['task_sha256'], 'prompt_sha256': hashlib.sha256(prompt.encode('utf-8')).hexdigest(),
            'phase': grant['phase'], 'result_id': grant['result_worker_message_id']}


def controller_watch_frontier(*, registry: str, project: str) -> dict:
    """Use the latest durable Controller attempt, not the bootstrap ID."""
    if not PROJECT_PATTERN.fullmatch(project):
        raise ValueError('invalid project')
    path = Path(registry).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        try:
            binding = db.execute('SELECT * FROM dw5_project_binding_v1 WHERE project=?', (project,)).fetchone()
            turn = db.execute('SELECT * FROM dw5_controller_turn_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1', (project,)).fetchone()
        except sqlite3.Error as exc:
            raise ValueError('missing Controller turn or binding') from exc
    if (not binding or binding['phase'] != 'ready' or not binding['controller_conversation']
            or not turn or turn['phase'] not in ('send_admitted', 'controller_known')
            or not turn['predecessor_message_id'] or not turn['worker_message_id']
            or not re.fullmatch(r'[a-f0-9]{64}', turn['worker_sha256'] or '')):
        raise ValueError('no valid ambiguous Controller turn')
    result_id = turn['controller_message_id']
    if (turn['phase'] == 'send_admitted' and result_id is not None
            or turn['phase'] == 'controller_known' and not result_id):
        raise ValueError('Controller result identity is inconsistent')
    cid, pred = binding['controller_conversation'], turn['predecessor_message_id']
    expected = path.parent / 'dw6_supervised_journals' / 'controller' / (
        hashlib.sha256((cid + '|' + pred).encode('utf-8')).hexdigest() + '.jsonl')
    return {'project': project, 'role': 'controller', 'conversation_id': cid,
            'bound_message_id': pred, 'worker_id': turn['worker_message_id'],
            'worker_sha256': turn['worker_sha256'], 'phase': turn['phase'],
            'result_id': result_id, 'journal_path': str(expected.resolve())}


def validate_controller_journal(path: str, frontier: dict) -> tuple[dict, str | None]:
    if Path(path).resolve(strict=True) != Path(frontier['journal_path']):
        raise ValueError('Controller watch journal is not bound to the durable attempt')
    baseline, request_id = journal_request_identity(path)
    events = [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]
    fences = [e for e in events if isinstance(e, dict) and e.get('event') == 'dw6_external_fence_committed']
    if (baseline.get('conversation_id') != frontier['conversation_id']
            or baseline.get('baseline_assistant_id') != frontier['bound_message_id']
            or baseline.get('dispatch_identity_required') is not True
            or not re.fullmatch(r'[a-f0-9]{64}', baseline.get('prompt_sha256') or '')
            or len(fences) != 1 or fences[0].get('chat_id') != frontier['conversation_id']
            or fences[0].get('baseline_assistant_id') != frontier['bound_message_id']
            or fences[0].get('prompt_sha256') != baseline.get('prompt_sha256')):
        raise ValueError('Controller journal does not match admitted frontier')
    return baseline, request_id


def journal_chat_id(path: str) -> str:
    """Read only the first baseline in an existing lab journal."""
    file = Path(path)
    if not file.is_file():
        raise ValueError('watch journal does not exist')
    found = None
    for line in file.read_text(encoding='utf-8').splitlines():
        try:
            event = json.loads(line)
        except ValueError as exc:
            raise ValueError('invalid journal JSON') from exc
        if event.get('event') == 'baseline':
            if found is not None:
                raise ValueError('multiple journal baselines')
            found = event.get('conversation_id')
    if not isinstance(found, str) or not found:
        raise ValueError('journal baseline missing conversation identity')
    return found


def journal_request_identity(path: str) -> tuple[dict, str | None]:
    """Read the durable baseline and request ID; never infer an ID from text."""
    baseline = None
    request_id = None
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        try:
            event = json.loads(line)
        except ValueError as exc:
            raise ValueError('invalid journal JSON') from exc
        if not isinstance(event, dict):
            raise ValueError('invalid journal event')
        if event.get('event') == 'baseline':
            if baseline is not None:
                raise ValueError('multiple journal baselines')
            baseline = event
        elif event.get('event') == 'dispatch_identity':
            value = event.get('request_message_id')
            if not isinstance(value, str) or not value or request_id is not None:
                raise ValueError('invalid or conflicting request identity')
            request_id = value
            identity_event = event
    if baseline is None:
        raise ValueError('journal baseline missing')
    if request_id and baseline.get('dispatch_ack_required') is True:
        if (identity_event.get('dispatch_ack_protocol') != 1
                or identity_event.get('conversation_id') != baseline.get('conversation_id')
                or identity_event.get('parent_message_id') != baseline.get('baseline_assistant_id')):
            raise ValueError('journal dispatch ACK identity differs')
    return baseline, request_id


def validate_worker_journal(path: str, frontier: dict) -> tuple[dict, str | None]:
    baseline, request_id = journal_request_identity(path)
    events = [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]
    fences = [event for event in events if isinstance(event, dict) and event.get('event') == 'dw6_external_fence_committed']
    if (baseline.get('conversation_id') != frontier['conversation_id']
        or baseline.get('baseline_assistant_id') != frontier['bound_message_id']
        or baseline.get('dispatch_identity_required') is not True
        or baseline.get('prompt_sha256') != frontier['prompt_sha256']
        or len(fences) != 1 or fences[0].get('chat_id') != frontier['conversation_id']
        or fences[0].get('baseline_assistant_id') != frontier['bound_message_id']
        or fences[0].get('prompt_sha256') != frontier['prompt_sha256']):
        raise ValueError('Worker journal does not match admitted frontier')
    return baseline, request_id


def supervised_read_command(args, frontier: dict) -> list[str]:
    supervisor = Path(args.supervisor_file).resolve(strict=True)
    if not supervisor.is_file() or supervisor.name != 'chat_turn_supervisor.py':
        raise ValueError('expected a verified local chat_turn_supervisor.py')
    command = [sys.executable, '-u', str(supervisor)]
    if args.action == 'probe':
        command += [
            'probe', '--auth', args.auth_file,
            '--chat-id', frontier['conversation_id'],
            '--read-timeout', str(args.read_timeout),
            '--read-budget-seconds', str(args.read_budget_seconds),
            '--read-attempts', str(args.read_attempts),
            '--recovery-budget-seconds', str(args.recovery_budget_seconds),
            '--retry-delay-seconds', str(args.retry_delay_seconds),
            '--status-hint', str(args.status_hint),
        ]
    elif args.action == 'watch':
        if journal_chat_id(args.journal) != frontier['conversation_id']:
            raise ValueError('watch journal conversation does not match bound project chat')
        baseline, _ = journal_request_identity(args.journal)
        if baseline.get('baseline_assistant_id') != frontier.get('bound_message_id'):
            raise ValueError('watch journal predecessor does not match bound frontier')
        if frontier.get('role') == 'worker':
            validate_worker_journal(args.journal, frontier)
        elif frontier.get('role') == 'controller':
            validate_controller_journal(args.journal, frontier)
        command += [
            'watch', '--auth', args.auth_file, '--journal', args.journal,
            '--read-timeout', str(args.read_timeout),
            '--read-budget-seconds', str(args.read_budget_seconds),
            '--status-hint', str(args.status_hint),
            '--max-seconds', str(args.max_seconds),
            '--prepare-seconds', str(args.prepare_seconds),
        ]
    else:
        raise ValueError('send and mutation commands are not supported')
    return command


def execute_readonly(command: list[str], *, timeout: float):
    """Group-contained CLI invocation; kill reader descendants on timeout."""
    opts = dict(stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding='utf-8',
                errors='replace')
    if os.name == 'nt':
        opts['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        opts['start_new_session'] = True
    proc = subprocess.Popen(command, **opts)
    try:
        stdout, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == 'nt':
            try:
                subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],
                               stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        proc.communicate(timeout=10)
        raise
    return proc.returncode, stdout


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('probe', 'watch'))
    parser.add_argument('--project', required=True)
    parser.add_argument('--role', choices=('worker', 'controller'), required=True)
    parser.add_argument('--registry', default='.codexia/simple_work_v0.sqlite3')
    parser.add_argument('--auth-file', required=True)
    parser.add_argument('--supervisor-file', required=True)
    parser.add_argument('--journal')
    parser.add_argument('--read-timeout', type=int, default=15)
    parser.add_argument('--read-budget-seconds', type=int, default=30)
    parser.add_argument('--read-attempts', type=int, default=3)
    parser.add_argument('--recovery-budget-seconds', type=int, default=75)
    parser.add_argument('--retry-delay-seconds', type=int, default=1)
    parser.add_argument('--status-hint', type=int, choices=(5, 10, 20), default=5)
    parser.add_argument('--prepare-seconds', type=int, default=180)
    parser.add_argument('--max-seconds', type=int, default=1800)
    args = parser.parse_args(argv)
    try:
        if args.action == 'watch' and not args.journal:
            raise ValueError('watch requires an existing journal')
        if args.action == 'watch':
            watch_frontier = worker_watch_frontier if args.role == 'worker' else controller_watch_frontier
            validate_journal = validate_worker_journal if args.role == 'worker' else validate_controller_journal
            frontier = watch_frontier(registry=args.registry, project=args.project)
            watch_journal_identity = validate_journal(args.journal, frontier)
        else:
            frontier = project_frontier(registry=args.registry, project=args.project, role=args.role)
        command = supervised_read_command(args, frontier)
        # Avoid accidental command logging: args include the local auth path.
        returncode, output = execute_readonly(
            command, timeout=(args.max_seconds if args.action == 'watch'
                              else args.recovery_budget_seconds) + 30)
        rows = []
        for line in output.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get('event') in ('probe_summary', 'summary'):
                rows.append(event)
        final = rows[-1] if rows else {}
        if args.action == 'probe':
            state = final.get('status') if isinstance(final.get('status'), dict) else {}
            observed_id = state.get('message_id')
            outcome = ('FRONTIER_MATCH' if returncode == 0 and
                       observed_id == frontier['bound_message_id'] else
                       'FRONTIER_CHANGED' if returncode == 0 else
                       'READ_UNAVAILABLE')
        else:
            observed_id = final.get('assistant_id')
            if watch_frontier(registry=args.registry, project=args.project) != frontier:
                raise ValueError('durable turn changed while watching')
            if validate_journal(args.journal, frontier) != watch_journal_identity:
                raise ValueError('journal identity changed while watching')
            baseline, request_id = journal_request_identity(args.journal)
            if final.get('watch_session_id') is not None or baseline.get('dispatch_ack_required') is True:
                from tools.dw6_journal_evidence_v1 import final_summary
                durable = final_summary([json.loads(line) for line in Path(args.journal).read_text(encoding='utf-8').splitlines() if line.strip()])
                if durable != final or final.get('watch_session_id') is None:
                    raise ValueError('watch stdout differs from durable session summary')
            verification = final.get('verification')
            exact_identity = (
                baseline.get('dispatch_identity_required') is True
                and bool(request_id)
                and isinstance(verification, dict)
                and verification.get('state') == 'verified'
                and verification.get('user_id') == request_id
                and verification.get('assistant_id') == observed_id
                and bool(observed_id)
                and (frontier.get('result_id') is None or frontier['result_id'] == observed_id)
            )
            outcome = ('WATCH_VERIFIED' if returncode == 0 and
                       final.get('result') == 'VERIFIED' and exact_identity
                       else 'WATCH_UNRESOLVED')
        print(json.dumps({'event':'dw6_supervisor_read_only', 'project':args.project,
                          'role':args.role, 'outcome':outcome,
                          'bound_message_id':frontier['bound_message_id'],
                          'observed_message_id':observed_id, 'model_sends':0},
                         ensure_ascii=False))
        return 0 if outcome in ('FRONTIER_MATCH', 'WATCH_VERIFIED') else 2
    except (ValueError, sqlite3.Error, OSError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({'event':'dw6_supervisor_read_only',
                          'outcome':'READ_ONLY_STOP', 'reason':type(exc).__name__,
                          'model_sends':0}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())

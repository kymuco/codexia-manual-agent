"""One-shot DW6 rejected-Work replan; arm locally, send only through supervised DW6.

The old Work is immutable.  An armed repair is a new bounded Worker cognition
turn, not approval to execute commands. No network access occurs in inspect/arm.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys


def _sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _sidecar(registry, project, controller_id):
    with registry._open() as db:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dw6_replan_v1'").fetchone()
        if not exists:
            return None
        return db.execute('SELECT * FROM dw6_replan_v1 WHERE project=? AND controller_message_id=?',
                          (project, controller_id)).fetchone()


def _ensure_table(db):
    db.execute('''CREATE TABLE IF NOT EXISTS dw6_replan_v1 (
        project TEXT NOT NULL, controller_message_id TEXT NOT NULL,
        worker_message_id TEXT NOT NULL, work_id TEXT NOT NULL,
        plan_sha256 TEXT NOT NULL, work_revision INTEGER NOT NULL,
        feedback_sha256 TEXT NOT NULL,
        task_sha256 TEXT NOT NULL,
        PRIMARY KEY(project, controller_message_id)
    )''')


def rejected_work(*, registry, project, store_path, work_id):
    """Validate exactly one unchanged, rejected and unexecuted Work. Offline."""
    from codexia_manual_agent.work_core import SqliteWorkStore
    from tools.dw_codexia_shell_plan_v1 import _status, _decision
    from tools.dw6_governed_work_loop_v1 import _last_review
    binding = registry.require_ready(project)
    work_store = SqliteWorkStore(store_path)
    status = _status(work_store, work_id)
    decision = _decision(work_store, work_id)
    with registry._open() as db:
        last = db.execute('''SELECT * FROM dw5_controller_turn_v1
            WHERE project=? ORDER BY rowid DESC LIMIT 1''',(project,)).fetchone()
    if (
        status['work_id'] != work_id or status['project'] != project
        or status['repo'] != binding.repo or status['workspace'] != binding.workspace
        or status['worker_conversation'] != binding.worker_conversation
        or status['controller_conversation'] != binding.controller_conversation
        or status['plan']['decision'] != 'commands'
        or not status['review_recorded']
        or _last_review(work_store, work_id) != 'REJECT ' + status['plan_sha256']
        or bool(status['results']) or bool(status['post_handoff']) or bool(status['post_receipt'])
        or last is None or last['phase'] != 'ready'
        or last['controller_message_id'] != status['controller_message_id']
        or last['worker_message_id'] != status['worker_message_id']
        or last['worker_sha256'] != decision.source.source_sha256
        or decision.controller_sha256 != _sha(decision.controller_text)
    ):
        raise ValueError('replan requires the exact current unexecuted HUMAN-rejected Work')
    return status, decision


def replan_task(work_id, plan_sha, reason):
    from tools.dw6_worker_continuation_v1 import _goal
    if type(reason) is not str or not 15 <= len(reason.strip()) <= 135 or any(c in reason for c in '\r\n\x00'):
        raise ValueError('human feedback requires 15..135 single-line characters')
    if not re.fullmatch(r'[a-f0-9]{64}', plan_sha):
        raise ValueError('invalid plan digest')
    task = (
        f'REPLAN Work {work_id}; rejected SHA256={plan_sha}. '
        f'HUMAN: {reason.strip()}. '
        'Every PowerShell step runs in a fresh process; define needed functions '
        'and variables in EACH step. Read PI only; bound stdout. '
        'Request separate Controller/HUMAN approval. Never execute, edit, or reuse old Work.'
    )
    return _goal(task)


def arm_replan(*, registry, project, store_path, work_id, expected_plan,
               reason, confirm=input):
    from tools.dw6_worker_continuation_v1 import WorkerContinuationStore
    status, decision = rejected_work(registry=registry, project=project,
                                     store_path=store_path, work_id=work_id)
    if status['plan_sha256'] != expected_plan:
        raise ValueError('expected plan digest differs')
    task = replan_task(work_id, expected_plan, reason)
    grant = _sha(json.dumps([project, status['worker_message_id'],
        status['controller_message_id'], work_id, expected_plan, task],
        ensure_ascii=False, separators=(',', ':')))
    print('REJECTED_WORK='+work_id+'\nOLD_PLAN_SHA256='+expected_plan,
          '\nREPLAN_TASK='+task+'\nGRANT_SHA256='+grant, file=sys.stderr)
    print('MODEL_SENDS=0; COMMAND_EXECUTIONS=0', file=sys.stderr)
    if confirm('Type ARM-REPLAN '+grant[:12]+': ').strip() != 'ARM-REPLAN '+grant[:12]:
        raise ValueError('human declined replan')

    continuation = WorkerContinuationStore(registry)
    continuation._ensure_schema()
    with registry._open() as db:
        _ensure_table(db)
        latest = db.execute('SELECT phase FROM dw6_worker_continuation_v1 WHERE project=? ORDER BY rowid DESC LIMIT 1',
                            (project,)).fetchone()
        if latest and latest['phase'] in {'armed', 'send_admitted', 'worker_known'}:
            raise ValueError('existing Worker grant/send active or ambiguous')
        if db.execute('SELECT 1 FROM dw6_worker_continuation_v1 WHERE project=? AND controller_message_id=?',
                      (project,status['controller_message_id'])).fetchone():
            raise ValueError('this controller predecessor already used')
        if db.execute('SELECT 1 FROM dw6_replan_v1 WHERE project=? AND controller_message_id=?',
                      (project,status['controller_message_id'])).fetchone():
            raise ValueError('replan predecessor already used')
        db.execute('''INSERT INTO dw6_worker_continuation_v1
            (project, controller_message_id, controller_sha256, worker_message_id,
             worker_sha256, task, task_sha256, phase)
            VALUES (?,?,?,?,?,?,?,'armed')''',
            (project, status['controller_message_id'], decision.controller_sha256,
             status['worker_message_id'], decision.source.source_sha256,
             task, _sha(task)))
        db.execute('''INSERT INTO dw6_replan_v1
            (project, controller_message_id, worker_message_id, work_id,
             plan_sha256, work_revision, feedback_sha256, task_sha256) VALUES (?,?,?,?,?,?,?,?)''',
            (project, status['controller_message_id'],status['worker_message_id'],
             work_id, expected_plan, status['revision'], _sha(reason.strip()), _sha(task)))
    return {'status':'REPLAN_ARMED_NO_SEND', 'work_id':work_id,
            'plan_sha256':expected_plan, 'task_sha256':_sha(task),
            'controller_message_id':status['controller_message_id'],
            'worker_message_id':status['worker_message_id'], 'model_sends':0}


def replan_frontier(state, registry, store_path):
    """Pure projection of the replan grant over DW6 rejected/worker-moved."""
    action = state.get('next_action')
    if action not in {'rejected','blocked_worker_frontier_moved'}:
        return {}
    row = _sidecar(registry,state['project'],state['controller_message_id'])
    if row is None:
        return {}
    from tools.dw6_worker_continuation_v1 import WorkerContinuationStore
    grant = WorkerContinuationStore(registry).latest(state['project'])
    if (
        row['work_id'] != state.get('work_id') or row['plan_sha256'] != state.get('plan_sha256')
        or grant is None or grant['controller_message_id'] != state['controller_message_id']
        or grant['worker_message_id'] != row['worker_message_id']
        or grant['task_sha256'] != row['task_sha256']
    ):
        return {'next_action':'blocked_stale_replan_grant'}
    try:
        current, _ = rejected_work(registry=registry, project=state['project'],
                                   store_path=store_path, work_id=row['work_id'])
        if current['revision'] != row['work_revision']:
            raise ValueError('old Work revision changed')
    except (ValueError, KeyError):
        return {'next_action':'blocked_stale_replan_grant'}
    phase = grant['phase']
    if phase in {'send_admitted','worker_known'}:
        return {'next_action':'blocked_ambiguous_worker_send',
                'worker_continuation_phase':phase}
    if action == 'blocked_worker_frontier_moved':
        if phase == 'verified' and grant['result_worker_message_id'] == state['worker_message_id']:
            return {'next_action':'interpret','replan_from_work_id':row['work_id'],
                    'replan_from_plan_sha256':row['plan_sha256']}
        return {'next_action':'blocked_worker_frontier_moved'}
    if phase == 'armed' and state['worker_message_id'] == row['worker_message_id']:
        return {'next_action':'continue_worker','worker_continuation_phase':'armed',
                'worker_task_sha256':grant['task_sha256'],
                'replan_work_id':row['work_id'], 'replan_plan_sha256':row['plan_sha256']}
    return {'next_action':'blocked_replan_frontier_not_advanced'}


def verify_replan_send(*, state, registry, client, store_path):
    """Recheck rejected Work, both canonical messages and grant before admission."""
    from tools.dw_codexia_controller_command_v1 import _latest
    from tools.dw6_worker_continuation_v1 import WorkerContinuationStore
    from codexia_manual_agent.workflow_runtime.chat_command_plan_v1 import ChatCommandSource
    from codexia_manual_agent.workflow_runtime.controller_command_v1 import ControllerCommandDecision
    if state.get('next_action') != 'continue_worker' or not state.get('replan_work_id'):
        raise ValueError('not armed replan frontier')
    work, _ = rejected_work(registry=registry,project=state['project'],
                             store_path=store_path,work_id=state['replan_work_id'])
    if (
        state['work_id'] != work['work_id']
        or state['replan_plan_sha256'] != work['plan_sha256']
        or state['worker_message_id'] != work['worker_message_id']
        or state['controller_message_id'] != work['controller_message_id']
        or state['worker_advanced'] is not False
        or state['controller_phase'] != 'ready'
    ):
        raise ValueError('rejected Work frontier has changed; no send')
    row = _sidecar(registry,state['project'],state['controller_message_id'])
    grant = WorkerContinuationStore(registry).latest(state['project'])
    if (row is None or row['work_id'] != work['work_id']
        or row['plan_sha256'] != work['plan_sha256']
        or row['work_revision'] != work['revision'] or grant is None
        or grant['phase'] != 'armed' or row['task_sha256'] != grant['task_sha256']):
        raise ValueError('stale replan grant; no send')
    binding = registry.require_ready(state['project'])
    worker = _latest(client,binding.worker_conversation)
    controller = _latest(client,binding.controller_conversation)
    if (worker.message_id != work['worker_message_id']
        or controller.message_id != work['controller_message_id']
        or grant['worker_sha256'] != _sha(worker.text)
        or grant['controller_sha256'] != _sha(controller.text)):
        raise ValueError('canonical messages changed; no send')
    source = ChatCommandSource(project=binding.project,repo=binding.repo,
        workspace=binding.workspace,conversation_id=binding.worker_conversation,
        source_message_id=worker.message_id,source_text=worker.text,
        source_sha256=_sha(worker.text))
    decision = ControllerCommandDecision.from_messages(
        source=source, controller_conversation_id=binding.controller_conversation,
        controller_message_id=controller.message_id,controller_text=controller.text)
    if decision.plan.decision != 'commands' or decision.plan.digest != work['plan_sha256']:
        raise ValueError('controller decision differs from rejected Work')
    return binding,worker,controller


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('inspect','arm','status'))
    parser.add_argument('--project', required=True)
    parser.add_argument('--work-id', required=True)
    parser.add_argument('--plan-sha256', required=True)
    parser.add_argument('--reason', default='')
    parser.add_argument('--registry', default='.codexia/simple_work_v0.sqlite3')
    parser.add_argument('--store', default='.codexia/controller-shell-work.sqlite3')
    args = parser.parse_args(argv)
    try:
        from tools.dw_codexia_project_bootstrap_v1 import DW5ProjectRegistry
        registry = DW5ProjectRegistry(args.registry)
        status, _ = rejected_work(registry=registry,project=args.project,
                                  store_path=args.store,work_id=args.work_id)
        if status['plan_sha256'] != args.plan_sha256:
            raise ValueError('expected plan hash differs')
        if args.action == 'inspect':
            result = {'status':'REJECTED_WORK_VERIFIED','work_id':args.work_id,
                      'plan_sha256':status['plan_sha256'],'revision':status['revision'],
                      'executed_steps':0,'effects':'NONE'}
        elif args.action == 'status':
            row = _sidecar(registry,args.project,status['controller_message_id'])
            if row is None:
                result = {'status':'NO_REPLAN_GRANT', 'work_id':args.work_id, 'model_sends':0}
            else:
                from tools.dw6_worker_continuation_v1 import WorkerContinuationStore
                grant = WorkerContinuationStore(registry).latest(args.project)
                if (grant is None or grant['controller_message_id'] != status['controller_message_id']
                    or row['work_id'] != args.work_id or row['plan_sha256'] != args.plan_sha256
                    or row['work_revision'] != status['revision'] or row['task_sha256'] != grant['task_sha256']):
                    raise ValueError('replan grant is inconsistent')
                result = {'status':'REPLAN_GRANT_STATUS', 'work_id':args.work_id,
                          'phase':grant['phase'], 'task_sha256':grant['task_sha256'],
                          'worker_message_id':grant['worker_message_id'],
                          'controller_message_id':grant['controller_message_id'],
                          'result_worker_message_id':grant['result_worker_message_id'],
                          'model_sends':0, 'effects':'NONE'}
        else:
            result = arm_replan(registry=registry,project=args.project,
                store_path=args.store,work_id=args.work_id,
                expected_plan=args.plan_sha256,reason=args.reason)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0
    except (EOFError,KeyboardInterrupt):
        print('REPLAN INTERRUPTED: no send attempted',file=sys.stderr)
        return 130
    except Exception as exc:
        print(f'REPLAN STOPPED ({type(exc).__name__}): {exc}',file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())

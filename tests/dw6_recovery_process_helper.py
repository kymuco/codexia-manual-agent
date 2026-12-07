"""Subprocess-only fault injector for disposable DW6 recovery fixtures."""
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from tools import dw6_supervisor_recovery_v1 as recovery


def main():
    config = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    mode = config['mode']
    if mode == 'writer':
        Path(config['started']).write_text('started', encoding='utf-8')
        with sqlite3.connect(config['registry'], timeout=10) as db:
            Path(config['connected']).write_text('connected', encoding='utf-8')
            changed = db.execute(
                "UPDATE dw5_controller_turn_v1 SET controller_message_id=?, phase='controller_known' "
                "WHERE project=? AND predecessor_message_id=? AND phase='send_admitted'",
                (config['response'], config['project'], config['predecessor']),
            ).rowcount
        Path(config['result']).write_text(str(changed), encoding='utf-8')
        return

    data = config['messages']
    class Reader:
        def get_messages(self, conversation, **kwargs):
            if conversation == config['worker_conversation']:
                return [SimpleNamespace(**data['worker'])]
            assert conversation == config['controller_conversation']
            return [SimpleNamespace(**data[key]) for key in ('predecessor', 'request', 'response')]

    original_connect = sqlite3.connect
    class FaultConnection(sqlite3.Connection):
        def execute(self, sql, *args):
            if mode == 'crash_before_audit' and sql.startswith('INSERT INTO dw6_controller_recovery_audit_v1'):
                os._exit(71)
            if mode == 'pause_after_authority' and sql.startswith('CREATE UNIQUE INDEX'):
                Path(config['paused']).write_text('paused', encoding='utf-8')
                deadline = time.monotonic() + 10
                while not Path(config['resume']).exists():
                    if time.monotonic() >= deadline:
                        raise TimeoutError('test barrier timed out')
                    time.sleep(0.01)
            result = super().execute(sql, *args)
            if mode == 'crash_after_audit' and sql.startswith('INSERT INTO dw6_controller_recovery_audit_v1'):
                os._exit(72)
            if mode == 'crash_after_update' and sql.startswith('UPDATE dw5_controller_turn_v1 SET controller_message_id='):
                os._exit(73)
            return result

        def commit(self):
            result = super().commit()
            if mode == 'crash_after_commit':
                os._exit(74)
            return result

    def connect(*args, **kwargs):
        if not kwargs.get('uri'):
            kwargs['factory'] = FaultConnection
        return original_connect(*args, **kwargs)

    recovery.sqlite3.connect = connect
    recovery.recover(
        registry=config['registry'], project=config['project'], journal=config['journal'],
        client=Reader(), confirm=lambda prompt: prompt.removeprefix('Type ').removesuffix(': '),
    )


if __name__ == '__main__':
    main()

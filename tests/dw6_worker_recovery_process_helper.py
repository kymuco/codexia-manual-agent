"""Crash-injection helper for disposable Worker recovery fixtures."""
import json
import os
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

from tools import dw6_worker_recovery_v1 as recovery


def main():
    config = json.loads(Path(sys.argv[1]).read_text(encoding='utf8'))
    data = config['messages']
    class Reader:
        def get_messages(self, cid, **kwargs):
            if cid == 'controller-chat': return [SimpleNamespace(**data['controller'])]
            assert cid == 'worker-chat'
            return [SimpleNamespace(**data[key]) for key in ('predecessor', 'request', 'answer')]
    original = sqlite3.connect
    class FaultConnection(sqlite3.Connection):
        def execute(self, sql, *args):
            mode = config['mode']
            if mode == 'before_audit' and sql.startswith('INSERT INTO dw6_worker_recovery_audit_v1'):
                os._exit(71)
            result = super().execute(sql, *args)
            if mode == 'after_audit' and sql.startswith('INSERT INTO dw6_worker_recovery_audit_v1'):
                os._exit(72)
            if mode == 'after_update' and sql.startswith('UPDATE dw6_worker_continuation_v1 SET phase='):
                os._exit(73)
            return result
        def commit(self):
            result = super().commit()
            if config['mode'] == 'after_commit': os._exit(74)
            return result
    def connect(*args, **kwargs):
        if not kwargs.get('uri'): kwargs['factory'] = FaultConnection
        return original(*args, **kwargs)
    recovery.sqlite3.connect = connect
    recovery.recover(registry=config['registry'],project='lab',journal=config['journal'],client=Reader(),
                     confirm=lambda prompt:prompt.removeprefix('Type ').removesuffix(': '))


if __name__ == '__main__': main()

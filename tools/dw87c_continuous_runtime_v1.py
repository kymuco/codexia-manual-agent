"""Bounded foreground program runner. Reuses canonical Gen2 progression.

No experimental capabilities, no retry of unknown effects, no completion.
A durable stop and program revocation share one SQLite transaction. Hard crash
before that transaction leaves the native ledger as the resume authority.
Trusted single directory owner; no protection from arbitrary local Python.
"""
from pathlib import Path
import json
from tools import dw87b_program_cognition_host_v1 as m
from tools import dw87b_program_conversation_v1 as d
from tools.dw85_standalone_driver_v1 import owner
from tools.dw86_research_evidence_v1 import EvidenceError

POLICY = 'dw87c-v1; 4 slices of 64 Gen2 steps; stop on uncertainty/error; atomic stop+revoke; no replay or completion'
SCHEMA = 'codexia.dw87c.stop.v1'

class Runtime:
    def __init__(self, program):
        m.require(type(program) is d.Program, 'RUNTIME_PROGRAM_TYPE')
        self.program, self.a = program, program.a
        self.control = self.a.store.path.resolve().parent / 'runtime-control'
        m.require(self.control.is_dir() and not self.control.is_symlink(), 'RUNTIME_CONTROL_MISSING')

    def _read(self, db):
        revoked = self.a._load(db)
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runtime_stop'").fetchone()
        if not exists: return None
        rows = db.execute('SELECT material,digest FROM runtime_stop').fetchall()
        if not rows: return None
        m.require(len(rows)==1 and revoked, 'RUNTIME_STOP_LEDGER_CHANGED')
        raw, dig = rows[0]
        m.require(m.sha(raw)==dig, 'RUNTIME_STOP_DIGEST_CHANGED')
        v = json.loads(raw)
        m.require(m.canonical(v)==raw and v['schema']==SCHEMA and v['program_digest']==self.a.scope.digest and v['policy']==POLICY and v['grant_revoked'] is True, 'RUNTIME_STOP_SCOPE_CHANGED')
        m.require(v['send_admissions']==db.execute('SELECT coalesce(sum(send_admitted),0) FROM turn').fetchone()[0], 'RUNTIME_STOP_TURN_COUNT_CHANGED')
        return {**v, 'stop_sha256':dig}

    def status(self):
        with self.a._tx() as db: stop = self._read(db)
        return {'authority': self.a.status(), 'stop':stop}

    def _seal(self, reason, result=None, error=None):
        with self.a._tx() as db:
            old = self._read(db)
            if old is not None: return old
            self.a._load(db)
            sends = db.execute('SELECT coalesce(sum(send_admitted),0) FROM turn').fetchone()[0]
            value = dict(schema=SCHEMA,policy=POLICY,program_digest=self.a.scope.digest,reason=reason,result=result,error=error,send_admissions=sends,grant_revoked=True,execution_authorized=False,publication_authorized=False,scientific_validity_verified=False,work_completion=False)
            raw=m.canonical(value); dig=m.sha(raw)
            db.execute('CREATE TABLE IF NOT EXISTS runtime_stop(id INTEGER PRIMARY KEY CHECK(id=1),material TEXT NOT NULL,digest TEXT NOT NULL)')
            db.execute('INSERT INTO runtime_stop VALUES(1,?,?)',(raw,dig))
            db.execute('UPDATE program SET revoked=1 WHERE id=1')
        return {**value,'stop_sha256':dig}

    def _frontier(self):
        a=self.a; status=a.status()
        return (a.store.snapshot(a.scope.parent_id).revision, tuple((k,w,a.store.snapshot(w).revision) for k,w,_ in status['children']), tuple(status['turns']))

    def run(self):
        with owner(self.control):
            status=self.status()
            if status['stop'] is not None: return status['stop']
            if status['authority']['revoked']: return self._seal('revoked_before_run')
            if status['authority']['expired']: return self._seal('expired_before_run')
            result=None
            try:
                for _ in range(4):
                    before=self._frontier()
                    result=self.program.drive(max_steps=64)
                    if result['reason']!='bound_exhausted': return self._seal(result['reason'],result)
                    if self._frontier()==before: return self._seal('no_progress',result)
                return self._seal('runtime_slice_budget_exhausted',result)
            except KeyboardInterrupt:
                return self._seal('operator_interrupted',result)
            except (m.ProgramDenied,EvidenceError) as e:
                return self._seal('validation_or_authority_stop',result,{'type':type(e).__name__,'code':str(e)[:512]})
            except Exception as e:
                # Unknown transport or internal failure: preserve native ledger;
                # do not retry or claim failure of the underlying external action.
                return self._seal('recovery_required',result,{'type':type(e).__name__})

    def revoke(self):
        with owner(self.control): return self._seal('operator_revoked')

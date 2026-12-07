"""No-send DW6 bridge regression tests; no ChatGPT access."""
from pathlib import Path
from contextlib import closing
import json
import sqlite3
import sys
import tempfile
import types
import unittest
import hashlib
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import dw6_supervisor_bridge_v1 as bridge


class BridgeTests(unittest.TestCase):
    def setup(self,tmp,*,phase='ready'):
        registry=Path(tmp)/'registry.sqlite3'
        with closing(sqlite3.connect(registry)) as db, db:
            db.execute('CREATE TABLE dw5_project_binding_v1 ('
                       'project TEXT, phase TEXT, worker_conversation TEXT, '
                       'worker_message_id TEXT, controller_conversation TEXT, '
                       'controller_message_id TEXT, repo TEXT, workspace TEXT)')
            db.execute('INSERT INTO dw5_project_binding_v1 VALUES (?,?,?,?,?,?,?,?)',
                       ('pi',phase,'worker-cid','worker-id','controller-cid','controller-id','test/repo',str(tmp)))
        return str(registry)

    def add_grant(self, registry, *, predecessor='worker-id', phase='send_admitted', result=None, controller='controller-id', task='Bounded test task'):
        with closing(sqlite3.connect(registry)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS dw6_worker_continuation_v1 ('
                       'project TEXT,controller_message_id TEXT,controller_sha256 TEXT,'
                       'worker_message_id TEXT,worker_sha256 TEXT,task TEXT,task_sha256 TEXT,'
                       'phase TEXT,result_worker_message_id TEXT)')
            db.execute('INSERT INTO dw6_worker_continuation_v1 VALUES (?,?,?,?,?,?,?,?,?)',
                       ('pi',controller,'c'*64,predecessor,'w'*64,task,hashlib.sha256(task.encode()).hexdigest(),phase,result))
        return bridge.worker_watch_frontier(registry=registry,project='pi') if phase in ('send_admitted','worker_known','verified') else None

    def test_readonly_registry_identity(self):
        with tempfile.TemporaryDirectory() as d:
            registry=self.setup(d)
            before=Path(registry).stat().st_mtime_ns
            actual=bridge.project_frontier(registry=registry,project='pi',role='worker')
            self.assertEqual(actual['conversation_id'],'worker-cid')
            self.assertEqual(Path(registry).stat().st_mtime_ns,before)

    def test_missing_or_unready_binding_blocks(self):
        with tempfile.TemporaryDirectory() as d:
            registry=self.setup(d,phase='send_admitted')
            with self.assertRaises(ValueError):
                bridge.project_frontier(registry=registry,project='pi',role='controller')
            with self.assertRaises(ValueError):
                bridge.project_frontier(registry=registry,project='other',role='worker')

    def test_exact_watch_journal_binding(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'journal.jsonl'
            path.write_text(json.dumps({'event':'baseline','conversation_id':'wrong-cid'})+'\n')
            args=types.SimpleNamespace(supervisor_file=str(Path(d)/'chat_turn_supervisor.py'),
                    action='watch',auth_file='auth',journal=str(path),read_timeout=15,
                    read_budget_seconds=30,status_hint=5,max_seconds=300,prepare_seconds=180)
            Path(args.supervisor_file).write_text('# stub')
            with self.assertRaisesRegex(ValueError, 'does not match'):
                bridge.supervised_read_command(args,{'conversation_id':'worker-cid'})

    def test_probe_invokes_only_safe_read_command(self):
        with tempfile.TemporaryDirectory() as d:
            registry=self.setup(d)
            script=Path(d)/'chat_turn_supervisor.py'
            script.write_text('# fake subprocess path')
            captured=[]
            def run(cmd, **kwargs):
                captured.append(cmd)
                event={'event':'probe_summary','outcome':'ok',
                       'status':{'message_id':'worker-id'},'model_sends':0}
                return types.SimpleNamespace(returncode=0,stdout=json.dumps(event))
            with patch.object(bridge,'execute_readonly',side_effect=lambda cmd,**kwargs: (0,run(cmd,**kwargs).stdout)):
                with patch('builtins.print') as print_stub:
                    rc=bridge.main(['probe','--registry',registry,'--project','pi',
                                  '--role','worker','--auth-file','local-auth',
                                  '--supervisor-file',str(script)])
            self.assertEqual(rc,0)
            self.assertEqual(len(captured),1)
            self.assertEqual(captured[0][3],'probe')
            self.assertNotIn('run',captured[0])
            output=json.loads(print_stub.call_args.args[0])
            self.assertEqual(output['model_sends'],0)
            self.assertEqual(output['outcome'],'FRONTIER_MATCH')

    def test_watch_requires_bound_predecessor_and_exact_request_identity(self):
        for request_id, observed_user, expected in (
            ('request-1','request-1','WATCH_VERIFIED'),
            ('request-1','other','WATCH_UNRESOLVED'),
            (None,'request-1','WATCH_UNRESOLVED'),
        ):
            with self.subTest(request_id=request_id,observed_user=observed_user), tempfile.TemporaryDirectory() as d:
                registry=self.setup(d); script=Path(d)/'chat_turn_supervisor.py'
                script.write_text('# fake')
                frontier=self.add_grant(registry)
                journal=Path(d)/'journal.jsonl'
                events=[{'event':'baseline','conversation_id':'worker-cid',
                         'baseline_assistant_id':'worker-id','dispatch_identity_required':True,
                         'prompt_sha256':frontier['prompt_sha256']},
                        {'event':'dw6_external_fence_committed','chat_id':'worker-cid',
                         'baseline_assistant_id':'worker-id','prompt_sha256':frontier['prompt_sha256']}]
                if request_id:
                    events.append({'event':'dispatch_identity','request_message_id':request_id})
                journal.write_text('\n'.join(map(json.dumps,events))+'\n')
                summary={'event':'summary','result':'VERIFIED','assistant_id':'assistant-1',
                         'verification':{'state':'verified','user_id':observed_user,
                                         'assistant_id':'assistant-1'}}
                with patch.object(bridge,'execute_readonly',return_value=(0,json.dumps(summary))):
                    with patch('builtins.print') as output:
                        rc=bridge.main(['watch','--registry',registry,'--project','pi','--role','worker',
                                        '--auth-file','local-auth','--supervisor-file',str(script),
                                        '--journal',str(journal)])
                self.assertEqual(json.loads(output.call_args.args[0])['outcome'],expected)
                self.assertEqual(rc,0 if expected=='WATCH_VERIFIED' else 2)

    def test_watch_rejects_wrong_predecessor_in_same_chat(self):
        with tempfile.TemporaryDirectory() as d:
            journal=Path(d)/'journal.jsonl';script=Path(d)/'chat_turn_supervisor.py'
            script.write_text('# fake')
            journal.write_text(json.dumps({'event':'baseline','conversation_id':'worker-cid',
                                           'baseline_assistant_id':'other-id'})+'\n')
            args=types.SimpleNamespace(supervisor_file=str(script), action='watch',auth_file='auth',
                 journal=str(journal),read_timeout=15,read_budget_seconds=30,status_hint=5,
                 max_seconds=300,prepare_seconds=180)
            with self.assertRaisesRegex(ValueError,'predecessor'):
                bridge.supervised_read_command(args,{'conversation_id':'worker-cid',
                                                     'bound_message_id':'worker-id'})

    def test_worker_watch_uses_latest_grant_not_bootstrap(self):
        with tempfile.TemporaryDirectory() as d:
            registry=self.setup(d)
            self.add_grant(registry,predecessor='worker-id',phase='verified',result='worker-next')
            latest=self.add_grant(registry,predecessor='worker-next',phase='send_admitted',controller='controller-next')
            self.assertEqual(latest['bound_message_id'],'worker-next')
            script=Path(d)/'chat_turn_supervisor.py';script.write_text('# fake')
            journal=Path(d)/'journal.jsonl'
            args=types.SimpleNamespace(supervisor_file=str(script),action='watch',auth_file='auth',
                 journal=str(journal),read_timeout=15,read_budget_seconds=30,status_hint=5,max_seconds=30,prepare_seconds=1)
            for pred, ok in [('worker-id',False),('worker-next',True)]:
                journal.write_text('\n'.join(map(json.dumps,[{'event':'baseline','conversation_id':'worker-cid',
                    'baseline_assistant_id':pred,'prompt_sha256':latest['prompt_sha256'],'dispatch_identity_required':True},
                    {'event':'dw6_external_fence_committed','chat_id':'worker-cid',
                     'baseline_assistant_id':pred,'prompt_sha256':latest['prompt_sha256']}]))+'\n')
                if ok: self.assertEqual(bridge.supervised_read_command(args,latest)[3],'watch')
                else:
                    with self.assertRaisesRegex(ValueError,'predecessor'): bridge.supervised_read_command(args,latest)

    def test_non_dispatched_grants_and_missing_grant_rejected(self):
        for phase in ('armed','cancelled'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as d:
                registry=self.setup(d)
                self.add_grant(registry,phase=phase)
                with self.assertRaisesRegex(ValueError,'no valid dispatched'): bridge.worker_watch_frontier(registry=registry,project='pi')
        with tempfile.TemporaryDirectory() as d:
            registry=self.setup(d)
            with self.assertRaises(ValueError): bridge.worker_watch_frontier(registry=registry,project='pi')

    def test_known_result_must_match_watched_answer(self):
        with tempfile.TemporaryDirectory() as d:
            registry=self.setup(d);frontier=self.add_grant(registry,phase='verified',result='right-answer')
            script=Path(d)/'chat_turn_supervisor.py';script.write_text('# fake')
            journal=Path(d)/'journal.jsonl';events=[
                {'event':'baseline','conversation_id':'worker-cid','baseline_assistant_id':'worker-id',
                 'dispatch_identity_required':True,'prompt_sha256':frontier['prompt_sha256']},
                {'event':'dw6_external_fence_committed','chat_id':'worker-cid',
                 'baseline_assistant_id':'worker-id','prompt_sha256':frontier['prompt_sha256']},
                {'event':'dispatch_identity','request_message_id':'request-id'}]
            journal.write_text('\n'.join(map(json.dumps,events))+'\n')
            summary={'event':'summary','result':'VERIFIED','assistant_id':'wrong-answer',
                     'verification':{'state':'verified','user_id':'request-id','assistant_id':'wrong-answer'}}
            with patch.object(bridge,'execute_readonly',return_value=(0,json.dumps(summary))), patch('builtins.print') as output:
                rc=bridge.main(['watch','--registry',registry,'--project','pi','--role','worker',
                     '--auth-file','auth','--supervisor-file',str(script),'--journal',str(journal)])
            self.assertEqual(rc,2)
            self.assertEqual(json.loads(output.call_args.args[0])['outcome'],'WATCH_UNRESOLVED')

    def test_duplicate_request_identity_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            journal=Path(d)/'j.jsonl'
            journal.write_text('\n'.join(map(json.dumps,[{'event':'baseline'},
                {'event':'dispatch_identity','request_message_id':'same'},
                {'event':'dispatch_identity','request_message_id':'same'}]))+'\n')
            with self.assertRaises(ValueError): bridge.journal_request_identity(str(journal))

    def test_changed_grant_during_watch_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            registry=self.setup(d);frontier=self.add_grant(registry)
            script=Path(d)/'chat_turn_supervisor.py';script.write_text('# fake')
            journal=Path(d)/'journal.jsonl';journal.write_text('\n'.join(map(json.dumps,[
                {'event':'baseline','conversation_id':'worker-cid','baseline_assistant_id':'worker-id',
                 'dispatch_identity_required':True,'prompt_sha256':frontier['prompt_sha256']},
                {'event':'dw6_external_fence_committed','chat_id':'worker-cid',
                 'baseline_assistant_id':'worker-id','prompt_sha256':frontier['prompt_sha256']},
                {'event':'dispatch_identity','request_message_id':'request-id'}]))+'\n')
            def execute(*args,**kwargs):
                with closing(sqlite3.connect(registry)) as db, db:
                    db.execute("UPDATE dw6_worker_continuation_v1 SET phase='worker_known',result_worker_message_id='answer-id'")
                return 0,json.dumps({'event':'summary','result':'VERIFIED','assistant_id':'answer-id',
                    'verification':{'state':'verified','user_id':'request-id','assistant_id':'answer-id'}})
            with patch.object(bridge,'execute_readonly',side_effect=execute), patch('builtins.print') as output:
                rc=bridge.main(['watch','--registry',registry,'--project','pi','--role','worker',
                    '--auth-file','auth','--supervisor-file',str(script),'--journal',str(journal)])
            self.assertEqual(rc,2)
            self.assertEqual(json.loads(output.call_args.args[0])['outcome'],'READ_ONLY_STOP')

    def test_worker_watch_rejects_missing_or_mismatched_fence_before_read(self):
        for fault in ('missing_fence','wrong_prompt','wrong_chat','wrong_predecessor'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as d:
                registry=self.setup(d);frontier=self.add_grant(registry)
                script=Path(d)/'chat_turn_supervisor.py';script.write_text('# fake')
                base={'event':'baseline','conversation_id':'worker-cid','baseline_assistant_id':'worker-id',
                      'dispatch_identity_required':True,'prompt_sha256':frontier['prompt_sha256']}
                fence={'event':'dw6_external_fence_committed','chat_id':'worker-cid',
                       'baseline_assistant_id':'worker-id','prompt_sha256':frontier['prompt_sha256']}
                if fault=='wrong_prompt': fence['prompt_sha256']='different'
                if fault=='wrong_chat': fence['chat_id']='different'
                if fault=='wrong_predecessor': fence['baseline_assistant_id']='different'
                events=[base] + ([] if fault=='missing_fence' else [fence])
                journal=Path(d)/'journal.jsonl';journal.write_text('\n'.join(map(json.dumps,events))+'\n')
                with patch.object(bridge,'execute_readonly') as execute, patch('builtins.print') as output:
                    rc=bridge.main(['watch','--registry',registry,'--project','pi','--role','worker',
                         '--auth-file','auth','--supervisor-file',str(script),'--journal',str(journal)])
                self.assertEqual(rc,2)
                execute.assert_not_called()
                self.assertEqual(json.loads(output.call_args.args[0])['outcome'],'READ_ONLY_STOP')

if __name__=='__main__':unittest.main()

"""Offline negative/positive tests of the exact PR64 reconciliation gate."""
import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import dw6_goal_continuity_repair_reconcile_v1 as t


class ExactRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.isolated = self.directory / 'goal_continuity' / 'effects'
        self.s = {
            'state_sha256': t.STATE, 'grant_sha256': t.GRANT,
            'phase': 'repair_publish_admitted', 'reason': None, 'mode': 'repair',
            'active_pr_number': t.PR, 'active_head_sha': t.OLD_HEAD,
            'active_branch': t.BRANCH, 'base_branch': t.BASE_BRANCH,
            'pending_plan_sha256': t.PLAN, 'worker_turns': 3,
            'drafts_created': 1, 'repairs_on_pr': 0,
            'last_worker_id': t.WORKER, 'expected_controller_id': t.CONTROLLER,
            'history': [
                {'kind': 'stage_declared_complete'},
                {'kind': 'new_draft', 'pr_number': t.PR, 'head_sha': t.OLD_HEAD},
            ],
            'ci_evidence': {'status': 'CI_FAILED', 'head_sha': t.OLD_HEAD},
            'active_plan_sha256': 'f'*64,
            'grant': {'repo': t.REPO, 'project': t.PROJECT,
                      'allowed_prefixes': ['src/adaptive_reservoir/benchmarks/',
                                           'tests/benchmarks/'],
                      'max_drafts': 3, 'max_repairs_per_pr': 2,
                      'expires_unix': 1},
        }
        self.content = 'bounded repair\n'
        self.after_sha = t.u.a._sha(self.content)
        self.after_blob = t.repair._sha_blob(self.content.encode('utf-8'))
        self.plan = {'plan_sha256':t.PLAN, 'grant_sha256':t.GRANT,
                     'repo':t.REPO, 'pr_number':t.PR,
                     'branch':t.BRANCH, 'base_branch':t.BASE_BRANCH,
                     'head_sha':t.OLD_HEAD, 'worker_message_id':t.WORKER,
                     'controller_message_id':t.CONTROLLER,
                     'files':[{'path':t.FILE, 'before_blob_sha':t.BEFORE_BLOB,
                               'after_sha256':self.after_sha,
                               'after_content':self.content}]}
        self.ci={'status':'CI_PASSED','head_sha':t.NEW_HEAD,
                 'pr_number':t.PR,'workflow_runs':[
                     {'id':t.CI_RUN,'status':'completed','conclusion':'success'}]}
        self.commit={'parents':[{'sha':t.OLD_HEAD}],
                     'files':[{'filename':t.FILE,'sha':self.after_blob,
                               'status':'modified'}]}
        class Api:
            def __init__(self, test): self.test=test; self.methods=[]
            def call(self, method, endpoint, *args, **kwargs):
                self.methods.append(method)
                if method != 'GET': raise AssertionError('mutation is forbidden')
                if endpoint.endswith('/commits/'+t.NEW_HEAD): return self.test.commit
                raise AssertionError(f'unexpected endpoint {endpoint}')
        self.api=Api(self)
        receipt={'phase':'blocked_ambiguous','plan_sha256':t.PLAN,
                 'writes':[{'path':t.FILE,'blob':self.after_blob,
                            'commit':t.NEW_HEAD}]}
        lock={'phase':'admitted','plan_sha256':t.PLAN}
        directory=self.isolated/'ci_repair'/'receipts'
        directory.mkdir(parents=True)
        self.receipt_path=directory/(t.PLAN+'.json')
        self.lock_path=directory/(t.PLAN+'.lock')
        self.receipt_path.write_text(json.dumps(receipt),'utf-8')
        self.lock_path.write_text(json.dumps(lock),'utf-8')
        patches = [
            patch.object(t.u,'_read',return_value=self.s),
            patch.object(t.u,'_source_plan',return_value={'files':[
                {'path':t.FILE},{'path':'src/adaptive_reservoir/benchmarks/tdnr_experiment.py'}]}),
            patch.object(t.repair,'_read_plan',return_value=self.plan),
            patch.object(t.repair,'_pr',return_value={}),
            patch.object(t.repair,'_verify_exact_pr_file_set',return_value=None),
            patch.object(t.repair,'_get_file',side_effect=lambda *a:(self.content,self.after_blob)),
            patch.object(t.u.gate,'check',side_effect=lambda **kw:self.ci),
            patch.object(t.u.a,'_lock',side_effect=lambda p:contextlib.nullcontext()),
            patch.object(t.u,'_set'),
            patch.object(t,'AFTER_SHA256',self.after_sha),
            patch.object(t,'AFTER_BLOB',self.after_blob),
        ]
        for p in patches:
            p.start();self.addCleanup(p.stop)

    def _proof(self): return t._proof(directory=self.directory,api=self.api)

    def test_exact_preflight_and_no_mutation(self):
        result=t.inspect(directory=self.directory,api=self.api)
        self.assertEqual(result['status'],'EXACT_PR64_REPAIR_RECONCILABLE_NO_SEND')
        self.assertTrue(result['grant_expired'])  # historical reconcile is allowed
        self.assertEqual(result['github_writes'],0)
        self.assertEqual(set(self.api.methods),{'GET'})
        t.u._set.assert_not_called()

    def test_declined_preserves_state(self):
        with self.assertRaisesRegex(t.u.UnifiedStop,'DECLINED'):
            t.recover(directory=self.directory,api=self.api,
                      confirm=lambda prompt:'no')
        t.u._set.assert_not_called()

    def test_recover_once_transitions_to_ci(self):
        result=t.recover(directory=self.directory,api=self.api,
                         confirm=lambda prompt:'RECONCILE '+prompt.split()[2][:12])
        self.assertEqual(result['next_phase'],'check_ci')
        self.assertEqual(result['github_writes'],0)
        t.u._set.assert_called_once()
        args,kw=t.u._set.call_args
        self.assertEqual(args[2],'check_ci')
        self.assertEqual(kw['active_head_sha'],t.NEW_HEAD)
        self.assertEqual(kw['repairs_on_pr'],1)
        self.assertEqual(kw['expected_worker_id'],t.WORKER)
        self.assertIsNone(kw['ci_evidence'])
        self.assertIsNone(kw['pending_plan_sha256'])
        self.assertTrue(kw['history'][-1]['remote_commit_previously_completed'])
        self.assertEqual(set(self.api.methods),{'GET'})

    def test_wrong_phase_fails_closed(self):
        self.s['phase']='check_ci'
        with self.assertRaisesRegex(t.u.UnifiedStop,'EXACT_ADMITTED'):
            self._proof()

    def test_wrong_state_digest_fails(self):
        self.s['state_sha256']='0'*64
        with self.assertRaises(t.u.UnifiedStop): self._proof()

    def test_missing_receipt_fails(self):
        self.receipt_path.unlink()
        with self.assertRaisesRegex(t.u.UnifiedStop,'RECEIPT_OR_LOCK_MISSING'):self._proof()

    def test_missing_lock_fails(self):
        self.lock_path.unlink()
        with self.assertRaisesRegex(t.u.UnifiedStop,'RECEIPT_OR_LOCK_MISSING'):self._proof()

    def test_partial_receipt_fails(self):
        r=json.loads(self.receipt_path.read_text('utf-8'))
        r['writes']=[]
        self.receipt_path.write_text(json.dumps(r),'utf-8')
        with self.assertRaisesRegex(t.u.UnifiedStop,'RECEIPT_CONTENT_CHANGED'):self._proof()

    def test_receipt_wrong_blob_fails(self):
        r=json.loads(self.receipt_path.read_text('utf-8'))
        r['writes'][0]['blob']='0'*40
        self.receipt_path.write_text(json.dumps(r),'utf-8')
        with self.assertRaisesRegex(t.u.UnifiedStop,'RECEIPT_CONTENT_CHANGED'):self._proof()

    def test_changed_plan_after_content_fails(self):
        self.plan['files'][0]['after_content']='modified'
        with self.assertRaisesRegex(t.u.UnifiedStop,'REPAIR_EXPECTED_BYTES_CHANGED'):self._proof()

    def test_changed_remote_bytes_fails(self):
        with patch.object(t.repair,'_get_file',return_value=('different',self.after_blob)):
            with self.assertRaisesRegex(t.u.UnifiedStop,'REMOTE_FILE_DOES_NOT_EQUAL'):self._proof()

    def test_unexpected_commit_parent_fails(self):
        self.commit['parents'][0]['sha']='0'*40
        with self.assertRaisesRegex(t.u.UnifiedStop,'COMMIT_NOT_EXACT'):self._proof()

    def test_unexpected_commit_extra_file_fails(self):
        self.commit['files'].append({'filename':'some-other.py','sha':'1'*40})
        with self.assertRaisesRegex(t.u.UnifiedStop,'COMMIT_NOT_EXACT'):self._proof()

    def test_ci_failed_fails(self):
        self.ci['status']='CI_FAILED'
        with self.assertRaisesRegex(t.u.UnifiedStop,'CI_NOT_PASSED'):self._proof()

    def test_ci_wrong_sha_fails(self):
        self.ci['head_sha']=t.OLD_HEAD
        with self.assertRaisesRegex(t.u.UnifiedStop,'CI_NOT_PASSED'):self._proof()

    def test_ci_wrong_run_fails(self):
        self.ci['workflow_runs'][0]['id']=777
        with self.assertRaisesRegex(t.u.UnifiedStop,'CI_NOT_PASSED'):self._proof()

    def test_remote_pr_verification_exception_fails(self):
        with patch.object(t.repair,'_pr',side_effect=t.repair.RepairStop('PR_MOVED')):
            with self.assertRaisesRegex(t.repair.RepairStop,'PR_MOVED'):self._proof()

    def test_proof_changed_after_confirmation_fails(self):
        calls=[self.ci,dict(self.ci,head_sha=t.OLD_HEAD)]
        with patch.object(t.u.gate,'check',side_effect=lambda **kw:calls.pop(0)):
            with self.assertRaisesRegex(t.u.UnifiedStop,'CI_NOT_PASSED'):
                t.recover(directory=self.directory,api=self.api,
                          confirm=lambda prompt:'RECONCILE '+prompt.split()[2][:12])
        t.u._set.assert_not_called()


if __name__=='__main__':unittest.main()

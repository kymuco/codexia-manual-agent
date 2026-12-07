from __future__ import annotations

import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import dw_pi_product_pilot_v0 as pilot


def shell(args, cwd):
    p = subprocess.run(args, cwd=str(cwd), check=False, capture_output=True, text=True)
    if p.returncode:
        raise AssertionError((args, p.stdout, p.stderr))


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "pi"
        self.repo.mkdir()
        shell(["git", "init", "-q"], self.repo)
        shell(["git", "config", "user.email", "unit@test.invalid"], self.repo)
        shell(["git", "config", "user.name", "Unit Test"], self.repo)
        shell(["git", "checkout", "-q", "-b", pilot.BASE_BRANCH], self.repo)
        for path in pilot.ALLOWED:
            p = self.repo / path
            p.parent.mkdir(parents=True, exist_ok=True)
            if path.endswith(".py") and path.startswith("tests/"):
                p.write_text("def test_works():\n    assert True\n", encoding="utf-8")
            else:
                p.write_text("// existing code\n" if path.endswith(".tsx") or path.endswith(".ts") else "# existing code\n", encoding="utf-8")
        shell(["git", "add", "."], self.repo)
        shell(["git", "commit", "-qm", "baseline"], self.repo)
        self.worktree = self.root / "pilot-worktree"
        self.run_dir = self.root / "pilot-run"
        self.args = SimpleNamespace(repo=str(self.repo), worktree=str(self.worktree),
            run_dir=str(self.run_dir), branch="feat/codexia-pilot-unknown-zero",
            python=None, agent_timeout=60, test_timeout=60)
        self.output = contextlib.redirect_stdout(io.StringIO())
        self.output.__enter__()
        self.addCleanup(lambda: self.output.__exit__(None, None, None))
        self.which = patch.object(pilot.shutil, "which", side_effect=lambda n: "/fake/codex" if n == "codex" else "/usr/bin/git")
        self.which.start()
        self.addCleanup(self.which.stop)

    def fake_worker(self, *, changed="allowed", rc=0):
        def fn(argv, *, cwd, stdout, stderr, input, text, encoding, timeout, check):
            self.assertEqual(argv[-1], "-", "Codex must read the task from stdin")
            self.assertTrue(text)
            self.assertEqual(encoding, "utf-8")
            self.assertNotIn(pilot.GOAL, argv, "multiline prompt must not be in argv")
            self.assertIn("GOAL: " + pilot.GOAL, input)
            self.assertIn("PINNED BASE COMMIT: " + pilot.git(self.repo, "rev-parse", "HEAD"), input)
            for allowed_file in pilot.ALLOWED:
                self.assertIn("- " + allowed_file, input)
            self.assertIn("Do not create new files", input)
            self.assertIn("NOT continuing any prior ChatGPT/CWA send", input)
            self.assertIn("--sandbox", argv)
            self.assertIn("workspace-write", argv)
            self.assertNotIn("--ask-for-approval", argv)
            self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", argv)
            self.assertIn("approval_policy=never", argv)
            self.assertIn("--json", argv)
            self.assertIn("--ephemeral", argv)
            self.assertIn("--ignore-user-config", argv)
            self.assertEqual(argv[argv.index("--model") + 1], "gpt-6.1-terra")
            config_values = [argv[i + 1] for i, item in enumerate(argv[:-1]) if item == "-c"]
            self.assertEqual(config_values, ["approval_policy=never", "model_reasoning_effort=low"])
            if changed == "allowed":
                file = Path(cwd) / "apps/web/components/workspace-editor.tsx"
                file.write_text("// fixed unknown versus zero\n", encoding="utf-8")
            elif changed == "outside":
                (Path(cwd) / "README.md").write_text("danger\n", encoding="utf-8")
            elif changed == "staged":
                file = Path(cwd) / "apps/web/components/workspace-editor.tsx"
                file.write_text("// changed\n", encoding="utf-8")
                shell(["git", "add", "apps/web/components/workspace-editor.tsx"], cwd)
            elif changed == "commit":
                file = Path(cwd) / "apps/web/components/workspace-editor.tsx"
                file.write_text("// changed\n", encoding="utf-8")
                shell(["git", "add", "apps/web/components/workspace-editor.tsx"], cwd)
                shell(["git", "commit", "-qm", "unauthorized"], cwd)
            elif changed == "none":
                pass
            stdout.write('{"type":"turn.completed"}\n')
            return SimpleNamespace(returncode=rc)
        return fn

    def test_stdin_transport_is_real_subprocess_text(self):
        # No model/network: run Python as an external process and prove that
        # the multiline payload gets to stdin with its exact UTF-8 bytes.
        import sys
        prompt = pilot.make_prompt("9" * 40) + "\nПроверка stdin UTF-8\n"
        code = "import sys; data=sys.stdin.buffer.read(); sys.stdout.buffer.write(data)"
        p = subprocess.run([sys.executable, "-c", code], input=prompt,
                           text=True, encoding="utf-8", capture_output=True, check=True)
        self.assertEqual(p.stdout, prompt)

    def test_cancel_is_no_effect(self):
        result = pilot.do_run(self.args, confirm=lambda _: "NO", worker=self.fake_worker())
        self.assertEqual(result["status"], "CANCELLED_NO_EFFECT")
        self.assertFalse(self.run_dir.exists())
        self.assertFalse(self.worktree.exists())

    def approved(self, prompt):
        return prompt.removeprefix("Type ").removesuffix(": ")

    def test_candidate_ready_has_diff_tests_no_commit(self):
        before = pilot.git(self.repo, "rev-parse", "HEAD")
        res = pilot.do_run(self.args, confirm=self.approved, worker=self.fake_worker())
        self.assertEqual(res["phase"], "candidate_ready", res)
        self.assertEqual(res["test_exit_code"], 0)
        self.assertEqual(res["model"], "gpt-6.1-terra")
        self.assertEqual(res["reasoning_effort"], "low")
        self.assertEqual(res["human_authorizations"], 1)
        self.assertEqual(pilot.git(self.repo, "rev-parse", "HEAD"), before)
        self.assertFalse(pilot.git(self.repo, "status", "--porcelain"))
        self.assertEqual(pilot.git(self.worktree, "rev-parse", "HEAD"), before)
        self.assertIn("fixed unknown", (self.run_dir / "review.diff").read_text())
        self.assertTrue((self.run_dir / "worker.jsonl").is_file())
        with self.assertRaisesRegex(ValueError, "already exists"):
            pilot.do_run(self.args, confirm=self.approved, worker=self.fake_worker())

    def test_outside_scope_blocks_candidate(self):
        result = pilot.do_run(self.args, confirm=self.approved, worker=self.fake_worker(changed="outside"))
        self.assertEqual(result["phase"], "scope_violation")
        self.assertEqual(result["scope_violations"], ["?? README.md"])
        self.assertFalse((self.run_dir / "review.diff").exists())

    def test_git_stage_blocks_candidate(self):
        result = pilot.do_run(self.args, confirm=self.approved, worker=self.fake_worker(changed="staged"))
        self.assertEqual(result["phase"], "scope_violation")

    def test_nonzero_worker_blocks_candidate_and_resend(self):
        result = pilot.do_run(self.args, confirm=self.approved, worker=self.fake_worker(rc=2))
        self.assertEqual(result["phase"], "worker_failed_no_retry")
        self.assertTrue(self.worktree.exists())
        self.assertRaises(ValueError, pilot.do_run, self.args, confirm=self.approved, worker=self.fake_worker())

    def test_worker_commit_detected(self):
        result = pilot.do_run(self.args, confirm=self.approved, worker=self.fake_worker(changed="commit"))
        self.assertEqual(result["phase"], "git_lineage_violation")
        self.assertFalse((self.run_dir / "review.diff").exists())

    def test_no_change_is_not_success(self):
        result = pilot.do_run(self.args, confirm=self.approved, worker=self.fake_worker(changed="none"))
        self.assertEqual(result["phase"], "no_changes")

    def test_wrong_base_branch_fail_closed(self):
        shell(["git", "checkout", "-b", "other"], self.repo)
        with self.assertRaisesRegex(ValueError, "wrong base branch"):
            pilot.do_run(self.args, confirm=self.approved, worker=self.fake_worker())
        self.assertFalse(self.run_dir.exists())

    def test_dirty_base_repo_fail_closed(self):
        (self.repo / "apps/web/components/workspace-editor.tsx").write_text("// dirty\n")
        with self.assertRaisesRegex(ValueError, "dirty"):
            pilot.do_run(self.args, confirm=self.approved, worker=self.fake_worker())

    def test_wrong_scope_detected(self):
        self.assertEqual(pilot.scope_violations([
            {"status": " M", "path": "apps/web/components/workspace-editor.tsx"},
            {"status": " M", "path": "src/random.py"},
        ]), [" M src/random.py"])
        self.assertIn("not create new files", pilot.make_prompt("a" * 40))


if __name__ == "__main__":
    unittest.main()

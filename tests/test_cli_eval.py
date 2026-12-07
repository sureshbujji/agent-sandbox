import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agent_sandbox.eval import run_eval

PROJECT_DIR = Path(__file__).resolve().parent.parent


def run_cli(data_dir, *args):
    env = {"PYTHONPATH": str(PROJECT_DIR / "src"), "PATH": "/usr/bin:/bin"}
    cmd = [sys.executable, "-m", "agent_sandbox", "--data-dir", str(data_dir), *args]
    return subprocess.run(cmd, capture_output=True, text=True, cwd=PROJECT_DIR, env=env)


class TestCliEval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"

    def tearDown(self):
        self.tmp.cleanup()

    def test_demo_exit_code_and_summary(self):
        proc = run_cli(self.data, "demo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Session created:", proc.stdout)
        self.assertIn("run_python: completed", proc.stdout)
        self.assertIn("run_shell: blocked", proc.stdout)
        self.assertIn("Approval decision: approved", proc.stdout)
        self.assertIn("Final status: completed", proc.stdout)
        self.assertIn("Blocked dangerous commands: 1", proc.stdout)
        self.assertIn("Audit events:", proc.stdout)

    def test_eval_command_passes(self):
        proc = run_cli(self.data, "eval")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Eval: 4/4 passed", proc.stdout)

    def test_eval_harness_direct(self):
        results = run_eval(Path(self.tmp.name) / "eval-data")
        self.assertEqual(len(results), 4)
        for name, ok, detail in results:
            self.assertTrue(ok, f"{name} failed: {detail}")

    def test_create_show_audit_commands(self):
        proc = run_cli(self.data, "create", "--task", "demo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        session_id = proc.stdout.strip().split(": ")[1]
        proc = run_cli(self.data, "show", "--session-id", session_id)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(session_id, proc.stdout)
        proc = run_cli(self.data, "audit", "--session-id", session_id)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("session_created", proc.stdout)

    def test_run_python_command(self):
        proc = run_cli(self.data, "run-python", "--code", "print(2 + 3)")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["stdout"].strip(), "5")

    def test_run_shell_blocked_command(self):
        proc = run_cli(self.data, "run-shell", "--command", "rm -rf /")
        self.assertEqual(proc.returncode, 1)
        result = json.loads(proc.stdout)
        self.assertEqual(result["status"], "blocked")

    def test_run_shell_safe_command(self):
        proc = run_cli(self.data, "run-shell", "--command", "echo hi")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["stdout"].strip(), "hi")

    def test_approve_without_pending_fails(self):
        proc = run_cli(self.data, "create", "--task", "demo")
        session_id = proc.stdout.strip().split(": ")[1]
        proc = run_cli(self.data, "approve", "--session-id", session_id)
        self.assertEqual(proc.returncode, 1)

    def test_demo_writes_nothing_into_project_dir(self):
        before = {str(p) for p in PROJECT_DIR.rglob("*") if p.is_file()}
        proc = run_cli(self.data, "demo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        after = {str(p) for p in PROJECT_DIR.rglob("*") if p.is_file()}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()

import os
import tempfile
import unittest
from pathlib import Path

from agent_sandbox import sandbox
from agent_sandbox.config import Config


def make_config(**kwargs):
    defaults = dict(max_cpu_seconds=10, max_memory_mb=512,
                    max_wall_seconds=10, max_output_bytes=65536)
    defaults.update(kwargs)
    return Config(**defaults)


class TestSandbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tmp.name) / "ws"
        self.workspace.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_python_hello(self):
        result = sandbox.run_python("print('hello')", self.workspace, make_config())
        self.assertEqual(result.stdout.strip(), "hello")
        self.assertEqual(result.exit_code, 0)
        self.assertFalse(result.timed_out)
        self.assertFalse(result.killed_by_limit)

    def test_python_exit_code_and_stderr(self):
        result = sandbox.run_python(
            "import sys; print('oops', file=sys.stderr); sys.exit(3)",
            self.workspace, make_config())
        self.assertEqual(result.exit_code, 3)
        self.assertIn("oops", result.stderr)

    def test_shell_echo_and_cwd(self):
        result = sandbox.run_shell("pwd", self.workspace, make_config())
        self.assertEqual(result.stdout.strip(), str(self.workspace))

    def test_wall_timeout_kills_process(self):
        result = sandbox.run_python(
            "import time; time.sleep(30)", self.workspace,
            make_config(max_wall_seconds=1))
        self.assertTrue(result.timed_out)
        self.assertIsNotNone(result.exit_code)

    def test_cpu_limit_kills_busy_loop(self):
        result = sandbox.run_python(
            "while True: pass", self.workspace,
            make_config(max_cpu_seconds=1, max_wall_seconds=15))
        self.assertTrue(result.killed_by_limit)
        self.assertFalse(result.timed_out)

    def test_output_truncation(self):
        result = sandbox.run_python(
            "print('x' * 10000)", self.workspace,
            make_config(max_output_bytes=100))
        self.assertTrue(result.truncated)
        self.assertLess(len(result.stdout), 500)
        self.assertIn("truncated", result.stdout)

    def test_output_not_truncated_when_small(self):
        result = sandbox.run_python(
            "print('tiny')", self.workspace, make_config(max_output_bytes=100))
        self.assertFalse(result.truncated)
        self.assertEqual(result.stdout.strip(), "tiny")

    def test_env_is_scrubbed(self):
        os.environ["AGENT_SANDBOX_TEST_SECRET"] = "should-not-leak"
        try:
            result = sandbox.run_python(
                "import os; print(os.environ.get('AGENT_SANDBOX_TEST_SECRET'))",
                self.workspace, make_config())
            self.assertEqual(result.stdout.strip(), "None")
        finally:
            del os.environ["AGENT_SANDBOX_TEST_SECRET"]

    def test_home_points_at_workspace(self):
        result = sandbox.run_python(
            "import os; print(os.environ.get('HOME'))",
            self.workspace, make_config())
        self.assertEqual(result.stdout.strip(), str(self.workspace))

    def test_python_writes_stay_in_workspace(self):
        result = sandbox.run_python(
            "open('made.txt', 'w').write('hi')", self.workspace, make_config())
        self.assertEqual(result.exit_code, 0)
        self.assertTrue((self.workspace / "made.txt").exists())

    def test_shell_failure_exit_code(self):
        result = sandbox.run_shell("exit 7", self.workspace, make_config())
        self.assertEqual(result.exit_code, 7)


if __name__ == "__main__":
    unittest.main()

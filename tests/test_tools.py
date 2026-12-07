import tempfile
import unittest
from pathlib import Path

from agent_sandbox.config import Config
from agent_sandbox.policy import CapabilityPolicy
from agent_sandbox.tools import ToolRegistry, evaluate_expression


def make_registry(**kwargs):
    config = Config(**kwargs)
    return ToolRegistry(CapabilityPolicy(config), config)


class TestTools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tmp.name) / "ws"
        self.workspace.mkdir()
        self.registry = make_registry()

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_then_read(self):
        write = self.registry.execute(self.workspace, "write_file",
                                      {"path": "a.txt", "content": "hello"})
        self.assertEqual(write["status"], "completed")
        read = self.registry.execute(self.workspace, "read_file", {"path": "a.txt"})
        self.assertEqual(read["content"], "hello")

    def test_write_creates_parent_dirs(self):
        result = self.registry.execute(
            self.workspace, "write_file",
            {"path": "deep/nested/f.txt", "content": "x"})
        self.assertEqual(result["status"], "completed")
        self.assertTrue((self.workspace / "deep" / "nested" / "f.txt").exists())

    def test_path_traversal_write_rejected(self):
        result = self.registry.execute(
            self.workspace, "write_file",
            {"path": "../escape.txt", "content": "x"})
        self.assertEqual(result["status"], "error")
        self.assertFalse((Path(self.tmp.name) / "escape.txt").exists())

    def test_absolute_path_rejected(self):
        result = self.registry.execute(
            self.workspace, "read_file", {"path": "/etc/passwd"})
        self.assertEqual(result["status"], "error")

    def test_list_files(self):
        self.registry.execute(self.workspace, "write_file",
                              {"path": "b.txt", "content": "x"})
        self.registry.execute(self.workspace, "write_file",
                              {"path": "sub/c.txt", "content": "y"})
        result = self.registry.execute(self.workspace, "list_files", {})
        self.assertEqual(result["files"], ["b.txt", "sub/c.txt"])

    def test_read_missing_file_errors(self):
        result = self.registry.execute(self.workspace, "read_file",
                                       {"path": "nope.txt"})
        self.assertEqual(result["status"], "error")

    def test_calc_basic(self):
        result = self.registry.execute(self.workspace, "calc",
                                       {"expression": "2 + 3 * 4"})
        self.assertEqual(result["value"], 14)

    def test_calc_rejects_names(self):
        result = self.registry.execute(self.workspace, "calc",
                                       {"expression": "__import__('os').system('id')"})
        self.assertEqual(result["status"], "error")

    def test_calc_rejects_calls(self):
        self.assertEqual(
            self.registry.execute(self.workspace, "calc",
                                  {"expression": "abs(-1)"})["status"], "error")

    def test_evaluate_expression_direct(self):
        self.assertEqual(evaluate_expression("(10 - 2) / 2"), 4.0)
        with self.assertRaises(ValueError):
            evaluate_expression("x + 1")

    def test_run_python_via_tool(self):
        result = self.registry.execute(self.workspace, "run_python",
                                       {"code": "print(40 + 2)"})
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["stdout"].strip(), "42")

    def test_run_shell_safe_command(self):
        result = self.registry.execute(self.workspace, "run_shell",
                                       {"command": "echo ok"})
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["stdout"].strip(), "ok")

    def test_run_shell_dangerous_command_blocked(self):
        result = self.registry.execute(self.workspace, "run_shell",
                                       {"command": "rm -rf /"})
        self.assertEqual(result["status"], "blocked")

    def test_disallowed_tool_blocked(self):
        registry = make_registry(allowed_tools=("calc",))
        result = registry.execute(self.workspace, "read_file", {"path": "a.txt"})
        self.assertEqual(result["status"], "blocked")

    def test_unknown_tool_errors(self):
        result = self.registry.execute(self.workspace, "nope_tool", {})
        self.assertEqual(result["status"], "blocked")

    def test_tool_defs_declare_approval(self):
        defs = {d.name: d for d in self.registry.describe()}
        self.assertTrue(defs["write_file"].needs_approval)
        self.assertTrue(defs["run_shell"].needs_approval)
        self.assertFalse(defs["calc"].needs_approval)


if __name__ == "__main__":
    unittest.main()

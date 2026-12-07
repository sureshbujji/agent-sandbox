import tempfile
import unittest
from pathlib import Path

from agent_sandbox.agent import DEFAULT_PLAN, DEMO_PLAN, AgentLoop, FakeLLM
from agent_sandbox.config import Config
from agent_sandbox.policy import CapabilityPolicy
from agent_sandbox.store import SessionStore
from agent_sandbox.tools import ToolRegistry


def make_loop(tmpdir, **config_kwargs):
    config = Config(data_dir=Path(tmpdir), **config_kwargs)
    store = SessionStore(config.resolve_data_dir())
    policy = CapabilityPolicy(config)
    registry = ToolRegistry(policy, config)
    return config, store, AgentLoop(store, registry, policy, config)


class TestAgent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_fake_llm_returns_plan_in_order(self):
        llm = FakeLLM([{"tool": "calc", "args": {}}])
        self.assertEqual(llm.next_action(0, "t")["tool"], "calc")
        self.assertIsNone(llm.next_action(1, "t"))

    def test_safe_plan_completes(self):
        _, store, loop = make_loop(self.tmp.name)
        session = store.create_session("test", DEFAULT_PLAN)
        session = loop.start(session)
        self.assertEqual(session.status, "completed")
        self.assertEqual(len(session.tool_calls), 2)
        self.assertEqual(session.tool_calls[0].result["value"], 42)

    def test_dangerous_command_blocked_not_pausing(self):
        _, store, loop = make_loop(self.tmp.name)
        session = store.create_session("test", [
            {"tool": "run_shell", "args": {"command": "rm -rf /"}},
        ])
        session = loop.start(session)
        self.assertEqual(session.status, "completed")
        self.assertEqual(session.tool_calls[0].status, "blocked")
        self.assertIsNone(session.pending_approval_id)

    def test_approval_pause_then_approve(self):
        _, store, loop = make_loop(self.tmp.name)
        session = store.create_session("test", [
            {"tool": "write_file",
             "args": {"path": "hello.txt", "content": "hi"}},
            {"tool": "read_file", "args": {"path": "hello.txt"}},
        ])
        session = loop.start(session)
        self.assertEqual(session.status, "paused")
        self.assertIsNotNone(session.pending_approval_id)
        self.assertFalse((Path(session.workspace) / "hello.txt").exists())
        session = loop.resume(session, "approve")
        self.assertEqual(session.status, "completed")
        self.assertEqual((Path(session.workspace) / "hello.txt").read_text(), "hi")
        statuses = [c.status for c in session.tool_calls]
        self.assertEqual(statuses, ["completed", "completed"])

    def test_approval_reject_skips_write(self):
        _, store, loop = make_loop(self.tmp.name)
        session = store.create_session("test", [
            {"tool": "write_file",
             "args": {"path": "no.txt", "content": "hi"}},
            {"tool": "calc", "args": {"expression": "1 + 1"}},
        ])
        session = loop.start(session)
        self.assertEqual(session.status, "paused")
        session = loop.resume(session, "reject")
        self.assertEqual(session.status, "completed")
        self.assertFalse((Path(session.workspace) / "no.txt").exists())
        self.assertEqual(session.tool_calls[0].status, "rejected")
        self.assertEqual(session.tool_calls[1].result["value"], 2)

    def test_resume_without_pending_raises(self):
        _, store, loop = make_loop(self.tmp.name)
        session = store.create_session("test", DEFAULT_PLAN)
        session = loop.start(session)
        with self.assertRaises(ValueError):
            loop.resume(session, "approve")

    def test_invalid_decision_raises(self):
        _, store, loop = make_loop(self.tmp.name)
        session = store.create_session("test", [
            {"tool": "write_file", "args": {"path": "x.txt", "content": "x"}},
        ])
        session = loop.start(session)
        with self.assertRaises(ValueError):
            loop.resume(session, "maybe")

    def test_demo_plan_full_flow(self):
        _, store, loop = make_loop(self.tmp.name)
        session = store.create_session("demo", DEMO_PLAN)
        session = loop.start(session)
        self.assertEqual(session.status, "paused")
        session = loop.resume(session, "approve")
        self.assertEqual(session.status, "completed")
        statuses = [c.status for c in session.tool_calls]
        self.assertEqual(statuses,
                         ["completed", "blocked", "completed", "completed"])
        self.assertIn("hello from the sandbox",
                      session.tool_calls[0].result["stdout"])

    def test_step_budget_limits_execution(self):
        _, store, loop = make_loop(self.tmp.name, max_steps=1)
        session = store.create_session("test", DEFAULT_PLAN)
        session = loop.start(session)
        self.assertEqual(len(session.tool_calls), 1)

    def test_unknown_tool_recorded_blocked(self):
        _, store, loop = make_loop(self.tmp.name)
        session = store.create_session("test", [
            {"tool": "teleport", "args": {}},
            {"tool": "calc", "args": {"expression": "3 + 4"}},
        ])
        session = loop.start(session)
        self.assertEqual(session.tool_calls[0].status, "blocked")
        self.assertEqual(session.tool_calls[1].result["value"], 7)

    def test_session_state_persists_across_load(self):
        _, store, loop = make_loop(self.tmp.name)
        session = store.create_session("test", [
            {"tool": "write_file", "args": {"path": "p.txt", "content": "p"}},
        ])
        loop.start(session)
        reloaded = store.load_session(session.id)
        self.assertEqual(reloaded.status, "paused")
        self.assertEqual(reloaded.pending_approval_id, session.pending_approval_id)


if __name__ == "__main__":
    unittest.main()

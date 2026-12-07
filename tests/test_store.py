import tempfile
import unittest
from pathlib import Path

from agent_sandbox.store import SessionStore


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = SessionStore(Path(self.tmp.name) / "data")

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_and_load_round_trip(self):
        session = self.store.create_session("hello", [{"tool": "calc"}])
        loaded = self.store.load_session(session.id)
        self.assertEqual(loaded.task, "hello")
        self.assertEqual(loaded.plan, [{"tool": "calc"}])
        self.assertTrue(Path(loaded.workspace).is_dir())

    def test_load_unknown_session_raises(self):
        with self.assertRaises(KeyError):
            self.store.load_session("does-not-exist")

    def test_save_session_persists_status(self):
        session = self.store.create_session("t")
        session.status = "paused"
        self.store.save_session(session)
        self.assertEqual(self.store.load_session(session.id).status, "paused")

    def test_list_sessions(self):
        self.store.create_session("one")
        self.store.create_session("two")
        sessions = self.store.list_sessions()
        self.assertEqual(len(sessions), 2)
        self.assertEqual({s.task for s in sessions}, {"one", "two"})

    def test_audit_append_and_read(self):
        session = self.store.create_session("t")
        self.store.append_audit(session.id, "custom_event", {"k": "v"})
        events = self.store.read_audit(session.id)
        types = [e.event_type for e in events]
        self.assertIn("session_created", types)
        self.assertIn("custom_event", types)
        custom = [e for e in events if e.event_type == "custom_event"][0]
        self.assertEqual(custom.detail, {"k": "v"})

    def test_audit_is_scoped_per_session(self):
        first = self.store.create_session("first")
        second = self.store.create_session("second")
        self.store.append_audit(first.id, "only_first", {})
        self.assertEqual(
            [e.event_type for e in self.store.read_audit(second.id)],
            ["session_created"],
        )

    def test_audit_read_empty_without_file(self):
        store = SessionStore(Path(self.tmp.name) / "fresh")
        self.assertFalse(store.audit_path.exists())
        self.assertEqual(store.read_audit("anything"), [])

    def test_approval_round_trip(self):
        from agent_sandbox.models import ApprovalRequest, new_id
        approval = ApprovalRequest(
            id=new_id(), session_id="s1", tool_call_id="c1",
            tool="write_file", args={"path": "x.txt"})
        self.store.save_approval(approval)
        loaded = self.store.load_approval(approval.id)
        self.assertEqual(loaded.status, "pending")
        self.assertEqual(loaded.tool, "write_file")

    def test_load_unknown_approval_raises(self):
        with self.assertRaises(KeyError):
            self.store.load_approval("nope")


if __name__ == "__main__":
    unittest.main()

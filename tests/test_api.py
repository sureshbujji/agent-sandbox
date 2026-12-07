import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from agent_sandbox.agent import DEFAULT_PLAN
from agent_sandbox.api import create_server


def request(method, url, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8")
        try:
            return exc.code, json.loads(payload)
        except ValueError:
            return exc.code, {"raw": payload}


class TestApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = create_server(Path(self.tmp.name) / "data", port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"

    def test_console_html(self):
        with urllib.request.urlopen(self.url("/")) as resp:
            body = resp.read().decode("utf-8")
        self.assertIn("agent-sandbox console", body)
        self.assertIn("background:#f7f7f5", body)

    def test_create_and_get_session(self):
        status, created = request("POST", self.url("/sessions"), {"task": "demo"})
        self.assertEqual(status, 201)
        self.assertIn("id", created)
        status, fetched = request("GET", self.url(f"/sessions/{created['id']}"))
        self.assertEqual(status, 200)
        self.assertEqual(fetched["id"], created["id"])

    def test_get_unknown_session_404(self):
        status, body = request("GET", self.url("/sessions/nope"))
        self.assertEqual(status, 404)

    def test_run_safe_plan_completes(self):
        _, created = request("POST", self.url("/sessions"),
                             {"task": "calc-demo", "plan": DEFAULT_PLAN})
        status, run = request("POST", self.url(f"/sessions/{created['id']}/run"), {})
        self.assertEqual(status, 200)
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["tool_calls"][0]["result"]["value"], 42)

    def test_run_demo_pauses_then_approve_resumes(self):
        _, created = request("POST", self.url("/sessions"), {"task": "demo"})
        _, run = request("POST", self.url(f"/sessions/{created['id']}/run"), {})
        self.assertEqual(run["status"], "paused")
        self.assertIsNotNone(run["pending_approval_id"])
        status, resumed = request(
            "POST", self.url(f"/sessions/{created['id']}/approve"),
            {"decision": "approve"})
        self.assertEqual(status, 200)
        self.assertEqual(resumed["status"], "completed")
        statuses = [c["status"] for c in resumed["tool_calls"]]
        self.assertEqual(statuses, ["completed", "blocked", "completed", "completed"])

    def test_approve_reject(self):
        _, created = request("POST", self.url("/sessions"), {"task": "demo"})
        request("POST", self.url(f"/sessions/{created['id']}/run"), {})
        status, resumed = request(
            "POST", self.url(f"/sessions/{created['id']}/approve"),
            {"decision": "reject"})
        self.assertEqual(status, 200)
        statuses = [c["status"] for c in resumed["tool_calls"]]
        self.assertIn("rejected", statuses)

    def test_approve_invalid_decision_400(self):
        _, created = request("POST", self.url("/sessions"), {"task": "demo"})
        request("POST", self.url(f"/sessions/{created['id']}/run"), {})
        status, _ = request(
            "POST", self.url(f"/sessions/{created['id']}/approve"),
            {"decision": "maybe"})
        self.assertEqual(status, 400)

    def test_audit_endpoint(self):
        _, created = request("POST", self.url("/sessions"),
                             {"task": "x", "plan": DEFAULT_PLAN})
        request("POST", self.url(f"/sessions/{created['id']}/run"), {})
        status, events = request("GET", self.url(f"/sessions/{created['id']}/audit"))
        self.assertEqual(status, 200)
        types = [e["event_type"] for e in events]
        self.assertIn("session_created", types)
        self.assertIn("session_completed", types)

    def test_unknown_route_404(self):
        status, _ = request("GET", self.url("/nope"))
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()

"""Stdlib http.server REST API plus a light-theme HTML admin console.

Endpoints:
  POST /sessions                 {"task": str, "plan": [optional]} -> session
  POST /sessions/<id>/run        {"plan": [optional]} -> session
  POST /sessions/<id>/approve    {"decision": "approve"|"reject"} -> session
  GET  /sessions/<id>            -> session
  GET  /sessions/<id>/audit      -> audit events
  GET  /                        -> HTML console
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .agent import DEFAULT_PLAN, DEMO_PLAN, AgentLoop
from .config import Config
from .policy import CapabilityPolicy
from .store import SessionStore
from .tools import ToolRegistry

CONSOLE_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>agent-sandbox console</title>
<style>
body{font-family:system-ui,sans-serif;background:#f7f7f5;color:#222;max-width:760px;margin:2em auto;padding:0 1em}
h1{font-size:1.4em}input,button{font-size:1em;padding:.4em;margin:.2em 0}
pre{background:#fff;border:1px solid #ddd;padding:1em;overflow:auto;white-space:pre-wrap}
section{margin-bottom:1.5em}
</style></head><body>
<h1>agent-sandbox console</h1>
<section>
<h2>Create session</h2>
<input id="task" placeholder="task (use 'demo' for the demo plan)" size="50">
<button onclick="createSession()">Create</button>
</section>
<section>
<h2>Session</h2>
<input id="sid" placeholder="session id" size="40">
<button onclick="runSession()">Run</button>
<button onclick="approveSession('approve')">Approve</button>
<button onclick="approveSession('reject')">Reject</button>
<button onclick="showSession()">Show</button>
<button onclick="showAudit()">Audit</button>
</section>
<pre id="out">Ready.</pre>
<script>
async function call(path, body){
  const r = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json'},
    body: body ? JSON.stringify(body) : undefined});
  document.getElementById('out').textContent = JSON.stringify(await r.json(), null, 2);
}
async function get(path){
  const r = await fetch(path);
  document.getElementById('out').textContent = JSON.stringify(await r.json(), null, 2);
}
async function createSession(){
  const task = document.getElementById('task').value || 'demo';
  const r = await fetch('/sessions', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({task})});
  const data = await r.json();
  document.getElementById('sid').value = data.id || '';
  document.getElementById('out').textContent = JSON.stringify(data, null, 2);
}
function runSession(){ call('/sessions/' + sid() + '/run', {}); }
function approveSession(d){ call('/sessions/' + sid() + '/approve', {decision: d}); }
function showSession(){ get('/sessions/' + sid()); }
function showAudit(){ get('/sessions/' + sid() + '/audit'); }
function sid(){ return document.getElementById('sid').value; }
</script>
</body></html>
"""


def build_components(data_dir) -> tuple:
    config = Config.from_env(data_dir=data_dir)
    store = SessionStore(config.resolve_data_dir())
    policy = CapabilityPolicy(config)
    registry = ToolRegistry(policy, config)
    loop = AgentLoop(store, registry, policy, config)
    return config, store, policy, registry, loop


def create_server(data_dir, host: str = "127.0.0.1", port: int = 0):
    config, store, policy, registry, loop = build_components(data_dir)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep test output clean
            pass

        def _send(self, status: int, payload) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length == 0:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8") or "{}")

        def _parts(self) -> list:
            return [p for p in self.path.split("?")[0].split("/") if p]

        def do_GET(self):
            parts = self._parts()
            if not parts:
                body = CONSOLE_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if len(parts) == 2 and parts[0] == "sessions":
                try:
                    session = store.load_session(parts[1])
                except KeyError:
                    self._send(404, {"error": "unknown session"})
                    return
                self._send(200, session.to_dict())
                return
            if len(parts) == 3 and parts[0] == "sessions" and parts[2] == "audit":
                try:
                    store.load_session(parts[1])
                except KeyError:
                    self._send(404, {"error": "unknown session"})
                    return
                events = store.read_audit(parts[1])
                self._send(200, [e.to_dict() for e in events])
                return
            self._send(404, {"error": "not found"})

        def do_POST(self):
            parts = self._parts()
            body = self._read_json()
            if parts == ["sessions"]:
                task = body.get("task", "demo")
                plan = body.get("plan")
                if plan is None:
                    plan = DEMO_PLAN if task == "demo" else DEFAULT_PLAN
                session = store.create_session(task, plan)
                self._send(201, session.to_dict())
                return
            if len(parts) == 3 and parts[0] == "sessions" and parts[2] == "run":
                try:
                    session = store.load_session(parts[1])
                except KeyError:
                    self._send(404, {"error": "unknown session"})
                    return
                plan = body.get("plan")
                session = loop.start(session, plan)
                self._send(200, session.to_dict())
                return
            if len(parts) == 3 and parts[0] == "sessions" and parts[2] == "approve":
                try:
                    session = store.load_session(parts[1])
                except KeyError:
                    self._send(404, {"error": "unknown session"})
                    return
                decision = body.get("decision")
                if decision not in ("approve", "reject"):
                    self._send(400, {"error": "decision must be approve or reject"})
                    return
                try:
                    session = loop.resume(session, decision)
                except ValueError as exc:
                    self._send(409, {"error": str(exc)})
                    return
                self._send(200, session.to_dict())
                return
            self._send(404, {"error": "not found"})

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server

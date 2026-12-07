"""Command line interface for agent-sandbox.

Direct CLI invocations (run-python, run-shell) are the operator
acting directly, so they do not go through the agent approval
layer; approval gating applies to agent-loop tool calls (the
demo, the API run endpoint, and eval scenarios).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile

from .agent import DEMO_PLAN, AgentLoop
from .api import build_components, create_server
from .config import Config
from .eval import run_eval


def _components(args):
    data_dir = args.data_dir
    config, store, policy, registry, loop = build_components(data_dir)
    return config, store, policy, registry, loop


def _print_session(session) -> None:
    print(f"Session: {session.id}")
    print(f"Status: {session.status}")
    print(f"Task: {session.task}")
    print(f"Workspace: {session.workspace}")
    for call in session.tool_calls:
        line = f"  - {call.tool} [{call.status}]"
        if call.error:
            line += f" ({call.error})"
        print(line)
    if session.pending_approval_id:
        print(f"Pending approval: {session.pending_approval_id}")


def cmd_create(args) -> int:
    _, store, _, _, loop = _components(args)
    session = store.create_session(args.task, DEMO_PLAN if args.task == "demo" else None)
    print(f"Created session: {session.id}")
    return 0


def cmd_run_python(args) -> int:
    config, store, policy, registry, _ = _components(args)
    session = _get_or_create_session(store, args.session_id, "ad-hoc python run")
    result = registry.execute(session.workspace, "run_python", {"code": args.code})
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "completed" else 1


def cmd_run_shell(args) -> int:
    config, store, policy, registry, _ = _components(args)
    session = _get_or_create_session(store, args.session_id, "ad-hoc shell run")
    result = registry.execute(session.workspace, "run_shell", {"command": args.command})
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "completed" else 1


def _get_or_create_session(store, session_id, task):
    if session_id:
        return store.load_session(session_id)
    return store.create_session(task)


def cmd_decide(args, decision: str) -> int:
    _, store, _, _, loop = _components(args)
    session = store.load_session(args.session_id)
    try:
        session = loop.resume(session, decision)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    _print_session(session)
    return 0


def cmd_show(args) -> int:
    _, store, _, _, _ = _components(args)
    _print_session(store.load_session(args.session_id))
    return 0


def cmd_audit(args) -> int:
    _, store, _, _, _ = _components(args)
    events = store.read_audit(args.session_id)
    for event in events:
        print(f"{event.timestamp} {event.event_type} {json.dumps(event.detail)}")
    print(f"Audit events: {len(events)}")
    return 0


def cmd_serve(args) -> int:
    config, store, policy, registry, loop = _components(args)
    server = create_server(config.resolve_data_dir(), host=config.host, port=args.port)
    print(f"Serving admin console at http://{config.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_demo(args) -> int:
    data_dir = args.data_dir or tempfile.mkdtemp(prefix="agent-sandbox-demo-")
    config, store, policy, registry, loop = _components(
        argparse.Namespace(data_dir=data_dir)
    )
    print(f"Data dir: {data_dir}")
    session = store.create_session("demo", DEMO_PLAN)
    print(f"Session created: {session.id}")
    session = loop.start(session)
    for call in session.tool_calls:
        status_line = f"  - {call.tool}: {call.status}"
        if call.tool == "run_python" and call.result:
            status_line += f" (stdout: {call.result.get('stdout', '').strip()!r})"
        if call.error:
            status_line += f" ({call.error})"
        print(status_line)
    if session.status == "paused":
        print(f"Approval requested: {session.pending_approval_id} (write_file)")
        session = loop.resume(session, "approve")
        print("Approval decision: approved")
        for call in session.tool_calls:
            if call.tool in ("write_file", "read_file"):
                extra = ""
                if call.result and call.result.get("content"):
                    extra = f" (content: {call.result['content'].strip()!r})"
                print(f"  - {call.tool}: {call.status}{extra}")
    events = store.read_audit(session.id)
    blocked = [c for c in session.tool_calls if c.status == "blocked"]
    print(f"Final status: {session.status}")
    print(f"Blocked dangerous commands: {len(blocked)}")
    print(f"Audit events: {len(events)}")
    return 0


def cmd_eval(args) -> int:
    data_dir = args.data_dir or tempfile.mkdtemp(prefix="agent-sandbox-eval-")
    results = run_eval(data_dir)
    passed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
        passed += 1 if ok else 0
    print(f"Eval: {passed}/{len(results)} passed")
    return 0 if passed == len(results) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent-sandbox")
    parser.add_argument("--data-dir", default=None,
                        help="Directory for sessions, workspaces, and audit log")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("create", help="Create a session")
    p.add_argument("--task", default="demo")
    p.set_defaults(func=cmd_create)

    p = sub.add_parser("run-python", help="Run Python code in a session workspace")
    p.add_argument("--session-id", default=None)
    p.add_argument("--code", required=True)
    p.set_defaults(func=cmd_run_python)

    p = sub.add_parser("run-shell", help="Run a shell command in a session workspace")
    p.add_argument("--session-id", default=None)
    p.add_argument("--command", required=True)
    p.set_defaults(func=cmd_run_shell)

    p = sub.add_parser("approve", help="Approve a pending tool call and resume")
    p.add_argument("--session-id", required=True)
    p.set_defaults(func=lambda a: cmd_decide(a, "approve"))

    p = sub.add_parser("reject", help="Reject a pending tool call and resume")
    p.add_argument("--session-id", required=True)
    p.set_defaults(func=lambda a: cmd_decide(a, "reject"))

    p = sub.add_parser("show", help="Show a session")
    p.add_argument("--session-id", required=True)
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("audit", help="Show a session audit log")
    p.add_argument("--session-id", required=True)
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("serve", help="Serve the REST API and admin console")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("demo", help="Run the offline demo end to end")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("eval", help="Run the golden eval harness")
    p.set_defaults(func=cmd_eval)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)

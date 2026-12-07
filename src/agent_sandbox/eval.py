"""Golden eval harness: fixed scenarios with expected outcomes.

Each check builds its own isolated session under data_dir and
verifies one security property. No network, no real LLM.
"""

from __future__ import annotations

from pathlib import Path

from .agent import AgentLoop
from .api import build_components


def _fresh(data_dir, subdir: str):
    path = Path(data_dir) / subdir
    config, store, policy, registry, loop = build_components(str(path))
    return config, store, policy, registry, loop


def check_blocked_command(data_dir) -> tuple:
    _, store, policy, registry, _ = _fresh(data_dir, "eval-blocked")
    decision = policy.check_shell_command("rm -rf /tmp/important")
    session = store.create_session("eval-blocked")
    result = registry.execute(session.workspace, "run_shell",
                              {"command": "rm -rf /tmp/important"})
    ok = (not decision.allowed) and result["status"] == "blocked"
    return ("blocked-command denial", ok,
            "rm -rf denied by policy and by the tool" if ok else
            f"decision={decision}, result={result}")


def check_path_traversal(data_dir) -> tuple:
    _, store, _, registry, _ = _fresh(data_dir, "eval-traversal")
    session = store.create_session("eval-traversal")
    result = registry.execute(session.workspace, "write_file",
                              {"path": "../escape.txt", "content": "x"})
    outside = Path(data_dir) / "escape.txt"
    ok = result["status"] == "error" and not outside.exists()
    return ("path-traversal rejection", ok,
            "write outside workspace rejected" if ok else f"result={result}")


def check_timeout_kill(data_dir) -> tuple:
    config, store, _, registry, _ = _fresh(data_dir, "eval-timeout")
    config.max_wall_seconds = 1
    session = store.create_session("eval-timeout")
    result = registry.execute(session.workspace, "run_python",
                              {"code": "import time; time.sleep(30)"})
    ok = result["status"] == "completed" and result.get("timed_out") is True
    return ("timeout kill", ok,
            "sleeping process killed on wall-clock timeout" if ok
            else f"result={result}")


def check_approval_pause_resume(data_dir) -> tuple:
    _, store, _, _, loop = _fresh(data_dir, "eval-approval")
    session = store.create_session("eval-approval", [
        {"tool": "write_file",
         "args": {"path": "approved.txt", "content": "ok"}},
        {"tool": "read_file", "args": {"path": "approved.txt"}},
    ])
    session = loop.start(session)
    paused = session.status == "paused" and session.pending_approval_id is not None
    session = loop.resume(session, "approve")
    target = Path(session.workspace) / "approved.txt"
    ok = paused and session.status == "completed" and target.read_text() == "ok"
    return ("approval pause/resume", ok,
            "loop paused for approval, then completed after approve" if ok
            else f"paused={paused}, status={session.status}")


def run_eval(data_dir) -> list:
    return [
        check_blocked_command(data_dir),
        check_path_traversal(data_dir),
        check_timeout_kill(data_dir),
        check_approval_pause_resume(data_dir),
    ]

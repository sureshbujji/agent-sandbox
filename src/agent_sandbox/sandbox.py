"""Execution engine: untrusted code always runs in a subprocess.

Code is NEVER executed in-process. Each run gets a fresh child
process with cwd set to the session workspace, a scrubbed
environment (no inherited secrets), CPU and memory limits via
resource.setrlimit, a wall-clock timeout, and truncated output.
"""

from __future__ import annotations

import os
import resource
import signal
import subprocess
import sys
from pathlib import Path

from .config import Config
from .models import ExecutionResult


def _child_env(workspace: Path) -> dict:
    # Deliberately minimal: no inherited credentials or API keys.
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": str(workspace),
        "TMPDIR": str(workspace),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }


def _preexec(config: Config):
    def _apply_limits():
        resource.setrlimit(
            resource.RLIMIT_CPU,
            (config.max_cpu_seconds, config.max_cpu_seconds),
        )
        mem_bytes = config.max_memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))

    return _apply_limits


def _truncate(data: bytes, limit: int) -> tuple[bytes, bool]:
    if len(data) > limit:
        return data[:limit] + b"\n[output truncated]", True
    return data, False


def _run(argv: list, workspace: Path, config: Config) -> ExecutionResult:
    workspace.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        argv,
        cwd=str(workspace),
        env=_child_env(workspace),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        preexec_fn=_preexec(config),
        start_new_session=True,
    )
    timed_out = False
    try:
        out, err = proc.communicate(timeout=config.max_wall_seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        out, err = proc.communicate()
    out = out or b""
    err = err or b""
    out, out_trunc = _truncate(out, config.max_output_bytes)
    err, err_trunc = _truncate(err, config.max_output_bytes)
    returncode = proc.returncode
    killed_by_limit = False
    if not timed_out and returncode is not None:
        if returncode < 0 and -returncode in (signal.SIGXCPU, signal.SIGKILL):
            killed_by_limit = True
        elif returncode == 137:  # 128 + SIGKILL
            killed_by_limit = True
    return ExecutionResult(
        stdout=out.decode("utf-8", errors="replace"),
        stderr=err.decode("utf-8", errors="replace"),
        exit_code=returncode,
        timed_out=timed_out,
        killed_by_limit=killed_by_limit,
        truncated=out_trunc or err_trunc,
    )


def run_python(code: str, workspace: str | Path, config: Config) -> ExecutionResult:
    return _run([sys.executable, "-c", code], Path(workspace), config)


def run_shell(command: str, workspace: str | Path, config: Config) -> ExecutionResult:
    return _run(["/bin/sh", "-c", command], Path(workspace), config)

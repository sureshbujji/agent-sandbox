"""Configuration for agent-sandbox.

Environment variables use the AGENT_SANDBOX_ prefix. Explicit
keyword arguments always win over the environment. A data_dir is
only ever used when explicitly passed (via kwarg, env var, or the
CLI --data-dir flag); the fallback is the system temp directory,
never the home directory.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

DEFAULT_TOOLS = (
    "read_file",
    "write_file",
    "list_files",
    "run_python",
    "run_shell",
    "calc",
)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_tuple(name: str, default: tuple) -> tuple:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return tuple(part.strip() for part in raw.split(",") if part.strip())


@dataclass
class Config:
    data_dir: Path | None = None
    allowed_tools: tuple = DEFAULT_TOOLS
    allowed_network_hosts: tuple = ()
    max_cpu_seconds: int = 10
    max_memory_mb: int = 512
    max_wall_seconds: int = 30
    max_output_bytes: int = 65536
    max_steps: int = 20
    host: str = "127.0.0.1"
    port: int = 8000

    @classmethod
    def from_env(cls, **overrides) -> "Config":
        values = {
            "data_dir": (
                Path(os.environ["AGENT_SANDBOX_DATA_DIR"])
                if os.environ.get("AGENT_SANDBOX_DATA_DIR")
                else None
            ),
            "allowed_tools": _env_tuple(
                "AGENT_SANDBOX_ALLOWED_TOOLS", DEFAULT_TOOLS
            ),
            "allowed_network_hosts": _env_tuple(
                "AGENT_SANDBOX_ALLOWED_NETWORK_HOSTS", ()
            ),
            "max_cpu_seconds": _env_int("AGENT_SANDBOX_MAX_CPU_SECONDS", 10),
            "max_memory_mb": _env_int("AGENT_SANDBOX_MAX_MEMORY_MB", 512),
            "max_wall_seconds": _env_int("AGENT_SANDBOX_MAX_WALL_SECONDS", 30),
            "max_output_bytes": _env_int("AGENT_SANDBOX_MAX_OUTPUT_BYTES", 65536),
            "max_steps": _env_int("AGENT_SANDBOX_MAX_STEPS", 20),
            "host": os.environ.get("AGENT_SANDBOX_HOST", "127.0.0.1"),
            "port": _env_int("AGENT_SANDBOX_PORT", 8000),
        }
        for key, value in overrides.items():
            if value is not None:
                values[key] = value
        return cls(**values)

    def resolve_data_dir(self) -> Path:
        if self.data_dir is not None:
            return Path(self.data_dir)
        return Path(tempfile.gettempdir()) / "agent-sandbox"

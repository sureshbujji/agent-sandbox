"""Capability policy: what tools may run, and under what limits.

The policy is enforced at the tool layer before anything executes.
Dangerous shell commands are denied outright: no approval can
override a deny-list match. Sensitive-but-legitimate actions
(writes, shell) require human approval when invoked by the agent
loop; direct CLI invocations are the operator acting directly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from .config import Config

# Tools whose agent-loop invocations pause for human approval.
APPROVAL_TOOLS = frozenset({"write_file", "run_shell"})

# (pattern, reason) pairs. Checked in order; first match denies.
_DENY_PATTERNS = [
    (r"\brm\s+-[^\s|;&]*r", "recursive delete (rm -r) is denied"),
    (r"\bmkfs\b", "filesystem formatting is denied"),
    (r"\bshutdown\b", "shutdown is denied"),
    (r"\breboot\b", "reboot is denied"),
    (r"\bsudo\b", "sudo is denied"),
    (r"\bdd\b[^|;&]*\bof=/dev/", "raw device writes are denied"),
    (r":\(\)\s*\{[^}]*\}.*;", "fork bomb pattern is denied"),
    (r">\s*/dev/", "writes to device files are denied"),
    (r"\bchmod\s+[0-9]*\s+/", "permission changes on system paths are denied"),
    (r"\bchown\b", "ownership changes are denied"),
    (r"\bmount\b", "mount is denied"),
    (r"\bkill\s+-9\s+1\b", "killing init is denied"),
]

_URL_HOST_RE = re.compile(r"https?://([^/\s:]+)")
_NETWORK_TOOLS = ("curl", "wget")


@dataclass
class Decision:
    allowed: bool
    reason: str = ""


class CapabilityPolicy:
    def __init__(self, config: Config):
        self.config = config
        self.allowed_tools = set(config.allowed_tools)
        self.allowed_network_hosts = set(config.allowed_network_hosts)

    def check_tool(self, name: str) -> Decision:
        if name not in self.allowed_tools:
            return Decision(False, f"tool {name!r} is not allowlisted")
        return Decision(True, "allowlisted")

    def needs_approval(self, name: str) -> bool:
        return name in APPROVAL_TOOLS

    def check_shell_command(self, command: str) -> Decision:
        lowered = command.lower()
        for pattern, reason in _DENY_PATTERNS:
            if re.search(pattern, lowered):
                return Decision(False, reason)
        for tool in _NETWORK_TOOLS:
            if re.search(rf"\b{tool}\b", lowered):
                hosts = _URL_HOST_RE.findall(command)
                if not hosts:
                    return Decision(
                        False, f"{tool} without a URL is denied"
                    )
                for host in hosts:
                    if host not in self.allowed_network_hosts:
                        return Decision(
                            False,
                            f"host {host!r} is not in the network allowlist",
                        )
        return Decision(True, "command allowed")

    @staticmethod
    def check_relative_path(rel: str) -> Decision:
        """Workspace-relative paths only: no absolute paths, no '..'."""
        if not rel or rel.startswith("/") or PurePosixPath(rel).is_absolute():
            return Decision(False, "absolute paths are denied")
        parts = PurePosixPath(rel).parts
        if ".." in parts:
            return Decision(False, "path traversal ('..') is denied")
        return Decision(True, "path is workspace-relative")

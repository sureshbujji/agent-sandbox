"""JSON-serializable dataclasses for agent-sandbox."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ToolCall:
    id: str
    tool: str
    args: dict
    status: str  # pending_approval, completed, blocked, rejected, error
    result: dict | None = None
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ToolCall":
        return cls(**data)


@dataclass
class ApprovalRequest:
    id: str
    session_id: str
    tool_call_id: str
    tool: str
    args: dict
    status: str = "pending"  # pending, approved, rejected
    created_at: str = field(default_factory=now_iso)
    decided_at: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ApprovalRequest":
        return cls(**data)


@dataclass
class SandboxSession:
    id: str
    created_at: str
    status: str  # running, paused, completed
    task: str
    workspace: str
    plan: list = field(default_factory=list)
    current_step: int = 0
    tool_calls: list = field(default_factory=list)
    pending_approval_id: str | None = None

    def to_dict(self) -> dict:
        data = asdict(self)
        data["tool_calls"] = [
            call if isinstance(call, dict) else call.to_dict()
            for call in self.tool_calls
        ]
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "SandboxSession":
        data = dict(data)
        data["tool_calls"] = [
            call if isinstance(call, ToolCall) else ToolCall.from_dict(call)
            for call in data.get("tool_calls", [])
        ]
        return cls(**data)


@dataclass
class ExecutionResult:
    stdout: str
    stderr: str
    exit_code: int | None
    timed_out: bool = False
    killed_by_limit: bool = False
    truncated: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class AuditEvent:
    timestamp: str
    session_id: str
    event_type: str
    detail: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "AuditEvent":
        return cls(**data)

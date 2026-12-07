"""Tool-calling agent loop with approval pause/resume.

FakeLLM is deterministic and scripted: it returns the next action
from a fixed plan, so the whole loop runs offline with no real
LLM. An OpenAI-compatible adapter stub is available behind
env-only configuration and is never required or used by default.
"""

from __future__ import annotations

import os

from .config import Config
from .models import (
    ApprovalRequest,
    SandboxSession,
    ToolCall,
    new_id,
    now_iso,
)
from .policy import CapabilityPolicy
from .store import SessionStore
from .tools import ToolRegistry

DEFAULT_PLAN = [
    {"tool": "calc", "args": {"expression": "6 * 7"}},
    {"tool": "list_files", "args": {}},
]

DEMO_PLAN = [
    {"tool": "run_python", "args": {"code": "print('hello from the sandbox')"}},
    {"tool": "run_shell", "args": {"command": "rm -rf /tmp/should-not-exist"}},
    {
        "tool": "write_file",
        "args": {"path": "notes.txt", "content": "Approved by the operator.\n"},
    },
    {"tool": "read_file", "args": {"path": "notes.txt"}},
]


class FakeLLM:
    """Deterministic, scripted tool-call plan. No network, no model."""

    def __init__(self, plan: list):
        self.plan = list(plan)

    def next_action(self, step: int, task: str) -> dict | None:
        if step < len(self.plan):
            return self.plan[step]
        return None


class OpenAICompatibleAdapter:
    """Stub only: reads config from env, never hardcodes keys.

    Set AGENT_SANDBOX_LLM_BASE_URL and AGENT_SANDBOX_LLM_API_KEY to
    point it at an OpenAI-compatible endpoint. It is not used by the
    CLI demo or the tests, which run fully offline with FakeLLM.
    """

    def __init__(self):
        self.base_url = os.environ.get("AGENT_SANDBOX_LLM_BASE_URL", "")
        self.api_key = os.environ.get("AGENT_SANDBOX_LLM_API_KEY", "")

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    def next_action(self, step: int, task: str) -> dict | None:
        raise RuntimeError(
            "OpenAICompatibleAdapter is a stub: no live LLM calls are made"
        )


class AgentLoop:
    def __init__(
        self,
        store: SessionStore,
        registry: ToolRegistry,
        policy: CapabilityPolicy,
        config: Config,
    ):
        self.store = store
        self.registry = registry
        self.policy = policy
        self.config = config

    def start(
        self, session: SandboxSession, plan: list | None = None
    ) -> SandboxSession:
        if plan is not None:
            session.plan = list(plan)
            session.current_step = 0
        session.status = "running"
        self._drive(session)
        return session

    def resume(
        self, session: SandboxSession, decision: str
    ) -> SandboxSession:
        if session.pending_approval_id is None:
            raise ValueError("session is not waiting for approval")
        approval = self.store.load_approval(session.pending_approval_id)
        call = next(
            (c for c in session.tool_calls if c.id == approval.tool_call_id),
            None,
        )
        if call is None:
            raise ValueError("pending tool call not found")
        if decision == "approve":
            approval.status = "approved"
            approval.decided_at = now_iso()
            result = self.registry.execute(
                session.workspace, approval.tool, approval.args
            )
            call.status = result.get("status", "completed")
            call.result = result
            if call.status == "error":
                call.error = result.get("error")
            self.store.append_audit(
                session.id, "approval_approved", {"tool": approval.tool}
            )
        elif decision == "reject":
            approval.status = "rejected"
            approval.decided_at = now_iso()
            call.status = "rejected"
            self.store.append_audit(
                session.id, "approval_rejected", {"tool": approval.tool}
            )
        else:
            raise ValueError("decision must be 'approve' or 'reject'")
        self.store.save_approval(approval)
        session.pending_approval_id = None
        session.current_step += 1
        session.status = "running"
        self._drive(session)
        return session

    def _record(
        self, session: SandboxSession, tool: str, args: dict, result: dict
    ) -> ToolCall:
        call = ToolCall(
            id=new_id(),
            tool=tool,
            args=args,
            status=result.get("status", "completed"),
            result=result,
            error=result.get("error"),
        )
        session.tool_calls.append(call)
        return call

    def _drive(self, session: SandboxSession) -> None:
        while session.current_step < len(session.plan):
            if session.current_step >= self.config.max_steps:
                break
            action = session.plan[session.current_step]
            tool = action["tool"]
            args = action.get("args", {})

            tool_decision = self.policy.check_tool(tool)
            if not tool_decision.allowed:
                result = {"status": "blocked", "error": tool_decision.reason}
                self._record(session, tool, args, result)
                self.store.append_audit(
                    session.id, "tool_blocked", {"tool": tool, "reason": result["error"]}
                )
                session.current_step += 1
                continue

            # Deny-list applies before approval: no approval overrides it.
            if tool == "run_shell":
                shell_decision = self.policy.check_shell_command(
                    args.get("command", "")
                )
                if not shell_decision.allowed:
                    result = {"status": "blocked", "error": shell_decision.reason}
                    self._record(session, tool, args, result)
                    self.store.append_audit(
                        session.id,
                        "tool_blocked",
                        {"tool": tool, "reason": result["error"]},
                    )
                    session.current_step += 1
                    continue

            if self.policy.needs_approval(tool):
                call = ToolCall(
                    id=new_id(),
                    tool=tool,
                    args=args,
                    status="pending_approval",
                )
                session.tool_calls.append(call)
                approval = ApprovalRequest(
                    id=new_id(),
                    session_id=session.id,
                    tool_call_id=call.id,
                    tool=tool,
                    args=args,
                )
                self.store.save_approval(approval)
                session.pending_approval_id = approval.id
                session.status = "paused"
                self.store.append_audit(
                    session.id,
                    "approval_requested",
                    {"tool": tool, "approval_id": approval.id},
                )
                self.store.save_session(session)
                return

            result = self.registry.execute(session.workspace, tool, args)
            self._record(session, tool, args, result)
            self.store.append_audit(
                session.id, "tool_executed", {"tool": tool, "status": result["status"]}
            )
            session.current_step += 1

        session.status = "completed"
        self.store.append_audit(session.id, "session_completed", {})
        self.store.save_session(session)

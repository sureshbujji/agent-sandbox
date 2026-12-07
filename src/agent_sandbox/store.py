"""Persistence: JSON session files plus a JSONL audit log.

Everything lives under data_dir: sessions/<id>.json,
approvals/<id>.json, workspaces/<id>/, audit.jsonl. Nothing is
written outside data_dir.
"""

from __future__ import annotations

import json
from pathlib import Path

from .models import (
    ApprovalRequest,
    AuditEvent,
    SandboxSession,
    new_id,
    now_iso,
)


class SessionStore:
    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.sessions_dir = self.data_dir / "sessions"
        self.approvals_dir = self.data_dir / "approvals"
        self.workspaces_dir = self.data_dir / "workspaces"
        self.audit_path = self.data_dir / "audit.jsonl"
        for directory in (
            self.sessions_dir,
            self.approvals_dir,
            self.workspaces_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    def create_session(self, task: str, plan: list | None = None) -> SandboxSession:
        session_id = new_id()
        workspace = self.workspaces_dir / session_id
        workspace.mkdir(parents=True, exist_ok=True)
        session = SandboxSession(
            id=session_id,
            created_at=now_iso(),
            status="running",
            task=task,
            workspace=str(workspace),
            plan=list(plan or []),
        )
        self.save_session(session)
        self.append_audit(session.id, "session_created", {"task": task})
        return session

    def save_session(self, session: SandboxSession) -> None:
        path = self.sessions_dir / f"{session.id}.json"
        path.write_text(json.dumps(session.to_dict(), indent=2), encoding="utf-8")

    def load_session(self, session_id: str) -> SandboxSession:
        path = self.sessions_dir / f"{session_id}.json"
        if not path.exists():
            raise KeyError(f"unknown session {session_id!r}")
        return SandboxSession.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def list_sessions(self) -> list:
        sessions = []
        for path in sorted(self.sessions_dir.glob("*.json")):
            sessions.append(
                SandboxSession.from_dict(json.loads(path.read_text(encoding="utf-8")))
            )
        return sessions

    def save_approval(self, approval: ApprovalRequest) -> None:
        path = self.approvals_dir / f"{approval.id}.json"
        path.write_text(json.dumps(approval.to_dict(), indent=2), encoding="utf-8")

    def load_approval(self, approval_id: str) -> ApprovalRequest:
        path = self.approvals_dir / f"{approval_id}.json"
        if not path.exists():
            raise KeyError(f"unknown approval {approval_id!r}")
        return ApprovalRequest.from_dict(
            json.loads(path.read_text(encoding="utf-8"))
        )

    def append_audit(self, session_id: str, event_type: str, detail: dict) -> None:
        event = AuditEvent(
            timestamp=now_iso(),
            session_id=session_id,
            event_type=event_type,
            detail=detail,
        )
        with self.audit_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event.to_dict()) + "\n")

    def read_audit(self, session_id: str) -> list:
        if not self.audit_path.exists():
            return []
        events = []
        for line in self.audit_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            event = AuditEvent.from_dict(json.loads(line))
            if event.session_id == session_id:
                events.append(event)
        return events

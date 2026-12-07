"""Tool registry: every tool declares its capability and approval need.

All file access is workspace-relative; path traversal is rejected
before any filesystem access. Shell commands pass through the
capability policy before execution.
"""

from __future__ import annotations

import ast
import operator
from dataclasses import dataclass
from pathlib import Path

from .config import Config
from .models import ExecutionResult
from .policy import APPROVAL_TOOLS, CapabilityPolicy
from . import sandbox


@dataclass
class ToolDef:
    name: str
    capability: str
    needs_approval: bool
    description: str


TOOL_DEFS = [
    ToolDef("read_file", "read", False, "Read a workspace-relative file."),
    ToolDef("write_file", "write", True, "Write a workspace-relative file."),
    ToolDef("list_files", "read", False, "List files in the workspace."),
    ToolDef("run_python", "execute", False, "Run Python code in a subprocess."),
    ToolDef("run_shell", "execute", True, "Run a shell command in a subprocess."),
    ToolDef("calc", "compute", False, "Evaluate an arithmetic expression."),
]

_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNOPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def evaluate_expression(expression: str):
    """Evaluate arithmetic only. Names, calls, attributes are rejected."""
    tree = ast.parse(expression, mode="eval")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
            return _BINOPS[type(node.op)](_eval(node.left), _eval(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNOPS:
            return _UNOPS[type(node.op)](_eval(node.operand))
        raise ValueError(f"unsupported expression element: {type(node).__name__}")

    return _eval(tree)


class ToolRegistry:
    def __init__(self, policy: CapabilityPolicy, config: Config):
        self.policy = policy
        self.config = config
        self.defs = {d.name: d for d in TOOL_DEFS}

    def describe(self) -> list:
        return [d for d in TOOL_DEFS if d.name in self.policy.allowed_tools]

    def _resolve(self, workspace: Path, rel: str) -> Path:
        decision = self.policy.check_relative_path(rel)
        if not decision.allowed:
            raise ValueError(decision.reason)
        base = workspace.resolve()
        target = (base / rel).resolve()
        if target != base and base not in target.parents:
            raise ValueError("path escapes the workspace")
        return target

    def execute(self, workspace: str | Path, name: str, args: dict) -> dict:
        """Returns a dict with status plus tool-specific result fields."""
        workspace = Path(workspace)
        decision = self.policy.check_tool(name)
        if not decision.allowed:
            return {"status": "blocked", "error": decision.reason}
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return {"status": "error", "error": f"no handler for tool {name!r}"}
        try:
            return handler(workspace, args or {})
        except ValueError as exc:
            return {"status": "error", "error": str(exc)}
        except OSError as exc:
            return {"status": "error", "error": str(exc)}

    def _tool_read_file(self, workspace: Path, args: dict) -> dict:
        path = self._resolve(workspace, args["path"])
        text = path.read_text(encoding="utf-8", errors="replace")
        truncated = False
        if len(text.encode("utf-8")) > self.config.max_output_bytes:
            text = text.encode("utf-8")[: self.config.max_output_bytes].decode(
                "utf-8", errors="replace"
            )
            truncated = True
        return {"status": "completed", "content": text, "truncated": truncated}

    def _tool_write_file(self, workspace: Path, args: dict) -> dict:
        path = self._resolve(workspace, args["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(args.get("content", ""), encoding="utf-8")
        return {"status": "completed", "path": str(path.relative_to(workspace.resolve()))}

    def _tool_list_files(self, workspace: Path, args: dict) -> dict:
        base = workspace.resolve()
        files = sorted(
            str(p.relative_to(base)) for p in base.rglob("*") if p.is_file()
        )
        return {"status": "completed", "files": files}

    def _tool_run_python(self, workspace: Path, args: dict) -> dict:
        result: ExecutionResult = sandbox.run_python(
            args["code"], workspace, self.config
        )
        return {"status": "completed", **result.to_dict()}

    def _tool_run_shell(self, workspace: Path, args: dict) -> dict:
        command = args["command"]
        decision = self.policy.check_shell_command(command)
        if not decision.allowed:
            return {"status": "blocked", "error": decision.reason}
        result: ExecutionResult = sandbox.run_shell(command, workspace, self.config)
        return {"status": "completed", **result.to_dict()}

    def _tool_calc(self, workspace: Path, args: dict) -> dict:
        try:
            value = evaluate_expression(args["expression"])
        except (ValueError, SyntaxError, ZeroDivisionError) as exc:
            return {"status": "error", "error": f"invalid expression: {exc}"}
        return {"status": "completed", "value": value}


def tool_needs_approval(name: str) -> bool:
    return name in APPROVAL_TOOLS

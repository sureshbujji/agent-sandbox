# agent-sandbox

A secure execution environment for AI agents. An agent loop
proposes tool calls; a capability policy decides what may run;
untrusted code and shell commands execute only in a subprocess
with an isolated workspace, a scrubbed environment, CPU/memory
limits, a wall-clock timeout, and truncated output; and
sensitive actions (writes, shell) pause for human approval
before they execute. Every session, tool call, approval, and
block is recorded in a JSONL audit log.

Distinct from sibling projects: schema-migration-agent plans
and applies database migrations, and the other daily projects
cover RAG, voice, and research agents. This one is about the
execution layer itself — how an agent's actions are contained,
gated, and audited.

> **Approval is mandatory for agent actions.** The agent loop
> pauses on any write or shell tool call until a human approves
> or rejects it. Deny-list matches (destructive commands,
> non-allowlisted network hosts) are blocked outright — no
> approval can override them. Code is never executed
> in-process: every run goes through a subprocess.

## What it does

- **Policy:** allowlisted tools, per-session resource limits
  (max CPU seconds, max memory MB, max wall-clock seconds,
  max output bytes), a dangerous-command deny list
  (`rm -rf`, `mkfs`, `shutdown`, `sudo`, fork bombs, raw
  device writes, and more), a network-host allowlist enforced
  for `curl`/`wget`, and approval gating for write/shell
  actions.
- **Execution engine:** runs untrusted Python code and shell
  commands in a subprocess with cwd set to an isolated
  per-session workspace under `--data-dir`, a scrubbed
  environment (no inherited secrets, `HOME` pointed at the
  workspace), `resource.setrlimit` CPU/memory limits, a
  subprocess timeout with process-group kill, and output
  truncation. Returns stdout, stderr, exit code, and
  `timed_out` / `killed_by_limit` flags.
- **Tools:** `read_file`, `write_file` (workspace-relative
  only — absolute paths and `..` traversal are rejected),
  `list_files`, `run_python`, `run_shell` (policy-gated),
  `calc` (arithmetic only — names, calls, and attributes are
  rejected by an AST evaluator). Each tool declares its
  capability and whether it needs approval.
- **Agent loop:** a deterministic, scripted `FakeLLM` drives
  a tool-calling loop offline (no real LLM needed); an
  OpenAI-compatible adapter stub exists behind env-only
  configuration and is never required. The loop pauses on
  approval-gated tools and resumes after approve/reject,
  recording the full trace.
- **Store:** JSON session files plus a JSONL audit log under
  `--data-dir`. Nothing is written outside the data dir.
- **Interfaces:** CLI plus a stdlib `http.server` REST API
  and a single-page light-theme HTML admin console; a golden
  eval harness checks blocked-command denial, path-traversal
  rejection, timeout kill, and approval pause/resume.

## Architecture

```
CLI / API ──► agent loop ──► policy ──► tools ──► sandbox (subprocess)
   │             │             │           │          │
   │          FakeLLM       deny list   registry    rlimit +
   │          (scripted)    allowlist   (6 tools)   timeout +
   │             │          approval                  scrubbed env
   └──────► store (JSON sessions + JSONL audit log)
              eval (golden security harness)
```

| Module | Responsibility |
|---|---|
| `config` | `Config`: `AGENT_SANDBOX_*` env vars, explicit kwargs win, explicit `data_dir` only |
| `models` | `SandboxSession`, `ToolCall`, `ExecutionResult`, `AuditEvent`, `ApprovalRequest` (JSON-serializable dataclasses) |
| `policy` | Capability policy: tool allowlist, deny-list shell rules, network-host allowlist, approval gating, path checks |
| `sandbox` | Subprocess execution: isolated cwd, scrubbed env, rlimit CPU/memory, timeout kill, output truncation |
| `tools` | Tool registry: file tools (workspace-relative), `run_python`/`run_shell`, AST-only `calc` |
| `agent` | Tool-calling loop with approval pause/resume; deterministic `FakeLLM`; OpenAI-compatible stub (env only) |
| `store` | JSON session files, approval records, JSONL audit log under `data_dir` |
| `api` | `http.server` endpoints: sessions/run/approve/audit + HTML console |
| `cli` | create/run-python/run-shell/approve/reject/show/audit/serve/demo/eval |
| `eval` | Golden harness: blocked command, path traversal, timeout kill, approval pause/resume |

Data flow: CLI/API → `AgentLoop` (plan) → `policy` check
(deny → blocked; sensitive → approval pause) → `tools`
→ `sandbox` subprocess (isolated workspace, limits) →
result + `store` audit event. Runtime data lives only under
`--data-dir` — never the home directory or the project
directory.

## How to run

Stdlib only — no dependencies to install:

```bash
cd agent-sandbox
PYTHONPATH=src python3 -m agent_sandbox --data-dir /tmp/agent-sandbox-demo demo
```

The demo runs fully offline with the scripted FakeLLM: it
creates a session, runs a safe Python snippet, shows a
dangerous `rm -rf` command being blocked, pauses on an
approval-gated write, approves it, reads the file back, and
prints the audit count.

Full workflow:

```bash
PYTHONPATH=src python3 -m agent_sandbox --data-dir /tmp/sbx create --task demo
PYTHONPATH=src python3 -m agent_sandbox --data-dir /tmp/sbx \
  run-python --code "print('hello')"
PYTHONPATH=src python3 -m agent_sandbox --data-dir /tmp/sbx \
  run-shell --command "echo hi"
PYTHONPATH=src python3 -m agent_sandbox --data-dir /tmp/sbx \
  show --session-id <id>
PYTHONPATH=src python3 -m agent_sandbox --data-dir /tmp/sbx \
  audit --session-id <id>
PYTHONPATH=src python3 -m agent_sandbox --data-dir /tmp/sbx \
  serve --port 8000   # HTML console at http://127.0.0.1:8000
PYTHONPATH=src python3 -m agent_sandbox --data-dir /tmp/sbx eval
```

API (same process model, stdlib `http.server`):

```bash
POST /sessions                 {"task": "demo"}            -> session (201)
POST /sessions/<id>/run        {}                           -> session (pauses on approval)
POST /sessions/<id>/approve    {"decision": "approve"}      -> session (resumed)
GET  /sessions/<id>             -> session
GET  /sessions/<id>/audit       -> audit events
GET  /                         -> HTML admin console
```

## Test results

Run with: `PYTHONPATH=src python3 -m unittest discover -s tests`

| Suite | Tests |
|---|---|
| config (precedence, env parsing, temp-dir default) | 10 |
| policy (deny/allow decisions, traversal, approval gating) | 19 |
| sandbox (subprocess, timeout/CPU kill, truncation, env scrub) | 11 |
| tools (file safety, AST calc, shell gating) | 16 |
| agent (pause/resume, blocked commands, step budget) | 11 |
| store (session round-trip, scoped audit log) | 9 |
| api (live server on an ephemeral port) | 9 |
| cli (incl. demo, eval) + eval harness | 9 |
| **Total** | **94 passed, 0 failed** |

The golden eval harness itself passes 4/4 cases
(`... eval` command). The demo was verified end-to-end: safe
Python run prints `hello from the sandbox`, the `rm -rf`
command is blocked, the approval-gated write is approved and
read back, and 7 audit events are recorded.

## Limitations (stated honestly)

- Subprocess + `setrlimit` isolation is not a full container
  sandbox: it does not isolate the filesystem beyond the
  workspace cwd, the network stack, or the process tree, and a
  sufficiently privileged child process could still reach
  resources the OS user can reach. For untrusted code from
  strangers, run this inside a real container or VM.
- Network policy is enforced at the tool layer (curl/wget
  host allowlist), not at the kernel layer: Python code run
  via `run_python` can open sockets the policy does not see.
  Use OS-level network namespaces for hard network isolation.
- The agent's "LLM" is a scripted plan, not a model: it
  demonstrates the loop, policy, and approval machinery, not
  autonomous reasoning. The OpenAI-compatible adapter is a
  stub and makes no live calls.
- Resource limits use `RLIMIT_AS` (virtual memory), which is
  approximate for runtimes that reserve large address spaces;
  CPU limits rely on `SIGXCPU` termination behavior.

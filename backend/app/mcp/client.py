"""Per-run MCP client layer (doc 03, 3.3): namespacing, guards, discovery with timeouts, per-agent assignment.

One `MultiServerMCPClient` is built per run because the tool token is per run. A dead server is skipped and
reported, never fatal.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from langchain_core.tools import BaseTool

log = logging.getLogger("moa.mcp")

DISCOVERY_TIMEOUT_S = 8
DESCRIPTION_CAP = 1000
SECRET_KEYS = ("token", "secret", "password", "authorization", "api_key", "apikey", "key", "cookie")

# Server name -> specialist agent that may use its tools. Unknown (user/global) servers go to the research agent.
AGENT_BY_SERVER = {"web_search": "research", "rag": "rag", "sandbox": "coding"}


@dataclass
class ServerSpec:
    """What the client needs to know about one registry row. Credentials are already decrypted."""

    id: str
    name: str
    display_name: str
    scope: str  # builtin | global | user
    transport: str  # streamable_http | sse | stdio
    url: str | None = None
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)  # auth for third-party servers
    auth_type: str = "none"  # none | bearer | header | tool_token
    call_timeout_s: int = 30
    max_calls_per_run: int = 20
    requires_approval: bool = False
    allowed_tools: list[str] | None = None  # persona allow-list, None = all

    @property
    def builtin(self) -> bool:
        return self.scope == "builtin"


@dataclass
class McpToolset:
    tools: list[BaseTool] = field(default_factory=list)  # namespaced and guarded
    by_agent: dict[str, list[BaseTool]] = field(default_factory=dict)
    servers: dict[str, ServerSpec] = field(default_factory=dict)
    unreachable: dict[str, str] = field(default_factory=dict)  # server name -> error


class RunCounters:
    """Per-run call budget per server."""

    def __init__(self) -> None:
        self._n: dict[str, int] = defaultdict(int)

    def incr(self, server: str) -> int:
        self._n[server] += 1
        return self._n[server]


def redact(value: Any, depth: int = 0) -> Any:
    """Mask secret-looking keys and truncate long strings so traces and audit rows stay safe."""
    if depth > 4:
        return "…"
    if isinstance(value, dict):
        return {
            k: "***" if any(s in str(k).lower() for s in SECRET_KEYS) else redact(v, depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v, depth + 1) for v in value[:20]]
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + "…"
    return value


def namespaced(tool: BaseTool, spec: ServerSpec) -> BaseTool:
    """`search` on server `web_search` becomes `web_search__search`, so no server can shadow another's tool."""
    original = tool.name
    clone = tool.model_copy()
    clone.name = f"{spec.name}__{original}"
    clone.description = f"[{spec.display_name}] {tool.description or ''}"[:DESCRIPTION_CAP]  # untrusted: capped
    clone.metadata = {
        **(tool.metadata or {}), "mcp_server": spec.name, "mcp_tool": original,
        "builtin": spec.builtin, "requires_approval": spec.requires_approval,
    }
    return clone


AuditFn = Callable[[ServerSpec, str, str, int, Any], Awaitable[None]]


def guard(tool: BaseTool, spec: ServerSpec, counters: RunCounters, audit: AuditFn | None = None) -> BaseTool:
    """Per-run call budget, per-call timeout and an audit record. Limits are returned as tool results, not raised."""
    inner = tool.coroutine
    if inner is None:  # sync-only tool: nothing to wrap
        return tool
    mcp_tool = (tool.metadata or {}).get("mcp_tool", tool.name)

    async def wrapped(*args: Any, **kwargs: Any) -> Any:
        if counters.incr(spec.name) > spec.max_calls_per_run:
            return "Tool call limit reached for this server in this run.", None
        started, status = time.monotonic(), "ok"
        try:
            return await asyncio.wait_for(inner(*args, **kwargs), spec.call_timeout_s)
        except asyncio.TimeoutError:
            status = "timeout"
            return f"Tool timed out after {spec.call_timeout_s}s.", None
        except asyncio.CancelledError:
            status = "cancelled"
            raise
        except Exception:
            status = "error"
            raise
        finally:
            if audit is not None:
                try:
                    await audit(spec, mcp_tool, status, int((time.monotonic() - started) * 1000), redact(kwargs))
                except Exception:  # noqa: BLE001 - auditing must never break a call
                    log.exception("mcp audit failed")

    clone = tool.model_copy()
    clone.coroutine = wrapped
    return clone


def tool_allowed(spec: ServerSpec, tool_name: str) -> bool:
    return spec.allowed_tools is None or tool_name in spec.allowed_tools


def assign_to_agents(tools: list[BaseTool]) -> dict[str, list[BaseTool]]:
    out: dict[str, list[BaseTool]] = defaultdict(list)
    for t in tools:
        server = (t.metadata or {}).get("mcp_server", "")
        out[AGENT_BY_SERVER.get(server, "research")].append(t)
    return dict(out)


def connection_for(spec: ServerSpec, tool_token: str) -> dict[str, Any]:
    """The tool token goes ONLY to built-in servers that ask for it. Others get just their own credentials."""
    if spec.transport == "stdio":
        return {"transport": "stdio", "command": spec.command, "args": spec.args, "env": spec.env or None}
    headers = dict(spec.headers)
    if spec.auth_type == "tool_token" and spec.builtin:
        headers["Authorization"] = f"Bearer {tool_token}"
    return {
        "transport": "streamable_http" if spec.transport == "streamable_http" else "sse",
        "url": spec.url,
        "headers": headers or None,
        "timeout": timedelta(seconds=spec.call_timeout_s),
    }


async def build_mcp_toolset(
    specs: list[ServerSpec],
    tool_token: str,
    *,
    audit: AuditFn | None = None,
    on_unreachable: Callable[[ServerSpec, str], Awaitable[None]] | None = None,
    counters: RunCounters | None = None,
) -> McpToolset:
    from langchain_mcp_adapters.client import MultiServerMCPClient

    counters = counters or RunCounters()
    toolset = McpToolset(servers={s.name: s for s in specs})
    if not specs:
        return toolset
    client = MultiServerMCPClient({s.name: connection_for(s, tool_token) for s in specs})

    async def discover(spec: ServerSpec) -> list[BaseTool]:
        try:
            found = await asyncio.wait_for(client.get_tools(server_name=spec.name), DISCOVERY_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 - one dead server must not break the run
            reason = f"{type(exc).__name__}: {exc}"[:300]
            log.warning("mcp server unavailable server=%s error=%s", spec.name, reason)
            toolset.unreachable[spec.name] = reason
            if on_unreachable is not None:
                await on_unreachable(spec, reason)
            return []
        return [guard(namespaced(t, spec), spec, counters, audit) for t in found if tool_allowed(spec, t.name)]

    for batch in await asyncio.gather(*(discover(s) for s in specs)):  # parallel: total wait is one timeout
        toolset.tools += batch
    toolset.by_agent = assign_to_agents(toolset.tools)
    return toolset

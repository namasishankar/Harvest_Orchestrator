"""Adapters that let the gateway treat each downstream agent uniformly.

The Orchestrator is an MCP *client* to the six agent MCP *servers* (spec §5.2).
Two adapters implement the same interface:

* :class:`InProcessDownstream` — wraps an agent's FastMCP object directly (no
  transport). Fast and deterministic; used by the test suite and by anything
  running the whole simulation in one process.
* :class:`SessionDownstream` — wraps an MCP :class:`ClientSession`, so it works
  over either transport: stdio (agent subprocess, ``connect_stdio_downstreams``)
  or Streamable HTTP (agent HTTP server, ``connect_http_downstreams``) — the
  production paths of spec §5.3.

Both normalize returns to ``types.Tool`` lists and ``types.CallToolResult``.
"""

from __future__ import annotations

import json
from contextlib import AsyncExitStack

from mcp import types
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP


def _error_result(message: str) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps({"ok": False, "error": message}))],
        isError=True,
    )


class Downstream:
    prefix: str

    async def tools(self) -> list[types.Tool]:  # pragma: no cover - interface
        raise NotImplementedError

    async def call(self, name: str, args: dict) -> types.CallToolResult:  # pragma: no cover
        raise NotImplementedError

    async def read(self, uri: str) -> str:  # pragma: no cover - interface
        raise NotImplementedError


class InProcessDownstream(Downstream):
    def __init__(self, prefix: str, mcp: FastMCP):
        self.prefix = prefix
        self.mcp = mcp

    async def tools(self) -> list[types.Tool]:
        return await self.mcp.list_tools()

    async def call(self, name: str, args: dict) -> types.CallToolResult:
        try:
            res = await self.mcp.call_tool(name, args or {})
        except Exception as exc:  # tool raised (unexpected — agents return reject dicts)
            return _error_result(f"{type(exc).__name__}: {exc}")
        if isinstance(res, tuple):
            content = list(res[0])
            structured = res[1] if len(res) > 1 else None
        else:
            content = list(res)
            structured = None
        return types.CallToolResult(content=content, structuredContent=structured, isError=False)

    async def read(self, uri: str) -> str:
        results = await self.mcp.read_resource(uri)
        for r in results:
            return r.content if isinstance(r.content, str) else r.content.decode()
        return ""


class SessionDownstream(Downstream):
    """Wraps an MCP :class:`ClientSession` — transport-agnostic (stdio or HTTP)."""

    def __init__(self, prefix: str, session: ClientSession):
        self.prefix = prefix
        self.session = session

    async def tools(self) -> list[types.Tool]:
        return (await self.session.list_tools()).tools

    async def call(self, name: str, args: dict) -> types.CallToolResult:
        return await self.session.call_tool(name, args or {})

    async def read(self, uri: str) -> str:
        res = await self.session.read_resource(uri)
        for c in res.contents:
            text = getattr(c, "text", None)
            if text is not None:
                return text
        return ""


# Back-compat alias: a stdio downstream is just a session downstream.
StdioDownstream = SessionDownstream


async def connect_stdio_downstreams(stack: AsyncExitStack, agents, world_db: str) -> dict[str, SessionDownstream]:
    """Spawn each agent as a stdio subprocess and open a client session.

    All subprocesses inherit ``HARVEST_WORLD_DB`` so they share one simulated
    world with the gateway (spec §3 shared bus/state).
    """
    import os
    import sys

    env = {**os.environ, "HARVEST_WORLD_DB": world_db}
    downstreams: dict[str, SessionDownstream] = {}
    for spec in agents:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", spec.module],
            env=env,
            cwd=os.getcwd(),
        )
        read, write = await stack.enter_async_context(stdio_client(params))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        downstreams[spec.prefix] = SessionDownstream(spec.prefix, session)
    return downstreams


async def connect_http_downstreams(stack: AsyncExitStack, agents, host: str) -> dict[str, SessionDownstream]:
    """Connect to each agent's Streamable HTTP endpoint (spec §5.3).

    Agents are expected to already be running as HTTP servers on their internal
    ports (see ``harvest_common.launch``); the gateway is a pure MCP client here.
    """
    downstreams: dict[str, SessionDownstream] = {}
    for spec in agents:
        read, write, _ = await stack.enter_async_context(streamable_http_client(spec.url(host)))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        downstreams[spec.prefix] = SessionDownstream(spec.prefix, session)
    return downstreams

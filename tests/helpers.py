"""Shared helpers for exercising FastMCP servers in tests."""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP


async def call_json(mcp: FastMCP, name: str, args: dict[str, Any] | None = None) -> Any:
    """Call a tool and return its parsed JSON result dict.

    Handles both the ``list[content]`` and ``(content, structured)`` shapes that
    different FastMCP versions return from ``call_tool``.
    """
    res = await mcp.call_tool(name, args or {})
    content = res[0] if isinstance(res, tuple) else res
    # Prefer structured content when present (tuple form).
    if isinstance(res, tuple) and len(res) > 1 and isinstance(res[1], dict):
        structured = res[1]
        # FastMCP wraps non-dict returns under {"result": ...}; unwrap dicts directly.
        if set(structured.keys()) == {"result"}:
            return structured["result"]
        return structured
    for item in content:
        text = getattr(item, "text", None)
        if text is not None:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return text
    return None


async def read_json(mcp: FastMCP, uri: str) -> Any:
    """Read a resource and return its parsed JSON body."""
    res = await mcp.read_resource(uri)
    item = res[0] if isinstance(res, (list, tuple)) else res
    text = getattr(item, "content", None)
    if text is None:
        text = getattr(item, "text", None)
    return json.loads(text)

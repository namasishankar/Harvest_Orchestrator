"""High-level operator API over an MCP client session to the gateway.

Wraps a raw :class:`mcp.ClientSession` (connected to the Orchestrator gateway)
with convenience methods for the operations an operator console needs:
read facility status/KPIs, view and resolve the approval queue, set facility
mode, broadcast alerts, and trip the kill switch. The dashboard never talks to
sub-agent servers directly — only through the gateway (spec §5.2).
"""

from __future__ import annotations

import json
from typing import Any

from mcp.client.session import ClientSession


def _parse_call(result) -> dict:
    if getattr(result, "structuredContent", None):
        return result.structuredContent
    for c in result.content:
        text = getattr(c, "text", None)
        if text is not None:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"text": text}
    return {}


def _parse_resource(result) -> Any:
    for c in result.contents:
        text = getattr(c, "text", None)
        if text is not None:
            return json.loads(text)
    return None


class GatewayClient:
    def __init__(self, session: ClientSession):
        self.session = session

    async def tool_names(self) -> list[str]:
        return sorted(t.name for t in (await self.session.list_tools()).tools)

    async def facility_status(self) -> dict:
        return _parse_resource(await self.session.read_resource("facility://status"))

    async def kpis(self) -> dict:
        return _parse_resource(await self.session.read_resource("facility://kpis"))

    async def approvals(self) -> list[dict]:
        body = _parse_resource(await self.session.read_resource("facility://approval-queue"))
        return body.get("pending", []) if body else []

    async def approve(self, approval_id: int, note: str = "") -> dict:
        return _parse_call(
            await self.session.call_tool(
                "orchestrator.resolve_approval",
                {"approval_id": approval_id, "decision": "approved", "note": note},
            )
        )

    async def reject(self, approval_id: int, note: str = "") -> dict:
        return _parse_call(
            await self.session.call_tool(
                "orchestrator.resolve_approval",
                {"approval_id": approval_id, "decision": "rejected", "note": note},
            )
        )

    async def set_mode(self, mode: str) -> dict:
        return _parse_call(await self.session.call_tool("orchestrator.set_facility_mode", {"mode": mode}))

    async def broadcast(self, message: str, severity: str = "info") -> dict:
        return _parse_call(
            await self.session.call_tool(
                "orchestrator.broadcast_alert", {"message": message, "severity": severity}
            )
        )

    async def pause_agent(self, agent_id: str) -> dict:
        return _parse_call(await self.session.call_tool("orchestrator.pause_agent", {"agent_id": agent_id}))

    async def resume_agent(self, agent_id: str) -> dict:
        return _parse_call(await self.session.call_tool("orchestrator.resume_agent", {"agent_id": agent_id}))

    async def emergency_stop_all(self) -> dict:
        return _parse_call(await self.session.call_tool("orchestrator.emergency_stop_all", {}))

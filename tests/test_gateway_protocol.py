"""End-to-end protocol test: drive the gateway through a real MCP ClientSession.

Validates the low-level server handlers (tools/list, tools/call, resources/read)
over the actual MCP wire path, not just via direct ``dispatch`` calls.

The client session is opened inside each test (not in a yielding fixture) to
avoid pytest-asyncio finalizing the anyio cancel scope in a different task.
"""

from __future__ import annotations

import json

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from orchestrator.gateway import build_inprocess_orchestrator


@pytest.fixture
async def orch(world):
    return await build_inprocess_orchestrator(world)


async def test_list_tools_over_protocol(orch):
    async with create_connected_server_and_client_session(orch.server) as session:
        await session.initialize()
        tools = (await session.list_tools()).tools
    names = {t.name for t in tools}
    assert "climate.set_led_intensity" in names
    assert "orchestrator.emergency_stop_all" in names
    climate = next(t for t in tools if t.name == "climate.set_led_intensity")
    assert (climate.meta or {}).get("risk") == "routine"


async def test_call_tool_over_protocol(orch):
    async with create_connected_server_and_client_session(orch.server) as session:
        await session.initialize()
        result = await session.call_tool("climate.set_led_intensity", {"zone": "wheel-1-tier-1", "level": 60})
    assert result.isError is False
    assert orch.world.get("climate")["zones"]["wheel-1-tier-1"]["led_level"] == 60


async def test_material_call_held_over_protocol(orch):
    async with create_connected_server_and_client_session(orch.server) as session:
        await session.initialize()
        result = await session.call_tool("energy.load_feedstock", {"quantity": 10})
    payload = result.structuredContent or json.loads(result.content[0].text)
    assert payload["status"] == "pending_approval"
    assert len(orch.world.pending_approvals()) == 1


async def test_read_resource_over_protocol(orch):
    async with create_connected_server_and_client_session(orch.server) as session:
        await session.initialize()
        res = await session.read_resource("facility://status")
    body = json.loads(res.contents[0].text)
    assert body["mode"] == "normal"
    assert "climate" in body["agents"]


async def test_schema_validation_rejects_bad_args(orch):
    async with create_connected_server_and_client_session(orch.server) as session:
        await session.initialize()
        # missing required 'level' — gateway validates against the aggregated schema
        result = await session.call_tool("climate.set_led_intensity", {"zone": "wheel-1-tier-1"})
    assert result.isError is True

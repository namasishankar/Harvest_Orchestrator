"""Test the operator dashboard against the gateway over a real MCP session."""

from __future__ import annotations

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from dashboard.app import handle_command, render_snapshot, snapshot
from dashboard.client import GatewayClient
from orchestrator.gateway import build_inprocess_orchestrator


@pytest.fixture
async def orch(world):
    return await build_inprocess_orchestrator(world)


async def test_snapshot_renders(orch):
    async with create_connected_server_and_client_session(orch.server) as session:
        await session.initialize()
        text = await snapshot(GatewayClient(session))
    assert "HARVEST ORCHESTRATOR" in text
    assert "NORMAL" in text
    assert "Approval queue" in text


async def test_operator_approves_via_dashboard(orch):
    # a held material action lands in the queue, operator approves it, it executes
    await orch.dispatch("energy.load_feedstock", {"quantity": 25})
    before = orch.world.get("energy")["digester"]["feedstock_level"]
    async with create_connected_server_and_client_session(orch.server) as session:
        await session.initialize()
        client = GatewayClient(session)
        pending = await client.approvals()
        assert len(pending) == 1
        msg = await handle_command(client, f"approve {pending[0]['id']}")
    assert "executed=True" in msg
    assert orch.world.get("energy")["digester"]["feedstock_level"] == before + 25


async def test_operator_rejects_via_dashboard(orch):
    await orch.dispatch("energy.load_feedstock", {"quantity": 25})
    before = orch.world.get("energy")["digester"]["feedstock_level"]
    async with create_connected_server_and_client_session(orch.server) as session:
        await session.initialize()
        client = GatewayClient(session)
        pending = await client.approvals()
        msg = await handle_command(client, f"reject {pending[0]['id']} not_now")
    assert "rejected" in msg
    assert orch.world.get("energy")["digester"]["feedstock_level"] == before


async def test_operator_sets_mode_and_kill_switch(orch):
    async with create_connected_server_and_client_session(orch.server) as session:
        await session.initialize()
        client = GatewayClient(session)
        assert "maintenance" in await handle_command(client, "mode maintenance")
        assert orch.world.get("facility")["mode"] == "maintenance"
        stop_msg = await handle_command(client, "stop")
    assert "EMERGENCY STOP" in stop_msg
    assert orch.world.get("facility")["mode"] == "emergency"


async def test_pause_resume_via_dashboard(orch):
    async with create_connected_server_and_client_session(orch.server) as session:
        await session.initialize()
        client = GatewayClient(session)
        await handle_command(client, "pause climate")
        assert orch.world.get("facility")["paused"].get("climate") is True
        await handle_command(client, "resume climate")
        assert orch.world.get("facility")["paused"].get("climate") is False


def test_render_snapshot_formats_queue():
    status = {"mode": "normal", "tick": 3, "paused": {}, "agents": ["climate", "energy"]}
    kpis = {"yield_kg": 1.5, "pending_approvals": 1}
    approvals = [{"id": 7, "action": "energy.load_feedstock",
                  "context": {"tool": "energy.load_feedstock", "reason": "needs approval"}}]
    text = render_snapshot(status, kpis, approvals, 31)
    assert "#7" in text and "energy.load_feedstock" in text
    assert "1 pending" in text


async def test_bad_command_is_graceful(orch):
    async with create_connected_server_and_client_session(orch.server) as session:
        await session.initialize()
        client = GatewayClient(session)
        assert "unknown command" in await handle_command(client, "frobnicate")
        assert "bad arguments" in await handle_command(client, "approve")

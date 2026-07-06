"""Bug-test the Energy & Resource MCP server (spec §4.6)."""

from __future__ import annotations

import pytest

from agents.energy_resource.server import build_server
from tests.helpers import call_json, read_json


@pytest.fixture
def srv(world):
    return build_server(world)


async def test_load_feedstock_happy(srv, world):
    mcp, w = srv
    before = w.get("energy")["digester"]["feedstock_level"]
    out = await call_json(mcp, "load_feedstock", {"quantity": 10.0})
    assert out["ok"] is True
    after = w.get("energy")["digester"]["feedstock_level"]
    assert after == before + 10.0
    assert w.get("energy")["digester"]["running"] is True


async def test_load_feedstock_caps_at_100(srv, world):
    mcp, w = srv
    out = await call_json(mcp, "load_feedstock", {"quantity": 100.0})
    assert out["ok"] is True
    assert out["feedstock_level"] == 100.0
    assert w.get("energy")["digester"]["feedstock_level"] == 100.0


async def test_load_feedstock_invalid_reject(srv, world):
    mcp, w = srv
    out = await call_json(mcp, "load_feedstock", {"quantity": 150.0})
    assert out["ok"] is False
    assert out["rejected"] is True


async def test_route_power_glasshouse(srv, world):
    mcp, w = srv
    out = await call_json(mcp, "route_power", {"destination": "glasshouse", "kw": 90.0})
    assert out["ok"] is True and out["destination"] == "glasshouse"
    assert w.get("energy")["power_flows"]["glasshouse_kw"] == 90.0


async def test_route_power_grid(srv, world):
    mcp, w = srv
    out = await call_json(mcp, "route_power", {"destination": "grid", "kw": 25.0})
    assert out["ok"] is True and out["destination"] == "grid"
    assert w.get("energy")["power_flows"]["grid_export_kw"] == 25.0


async def test_route_power_invalid_destination_reject(srv, world):
    mcp, w = srv
    out = await call_json(mcp, "route_power", {"destination": "moon", "kw": 10.0})
    assert out["ok"] is False and out["rejected"] is True


async def test_digestate_insufficient_reject(srv, world):
    mcp, w = srv
    storage = w.get("energy")["digestate_storage"]
    out = await call_json(
        mcp, "schedule_digestate_application", {"field_id": "F1", "volume": storage + 5.0}
    )
    assert out["ok"] is False
    assert w.get("energy")["digestate_storage"] == storage  # unchanged


async def test_digestate_happy_reduces_storage(srv, world):
    mcp, w = srv
    storage = w.get("energy")["digestate_storage"]
    out = await call_json(
        mcp, "schedule_digestate_application", {"field_id": "F1", "volume": 5.0}
    )
    assert out["ok"] is True and out["field_id"] == "F1"
    assert out["remaining_storage"] == storage - 5.0
    assert w.get("energy")["digestate_storage"] == storage - 5.0


async def test_emergency_stop(srv, world):
    mcp, w = srv
    out = await call_json(mcp, "emergency_stop")
    assert out["ok"] is True and out["stopped"] is True
    dig = w.get("energy")["digester"]
    assert dig["running"] is False
    assert dig["gas_output_rate"] == 0.0


async def test_read_digester_status(srv, world):
    mcp, w = srv
    body = await read_json(mcp, "energy://digester-status")
    assert "feedstock_level" in body
    assert "self_sufficiency_pct" in body

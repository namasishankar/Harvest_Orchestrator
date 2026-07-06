"""Bug-test the Pest & Disease agent MCP server (spec §4.4)."""

from __future__ import annotations

import pytest

from agents.pest_disease.server import build_server
from sim.twin import ZONES, UV_WEEKLY_CAP
from tests.helpers import call_json, read_json


@pytest.fixture
def srv(world):
    return build_server(world)


async def test_dispatch_uv_happy(srv, world):
    mcp, w = srv
    zone = ZONES[0]
    before = w.get("pest")["zones"][zone]["mold_risk"]
    out = await call_json(mcp, "dispatch_uv_robot", {"route": zone, "dose": 10.0})
    assert out["ok"] is True
    assert out["weekly_dose"] == 10.0
    p = w.get("pest")
    assert p["uv_dose_week"][zone] == 10.0
    assert p["zones"][zone]["mold_risk"] < before


async def test_dispatch_uv_cap_breach(srv, world):
    mcp, w = srv
    zone = ZONES[0]
    w.update("pest", lambda p: p["uv_dose_week"].update({zone: UV_WEEKLY_CAP - 5.0}) or p)
    out = await call_json(mcp, "dispatch_uv_robot", {"route": zone, "dose": 10.0})
    assert out["ok"] is False
    assert out["rejected"] is True
    # no mutation on reject
    assert w.get("pest")["uv_dose_week"][zone] == UV_WEEKLY_CAP - 5.0


async def test_dispatch_uv_invalid_zone(srv, world):
    mcp, w = srv
    out = await call_json(mcp, "dispatch_uv_robot", {"route": "nope", "dose": 5.0})
    assert out["ok"] is False
    assert out["rejected"] is True


async def test_release_beneficials(srv, world):
    mcp, w = srv
    zone = ZONES[1]
    before_pest = w.get("pest")["zones"][zone]["pest_count"]
    out = await call_json(
        mcp, "release_beneficials", {"species_id": "ladybug", "zone": zone, "count": 500}
    )
    assert out["ok"] is True
    p = w.get("pest")
    assert p["beneficials_released"][zone] == 500
    assert p["zones"][zone]["pest_count"] == max(0, before_pest - 5)


async def test_flag_outbreak_escalates(srv, world):
    mcp, w = srv
    zone = ZONES[2]
    out = await call_json(mcp, "flag_outbreak", {"zone": zone, "severity": 0.9})
    assert out["ok"] is True
    assert out["escalated"] is True
    assert w.get("pest")["zones"][zone]["outbreak_severity"] == 0.9
    assert len(w.pending_approvals()) == 1


async def test_flag_outbreak_low_severity(srv, world):
    mcp, w = srv
    zone = ZONES[3]
    out = await call_json(mcp, "flag_outbreak", {"zone": zone, "severity": 0.2})
    assert out["ok"] is True
    assert out["escalated"] is False
    assert len(w.pending_approvals()) == 0


async def test_emergency_stop(srv, world):
    mcp, w = srv
    out = await call_json(mcp, "emergency_stop", {})
    assert out["ok"] is True
    assert out["stopped"] is True
    assert w.get("pest")["stopped"] is True


async def test_outbreak_map_resource(srv, world):
    mcp, w = srv
    zone = ZONES[0]
    await call_json(mcp, "flag_outbreak", {"zone": zone, "severity": 0.5})
    body = await read_json(mcp, "pest://outbreak-map")
    assert set(body.keys()) == set(ZONES)
    assert body[zone] == 0.5

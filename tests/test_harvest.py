"""Bug-test the Harvest & Vision MCP server (spec §4.5)."""
from __future__ import annotations

import pytest

from agents.harvest_vision.server import RIPE_THRESHOLD, build_server, ripeness_confidence
from tests.helpers import call_json, read_json


def _find_coord(want_ripe: bool) -> str:
    for i in range(200):
        c = f"wheel-1-tier-1:{i},0"
        conf = ripeness_confidence(c)
        if want_ripe and conf >= RIPE_THRESHOLD:
            return c
        if not want_ripe and conf < RIPE_THRESHOLD:
            return c
    raise AssertionError("no matching coordinate found")


RIPE = _find_coord(True)
UNRIPE = _find_coord(False)


@pytest.fixture
def srv(world):
    mcp, _ = build_server(world)
    return mcp


async def test_pick_happy(srv, world):
    world.update("harvest", lambda h: h["ripe_fruit"].update({"wheel-1-tier-1": 3}) or h)
    res = await call_json(srv, "pick_fruit", {"arm_id": "arm-1", "coordinates": RIPE})
    assert res["ok"] and res["picked"] is True
    assert res["grade"] == "A" and res["zone"] == "wheel-1-tier-1"
    assert world.get("harvest")["ripe_fruit"]["wheel-1-tier-1"] == 2
    assert world.get("harvest")["daily_totals"]["count"] == 1


async def test_pick_low_confidence(srv, world):
    res = await call_json(srv, "pick_fruit", {"arm_id": "arm-2", "coordinates": UNRIPE})
    assert res["ok"] and res["picked"] is False
    assert res["flagged_for_secondary"] is True
    assert res["confidence"] < RIPE_THRESHOLD


async def test_pick_invalid_arm(srv):
    res = await call_json(srv, "pick_fruit", {"arm_id": "arm-99", "coordinates": RIPE})
    assert res["rejected"] is True and res["ok"] is False


async def test_pick_unknown_zone(srv):
    res = await call_json(srv, "pick_fruit", {"arm_id": "arm-1", "coordinates": "no-such-zone:1,0"})
    assert res["rejected"] is True
    assert "unknown zone" in res["error"]


async def test_route_arm_happy_and_collision(srv):
    ok = await call_json(srv, "route_arm", {"arm_id": "arm-1", "path": "lane-7"})
    assert ok["ok"] and ok["status"] == "moving"
    clash = await call_json(srv, "route_arm", {"arm_id": "arm-2", "path": "lane-7"})
    assert clash["rejected"] is True
    assert "collision" in clash["error"]


async def test_log_harvest_updates_totals_and_yield(srv, world):
    res = await call_json(srv, "log_harvest", {"zone": "wheel-1-tier-1", "count": 4, "grade": "A"})
    assert res["ok"]
    totals = world.get("harvest")["daily_totals"]
    assert totals["grade_a"] == 4 and totals["count"] == 4
    assert world.get("facility")["kpis"]["yield_kg"] == pytest.approx(4 * 0.025)


async def test_log_harvest_rejected_grade_not_counted(srv, world):
    await call_json(srv, "log_harvest", {"zone": "wheel-1-tier-1", "count": 5, "grade": "rejected"})
    totals = world.get("harvest")["daily_totals"]
    assert totals["rejected"] == 5 and totals["count"] == 0


async def test_emergency_stop_idles_arms(srv, world):
    res = await call_json(srv, "emergency_stop", {})
    assert res["ok"] and res["stopped"] is True
    arms = world.get("harvest")["arms"]
    assert all(a["status"] == "idle" and a["position"] is None for a in arms.values())
    assert world.get("harvest")["stopped"] is True


async def test_daily_totals_resource(srv):
    body = await read_json(srv, "harvest://daily-totals")
    assert set(body.keys()) == {"count", "grade_a", "grade_b", "rejected"}

import pytest

from tests.helpers import call_json, read_json
from agents.irrigation.server import build_server
from sim.twin import ZONES


@pytest.fixture
def srv(world):
    return build_server(world)


async def test_dispense_water_happy(srv):
    mcp, w = srv
    zone = ZONES[0]
    before = w.get("irrigation")["zones"][zone]["moisture_pct"]
    out = await call_json(mcp, "dispense_water", {"zone": zone, "volume_liters": 10})
    assert out["ok"] is True
    irr = w.get("irrigation")
    assert irr["zones"][zone]["moisture_pct"] == before + 10
    assert irr["water_used_today_liters"] == 10


async def test_dispense_water_budget_breach(srv):
    mcp, w = srv
    zone = ZONES[0]
    budget = w.get("irrigation")["water_budget_liters"]

    def near_budget(irr):
        irr["water_used_today_liters"] = budget - 5
        return irr

    w.update("irrigation", near_budget)
    out = await call_json(mcp, "dispense_water", {"zone": zone, "volume_liters": 10})
    assert out["ok"] is False
    assert out["rejected"] is True
    # state unchanged
    assert w.get("irrigation")["water_used_today_liters"] == budget - 5


async def test_dispense_water_leak_hardstop(srv):
    mcp, w = srv
    zone = ZONES[0]

    def set_leak(irr):
        irr["leak_detected"] = True
        return irr

    w.update("irrigation", set_leak)
    out = await call_json(mcp, "dispense_water", {"zone": zone, "volume_liters": 5})
    assert out["ok"] is False
    assert "leak" in out["error"]
    # no water dispensed
    assert w.get("irrigation")["water_used_today_liters"] == 0


async def test_dispense_water_invalid_zone(srv):
    mcp, _ = srv
    out = await call_json(mcp, "dispense_water", {"zone": "nope", "volume_liters": 5})
    assert out["ok"] is False
    assert out["rejected"] is True


async def test_dispense_water_out_of_range(srv):
    mcp, _ = srv
    out = await call_json(mcp, "dispense_water", {"zone": ZONES[0], "volume_liters": 100})
    assert out["ok"] is False
    assert out["rejected"] is True


async def test_dose_nutrients_changes_ec(srv):
    mcp, w = srv
    zone = ZONES[0]
    before = w.get("irrigation")["zones"][zone]["ec"]
    out = await call_json(
        mcp, "dose_nutrients", {"zone": zone, "mix_id": "A", "quantity": 5}
    )
    assert out["ok"] is True
    assert out["ec"] == round(before + 0.5, 3)


async def test_open_drain(srv):
    mcp, w = srv
    zone = ZONES[0]
    out = await call_json(mcp, "open_drain", {"zone": zone})
    assert out["ok"] is True
    assert w.get("irrigation")["zones"][zone]["drainage_open"] is True


async def test_emergency_stop_closes_drains(srv):
    mcp, w = srv
    # open a drain first
    await call_json(mcp, "open_drain", {"zone": ZONES[0]})
    out = await call_json(mcp, "emergency_stop", {})
    assert out == {"ok": True, "stopped": True}
    irr = w.get("irrigation")
    assert all(z["drainage_open"] is False for z in irr["zones"].values())
    assert irr["stopped"] is True


async def test_tank_levels_resource(srv):
    mcp, _ = srv
    body = await read_json(mcp, "irrigation://tank-levels")
    assert "tanks" in body
    assert body["water_budget_liters"] == 800.0

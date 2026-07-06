import pytest
from tests.helpers import call_json, read_json
from agents.climate_rotation.server import build_server


@pytest.fixture
def srv(world):
    return build_server(world)


async def test_set_rotation_speed(srv):
    mcp, w = srv
    out = await call_json(mcp, "set_rotation_speed", {"wheel_id": "wheel-1", "rpm": 2.5})
    assert out["ok"] is True
    assert w.get("climate")["wheels"]["wheel-1"]["rpm"] == 2.5


async def test_set_led(srv):
    mcp, w = srv
    out = await call_json(mcp, "set_led_intensity", {"zone": "wheel-1-tier-1", "level": 80})
    assert out["ok"] is True
    assert w.get("climate")["zones"]["wheel-1-tier-1"]["led_level"] == 80


async def test_adjust_vents(srv):
    mcp, w = srv
    out = await call_json(mcp, "adjust_vents", {"zone": "wheel-2-tier-1", "position": 55})
    assert out["ok"] is True
    assert w.get("climate")["zones"]["wheel-2-tier-1"]["vent_position"] == 55


async def test_invalid_wheel(srv):
    mcp, w = srv
    out = await call_json(mcp, "set_rotation_speed", {"wheel_id": "wheel-99", "rpm": 1.0})
    assert out["ok"] is False


async def test_rpm_out_of_range(srv):
    mcp, w = srv
    out = await call_json(mcp, "set_rotation_speed", {"wheel_id": "wheel-1", "rpm": 9.0})
    assert out["ok"] is False


async def test_invalid_zone(srv):
    mcp, w = srv
    out = await call_json(mcp, "set_led_intensity", {"zone": "no-such-zone", "level": 50})
    assert out["ok"] is False


async def test_level_out_of_range(srv):
    mcp, w = srv
    out = await call_json(mcp, "set_led_intensity", {"zone": "wheel-1-tier-1", "level": 150})
    assert out["ok"] is False


async def test_emergency_stop(srv):
    mcp, w = srv
    out = await call_json(mcp, "emergency_stop", {})
    assert out["ok"] is True
    climate = w.get("climate")
    assert climate["stopped"] is True
    for wh in climate["wheels"].values():
        assert wh["rpm"] == 0
    for z in climate["zones"].values():
        assert z["led_level"] == 0
        assert z["vent_position"] == 100


async def test_read_sensors_resource(srv):
    mcp, w = srv
    out = await read_json(mcp, "climate://sensors/wheel-1-tier-1")
    assert out["zone"] == "wheel-1-tier-1"
    assert "temp_c" in out

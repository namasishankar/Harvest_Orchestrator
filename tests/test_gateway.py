"""Bug-test the Orchestrator gateway: aggregation, safety-gating, approvals."""

from __future__ import annotations

import json

import pytest

from orchestrator.gateway import build_inprocess_orchestrator


def _parse(result) -> dict:
    if result.structuredContent is not None:
        return result.structuredContent
    for c in result.content:
        text = getattr(c, "text", None)
        if text is not None:
            return json.loads(text)
    return {}


@pytest.fixture
async def orch(world):
    return await build_inprocess_orchestrator(world)


async def test_aggregates_namespaced_tools(orch):
    names = {t.name for t in orch._tools}
    # downstream tools are namespaced by prefix
    assert "climate.set_led_intensity" in names
    assert "irrigation.dispense_water" in names
    assert "energy.load_feedstock" in names
    assert "analytics.generate_forecast_report" in names
    # native orchestrator tools present
    assert "orchestrator.set_facility_mode" in names
    assert "orchestrator.emergency_stop_all" in names
    # every downstream tool carries a risk tier
    for t in orch._tools:
        assert (t.meta or {}).get("risk") in {"routine", "material"}


async def test_routine_call_forwarded(orch):
    out = _parse(await orch.dispatch("climate.set_led_intensity", {"zone": "wheel-1-tier-1", "level": 75}))
    assert out["ok"] is True
    assert orch.world.get("climate")["zones"]["wheel-1-tier-1"]["led_level"] == 75
    # audited as allowed by the gateway
    assert any(a["tool"] == "climate.set_led_intensity" and a["decision"] == "allow"
               for a in orch.world.read_audit())


async def test_material_call_held_for_approval(orch):
    before = orch.world.get("energy")["digester"]["feedstock_level"]
    out = _parse(await orch.dispatch("energy.load_feedstock", {"quantity": 20}))
    assert out["status"] == "pending_approval"
    aid = out["approval_id"]
    # action NOT executed yet
    assert orch.world.get("energy")["digester"]["feedstock_level"] == before
    assert any(a["id"] == aid for a in orch.world.pending_approvals())


async def test_approval_then_execute(orch):
    before = orch.world.get("energy")["digester"]["feedstock_level"]
    held = _parse(await orch.dispatch("energy.load_feedstock", {"quantity": 20}))
    aid = held["approval_id"]
    res = _parse(await orch.dispatch("orchestrator.resolve_approval", {"approval_id": aid, "decision": "approved"}))
    assert res["executed"] is True
    assert orch.world.get("energy")["digester"]["feedstock_level"] == before + 20
    assert not orch.world.pending_approvals()


async def test_approval_rejected_not_executed(orch):
    before = orch.world.get("energy")["digester"]["feedstock_level"]
    held = _parse(await orch.dispatch("energy.load_feedstock", {"quantity": 20}))
    aid = held["approval_id"]
    res = _parse(await orch.dispatch("orchestrator.resolve_approval", {"approval_id": aid, "decision": "rejected"}))
    assert res["executed"] is False
    assert orch.world.get("energy")["digester"]["feedstock_level"] == before


async def test_emergency_mode_blocks_routine(orch):
    await orch.dispatch("orchestrator.set_facility_mode", {"mode": "emergency"})
    out = _parse(await orch.dispatch("climate.set_led_intensity", {"zone": "wheel-1-tier-1", "level": 50}))
    assert out["ok"] is False and out.get("rejected") is True


async def test_emergency_stop_all(orch):
    res = _parse(await orch.dispatch("orchestrator.emergency_stop_all", {}))
    assert res["ok"] is True
    assert orch.world.get("facility")["mode"] == "emergency"
    # actuator agents were stopped; analytics (no emergency_stop) is not listed
    assert "climate" in res["stopped"] and "analytics" not in res["stopped"]
    assert orch.world.get("climate").get("stopped") is True


async def test_pause_blocks_agent(orch):
    await orch.dispatch("orchestrator.pause_agent", {"agent_id": "climate"})
    out = _parse(await orch.dispatch("climate.set_rotation_speed", {"wheel_id": "wheel-1", "rpm": 2}))
    assert out["ok"] is False and "paused" in out["error"]
    # resume restores
    await orch.dispatch("orchestrator.resume_agent", {"agent_id": "climate"})
    ok = _parse(await orch.dispatch("climate.set_rotation_speed", {"wheel_id": "wheel-1", "rpm": 2}))
    assert ok["ok"] is True


async def test_maintenance_mode_requires_approval(orch):
    await orch.dispatch("orchestrator.set_facility_mode", {"mode": "maintenance"})
    out = _parse(await orch.dispatch("irrigation.dispense_water", {"zone": "wheel-1-tier-1", "volume_liters": 5}))
    assert out["status"] == "pending_approval"


async def test_facility_resources(orch):
    status = json.loads(await orch.read_resource("facility://status"))
    assert status["mode"] == "normal"
    kpis = json.loads(await orch.read_resource("facility://kpis"))
    assert "pending_approvals" in kpis
    queue = json.loads(await orch.read_resource("facility://approval-queue"))
    assert "pending" in queue


async def test_proxy_downstream_resource(orch):
    body = json.loads(await orch.read_resource("climate://sensors/wheel-1-tier-1"))
    assert body["zone"] == "wheel-1-tier-1"


async def test_unknown_tool_errors(orch):
    out = _parse(await orch.dispatch("climate.does_not_exist", {}))
    assert out["ok"] is False


async def test_server_side_hard_limit_via_gateway(orch):
    # water budget is enforced server-side even when the gateway allows the call
    orch.world.update("irrigation", lambda i: i.update({"water_used_today_liters": 799.0}) or i)
    out = _parse(await orch.dispatch("irrigation.dispense_water", {"zone": "wheel-1-tier-1", "volume_liters": 5}))
    assert out["ok"] is False and out.get("rejected") is True

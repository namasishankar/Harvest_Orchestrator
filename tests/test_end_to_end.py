"""End-to-end scenario: an autonomous grow cycle through the Orchestrator.

Exercises the whole system as one story — sensing simulated state, acting across
all six agents via the gateway, a routine-vs-material safety split with a human
approval, cross-agent analytics, and the emergency kill switch — mirroring the
control loop described in spec §3 and §10.
"""

from __future__ import annotations

import json

import pytest

from agents.harvest_vision.server import ripeness_confidence
from orchestrator.gateway import build_inprocess_orchestrator
from sim.twin import GlasshouseTwin


def _p(result) -> dict:
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)


def _ripe_coords(zone: str) -> str:
    """Find a coordinate string in `zone` the classifier rates ripe (>=0.7)."""
    for i in range(500):
        c = f"{zone}:{i},0"
        if ripeness_confidence(c) >= 0.7:
            return c
    raise AssertionError("no ripe coordinate found")


@pytest.fixture
async def orch(world):
    return await build_inprocess_orchestrator(world)


async def test_autonomous_grow_cycle(orch):
    w = orch.world
    twin = GlasshouseTwin(w)
    zone = "wheel-1-tier-1"

    # 1. Environment evolves over time.
    for _ in range(8):
        twin.step()
    assert sum(w.get("harvest")["ripe_fruit"].values()) > 0  # fruit has ripened

    # 2. Climate control (routine, autonomous): ventilate + light.
    assert _p(await orch.dispatch("climate.adjust_vents", {"zone": zone, "position": 60}))["ok"]
    assert _p(await orch.dispatch("climate.set_led_intensity", {"zone": zone, "level": 85}))["ok"]
    assert w.get("climate")["zones"][zone]["vent_position"] == 60

    # 3. Irrigation (routine): rehydrate the low-moisture zone.
    before_moist = w.get("irrigation")["zones"][zone]["moisture_pct"]
    assert _p(await orch.dispatch("irrigation.dispense_water", {"zone": zone, "volume_liters": 10}))["ok"]
    assert w.get("irrigation")["zones"][zone]["moisture_pct"] > before_moist

    # 4. Pest control (routine): UV patrol within the weekly cap.
    assert _p(await orch.dispatch("pest.dispatch_uv_robot", {"route": zone, "dose": 20}))["ok"]
    assert w.get("pest")["uv_dose_week"][zone] == 20

    # 5. Harvest (routine, quality-gated): pick a ripe fruit + log it.
    pick = _p(await orch.dispatch("harvest.pick_fruit", {"arm_id": "arm-1", "coordinates": _ripe_coords(zone)}))
    assert pick["ok"] and pick["picked"] is True
    assert _p(await orch.dispatch("harvest.log_harvest", {"zone": zone, "count": 12, "grade": "A"}))["ok"]
    assert w.get("facility")["kpis"]["yield_kg"] > 0  # yield KPI moved

    # 6. Energy (material): feedstock load is held for human approval, then approved.
    held = _p(await orch.dispatch("energy.load_feedstock", {"quantity": 30}))
    assert held["status"] == "pending_approval"
    feed_before = w.get("energy")["digester"]["feedstock_level"]
    approved = _p(await orch.dispatch(
        "orchestrator.resolve_approval", {"approval_id": held["approval_id"], "decision": "approved"}
    ))
    assert approved["executed"] is True
    assert w.get("energy")["digester"]["feedstock_level"] == feed_before + 30

    # 7. Analytics (cross-cutting): forecast reflects the accrued state.
    report = _p(await orch.dispatch("analytics.generate_forecast_report", {}))
    assert report["ok"] and report["current_ripe_fruit"] >= 0
    assert w.get("analytics")["forecast"] is not None

    # 8. Audit trail spans multiple agents + the gateway (spec §5.6, §7).
    tools_seen = {a["tool"] for a in w.read_audit(limit=200)}
    assert {"climate.adjust_vents", "irrigation.dispense_water", "harvest.pick_fruit",
            "energy.load_feedstock"} <= tools_seen

    # 9. Emergency: kill switch stops actuators and blocks further routine actuation.
    stop = _p(await orch.dispatch("orchestrator.emergency_stop_all", {}))
    assert w.get("facility")["mode"] == "emergency"
    assert "climate" in stop["stopped"]
    blocked = _p(await orch.dispatch("climate.set_led_intensity", {"zone": zone, "level": 10}))
    assert blocked["ok"] is False and blocked.get("rejected") is True

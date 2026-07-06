"""Phase 4: autonomous control loop with exception-based human oversight."""

from __future__ import annotations

import pytest

from orchestrator.autonomy import REPORT_EVERY, AutonomousController, inprocess_invoker
from orchestrator.gateway import build_inprocess_orchestrator


@pytest.fixture
async def controller(world):
    orch = await build_inprocess_orchestrator(world)
    return AutonomousController(world, inprocess_invoker(orch))


async def test_routine_actions_run_without_humans(controller):
    w = controller.world
    z = "wheel-1-tier-1"
    w.update("climate", lambda c: c["zones"][z].__setitem__("humidity_pct", 90) or c)
    w.update("irrigation", lambda i: i["zones"][z].__setitem__("moisture_pct", 30) or i)

    summary = await controller.tick()

    assert "climate.adjust_vents" in summary["actions"]
    assert "irrigation.dispense_water" in summary["actions"]
    assert w.get("irrigation")["zones"][z]["moisture_pct"] > 30  # rehydrated
    assert not w.pending_approvals()  # routine autonomy needed no human


async def test_material_action_escalates_and_is_not_executed(controller):
    w = controller.world
    w.update("energy", lambda e: e["digester"].__setitem__("feedstock_level", 10) or e)
    before = w.get("energy")["digester"]["feedstock_level"]

    summary = await controller.tick()

    assert any(x["tool"] == "energy.load_feedstock" for x in summary["exceptions"])
    assert controller.stats["exceptions"] >= 1
    assert w.get("energy")["digester"]["feedstock_level"] == before  # held, not actuated
    assert len(w.pending_approvals()) == 1  # surfaced to a human


async def test_controller_never_approves_its_own_exceptions(controller):
    w = controller.world
    w.update("energy", lambda e: e["digester"].__setitem__("feedstock_level", 5) or e)
    await controller.tick()
    pending_after_first = len(w.pending_approvals())
    # further autonomous ticks must not resolve the escalation — that's a human's job
    await controller.tick()
    await controller.tick()
    assert len(w.pending_approvals()) >= pending_after_first >= 1


async def test_energy_anomaly_is_flagged(controller):
    w = controller.world
    w.update("energy", lambda e: e.__setitem__("self_sufficiency_pct", 40.0) or e)

    summary = await controller.tick()

    assert "energy_self_sufficiency_pct" in summary["anomalies"]
    assert controller.stats["anomalies"] >= 1
    assert w.get("analytics")["anomalies"]  # analytics agent recorded it


async def test_run_harvests_and_regulates_over_time(controller):
    result = await controller.run(ticks=10)
    assert result["stats"]["actions"] > 0
    assert result["stats"]["harvested"] > 0  # fruit ripened and was picked autonomously
    # humidity stays controlled: no zone is left wildly humid after ventilation
    hums = [z["humidity_pct"] for z in controller.world.get("climate")["zones"].values()]
    assert max(hums) <= 95.0


async def test_periodic_analytics_report(controller):
    await controller.run(ticks=REPORT_EVERY)
    assert controller.stats["reports"] >= 1
    assert controller.world.get("analytics")["forecast"] is not None

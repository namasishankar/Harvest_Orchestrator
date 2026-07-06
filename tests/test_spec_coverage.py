"""Coverage tests for spec details added in the line-by-line audit pass:
explainability (§7), escalation triggers (§4.1), and expanded KPIs (§9).
"""

from __future__ import annotations

import json

import pytest

from orchestrator.gateway import REJECT_ESCALATION_THRESHOLD, build_inprocess_orchestrator


def _p(result) -> dict:
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)


@pytest.fixture
async def orch(world):
    return await build_inprocess_orchestrator(world)


# -- §7 explainability --------------------------------------------------------
async def test_analytics_explain_summarizes_decisions(orch):
    await orch.dispatch("climate.set_led_intensity", {"zone": "wheel-1-tier-1", "level": 70})
    await orch.dispatch("energy.load_feedstock", {"quantity": 20})  # material -> held
    out = _p(await orch.dispatch("analytics.explain", {"query": ""}))
    assert out["ok"] is True
    assert out["considered"] > 0
    text = out["explanation"].lower()
    assert "set_led_intensity" in text
    assert "approval" in text  # the held feedstock load is explained


async def test_analytics_explain_filters_by_query(orch):
    await orch.dispatch("climate.set_led_intensity", {"zone": "wheel-1-tier-1", "level": 70})
    await orch.dispatch("irrigation.dispense_water", {"zone": "wheel-1-tier-1", "volume_liters": 5})
    out = _p(await orch.dispatch("analytics.explain", {"query": "irrigation"}))
    assert "irrigation" in out["explanation"].lower()
    assert "set_led_intensity" not in out["explanation"]


# -- §4.1 escalation: anomalous yield drop -----------------------------------
async def test_yield_drop_flagged(orch):
    w = orch.world
    # first forecast with ripe fruit present
    w.update("harvest", lambda h: h["ripe_fruit"].update({z: 10 for z in h["ripe_fruit"]}) or h)
    await orch.dispatch("analytics.generate_forecast_report", {})
    # fruit collapses -> next forecast should flag a yield drop
    w.update("harvest", lambda h: h["ripe_fruit"].update({z: 0 for z in h["ripe_fruit"]}) or h)
    out = _p(await orch.dispatch("analytics.generate_forecast_report", {}))
    assert out["yield_drop_flagged"] is True
    assert any(a["metric"] == "projected_daily_yield_kg" for a in w.get("analytics")["anomalies"])


# -- §4.1 escalation: repeated agent action rejection ------------------------
async def test_repeated_rejection_escalates(orch):
    await orch.dispatch("orchestrator.pause_agent", {"agent_id": "climate"})
    for _ in range(REJECT_ESCALATION_THRESHOLD):
        await orch.dispatch("climate.set_rotation_speed", {"wheel_id": "wheel-1", "rpm": 2})
    # an escalation was queued for operator review + an alert was broadcast
    assert any(a["action"] == "escalation.repeated_rejection" for a in orch.world.pending_approvals())
    alerts = orch.world.read_events(topic_prefix="orchestrator.alert")
    assert any("consecutive" in e["payload"]["message"] for e in alerts)


async def test_success_resets_rejection_streak(orch):
    # two rejections then a success must not escalate
    await orch.dispatch("orchestrator.pause_agent", {"agent_id": "climate"})
    await orch.dispatch("climate.set_led_intensity", {"zone": "wheel-1-tier-1", "level": 50})
    await orch.dispatch("climate.set_led_intensity", {"zone": "wheel-1-tier-1", "level": 50})
    await orch.dispatch("orchestrator.resume_agent", {"agent_id": "climate"})
    await orch.dispatch("climate.set_led_intensity", {"zone": "wheel-1-tier-1", "level": 50})  # success
    assert not any(a["action"] == "escalation.repeated_rejection" for a in orch.world.pending_approvals())


# -- §9 expanded KPIs ---------------------------------------------------------
async def test_kpis_cover_spec_metrics(orch):
    await orch.dispatch("irrigation.dispense_water", {"zone": "wheel-1-tier-1", "volume_liters": 10})
    await orch.dispatch("harvest.log_harvest", {"zone": "wheel-1-tier-1", "count": 8, "grade": "A"})
    kpis = json.loads(await orch.read_resource("facility://kpis"))
    for key in ["water_used_liters", "water_per_kg_fruit", "energy_self_sufficiency_pct",
                "pesticide_usage", "harvest_damage_rate", "control_plane_calls",
                "control_plane_rejection_rate", "human_interventions", "pending_approvals"]:
        assert key in kpis
    assert kpis["water_used_liters"] >= 10
    assert kpis["pesticide_usage"] == 0.0  # target zero (spec §9)
    assert kpis["control_plane_calls"] > 0


async def test_human_intervention_counted(orch):
    held = _p(await orch.dispatch("energy.load_feedstock", {"quantity": 15}))
    await orch.dispatch("orchestrator.resolve_approval",
                        {"approval_id": held["approval_id"], "decision": "approved"})
    kpis = json.loads(await orch.read_resource("facility://kpis"))
    assert kpis["human_interventions"] == 1

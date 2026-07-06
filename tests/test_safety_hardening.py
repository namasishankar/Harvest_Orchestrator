"""Regression tests for safety-hardening fixes found in adversarial review.

Covers: approval re-gating (no emergency/pause bypass), the atomic approval
claim (no double-execute), the latched agent-level emergency stop, atomic
hard-limit enforcement, pick_fruit not fabricating totals, and exact-segment
tool classification.
"""

from __future__ import annotations

import json

import pytest

from harvest_common.safety import ALLOW, APPROVAL, MATERIAL, REJECT, ROUTINE, evaluate_gate
from orchestrator.gateway import build_inprocess_orchestrator
from tests.helpers import call_json


def _p(result) -> dict:
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)


@pytest.fixture
async def orch(world):
    return await build_inprocess_orchestrator(world)


# -- #1: approval must not bypass emergency mode / pause ----------------------
async def test_approval_blocked_after_emergency_then_recovers(orch):
    held = _p(await orch.dispatch("energy.load_feedstock", {"quantity": 20}))
    aid = held["approval_id"]
    before = orch.world.get("energy")["digester"]["feedstock_level"]

    await orch.dispatch("orchestrator.emergency_stop_all", {})
    blocked = _p(await orch.dispatch("orchestrator.resolve_approval", {"approval_id": aid, "decision": "approved"}))
    assert blocked["executed"] is False and blocked["blocked"]
    assert orch.world.get("energy")["digester"]["feedstock_level"] == before  # NOT actuated
    assert any(a["id"] == aid for a in orch.world.pending_approvals())  # still pending

    # returning to normal clears stops; the same approval can now be executed
    await orch.dispatch("orchestrator.set_facility_mode", {"mode": "normal"})
    ok = _p(await orch.dispatch("orchestrator.resolve_approval", {"approval_id": aid, "decision": "approved"}))
    assert ok["executed"] is True
    assert orch.world.get("energy")["digester"]["feedstock_level"] == before + 20


async def test_approval_blocked_while_agent_paused(orch):
    held = _p(await orch.dispatch("energy.load_feedstock", {"quantity": 15}))
    aid = held["approval_id"]
    await orch.dispatch("orchestrator.pause_agent", {"agent_id": "energy"})
    blocked = _p(await orch.dispatch("orchestrator.resolve_approval", {"approval_id": aid, "decision": "approved"}))
    assert blocked["executed"] is False and "paused" in blocked["blocked"]


# -- #2: approval claimed atomically; double-resolve cannot double-execute ----
async def test_double_resolve_does_not_double_execute(orch):
    held = _p(await orch.dispatch("energy.load_feedstock", {"quantity": 10}))
    aid = held["approval_id"]
    before = orch.world.get("energy")["digester"]["feedstock_level"]
    first = _p(await orch.dispatch("orchestrator.resolve_approval", {"approval_id": aid, "decision": "approved"}))
    second = _p(await orch.dispatch("orchestrator.resolve_approval", {"approval_id": aid, "decision": "approved"}))
    assert first["executed"] is True
    assert second["ok"] is False  # already resolved
    assert orch.world.get("energy")["digester"]["feedstock_level"] == before + 10  # applied once


# -- #3: latched agent-level emergency stop is enforced at the gateway --------
async def test_agent_stop_latch_enforced_and_cleared(orch):
    await orch.dispatch("climate.emergency_stop", {})  # always allowed
    assert orch.world.get("climate")["stopped"] is True
    blocked = _p(await orch.dispatch("climate.set_led_intensity", {"zone": "wheel-1-tier-1", "level": 50}))
    assert blocked["ok"] is False and blocked.get("rejected") is True
    # resume clears the latch
    await orch.dispatch("orchestrator.resume_agent", {"agent_id": "climate"})
    assert orch.world.get("climate")["stopped"] is False
    ok = _p(await orch.dispatch("climate.set_led_intensity", {"zone": "wheel-1-tier-1", "level": 50}))
    assert ok["ok"] is True


# -- #4: hard limits enforced atomically, correct at the exact boundary -------
async def test_water_budget_boundary_and_breach(orch):
    w = orch.world
    budget = w.get("irrigation")["water_budget_liters"]
    w.update("irrigation", lambda i: i.update({"water_used_today_liters": budget - 5}) or i)
    # exactly at budget is allowed (never *exceed*)
    ok = _p(await orch.dispatch("irrigation.dispense_water", {"zone": "wheel-1-tier-1", "volume_liters": 5}))
    assert ok["ok"] is True
    # any further draw exceeds and is rejected
    over = _p(await orch.dispatch("irrigation.dispense_water", {"zone": "wheel-1-tier-1", "volume_liters": 1}))
    assert over["ok"] is False and over.get("rejected") is True


# -- #5: pick_fruit must not fabricate totals for an empty zone ---------------
async def test_pick_empty_zone_does_not_fabricate(world):
    from agents.harvest_vision.server import build_server, ripeness_confidence

    mcp, w = build_server(world)
    w.update("harvest", lambda h: h["ripe_fruit"].update({z: 0 for z in h["ripe_fruit"]}) or h)
    zone = "wheel-1-tier-1"
    coord = next(f"{zone}:{i},0" for i in range(500) if ripeness_confidence(f"{zone}:{i},0") >= 0.7)
    out = await call_json(mcp, "pick_fruit", {"arm_id": "arm-1", "coordinates": coord})
    assert out["picked"] is False
    assert w.get("harvest")["daily_totals"]["count"] == 0  # no phantom harvest


# -- #6: classification is by exact namespace segment, not substring ----------
def test_exact_segment_classification():
    # genuine emergency stop is force-allowed even in emergency mode
    assert evaluate_gate("climate.emergency_stop", MATERIAL, "emergency").decision == ALLOW
    # a look-alike suffix does NOT inherit kill-switch privileges
    assert evaluate_gate("climate.foo_emergency_stop", MATERIAL, "emergency").decision == REJECT
    # a look-alike prefix is not treated as orchestrator-native
    assert evaluate_gate("orchestratorX.do", ROUTINE, "emergency").decision == REJECT
    assert evaluate_gate("orchestrator.set_facility_mode", MATERIAL, "emergency").decision == ALLOW

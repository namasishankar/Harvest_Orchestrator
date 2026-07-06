"""Bug-test the Analytics & Yield Forecasting agent (spec §4.7)."""

from __future__ import annotations

import pytest

from agents.analytics.server import build_server
from sim.twin import GlasshouseTwin
from tests.helpers import call_json, read_json


@pytest.fixture
def srv(world):
    mcp, w = build_server(world)
    return mcp, w


async def test_generate_forecast_report_happy(srv):
    mcp, w = srv
    t = GlasshouseTwin(w)
    [t.step() for _ in range(6)]
    out = await call_json(mcp, "generate_forecast_report")
    assert out["ok"] is True
    assert out["current_ripe_fruit"] > 0
    assert out["projected_daily_yield_kg"] == round(out["current_ripe_fruit"] * 0.025, 3)
    stored = w.get("analytics")["forecast"]
    assert stored["current_ripe_fruit"] == out["current_ripe_fruit"]


async def test_forecast_resource_reflects_stored(srv):
    mcp, w = srv
    t = GlasshouseTwin(w)
    [t.step() for _ in range(6)]
    out = await call_json(mcp, "generate_forecast_report")
    res = await read_json(mcp, "analytics://forecast/latest")
    assert res["generated_ts"] == out["generated_ts"]
    assert res["current_ripe_fruit"] == out["current_ripe_fruit"]


async def test_flag_anomaly_appends(srv):
    mcp, w = srv
    r1 = await call_json(mcp, "flag_anomaly", {"metric": "temp_c", "zone": "wheel-1-tier-1", "deviation": 3.2})
    assert r1 == {"ok": True, "active_anomalies": 1}
    r2 = await call_json(mcp, "flag_anomaly", {"metric": "humidity_pct", "zone": "wheel-1-tier-2", "deviation": -5.0})
    assert r2["active_anomalies"] == 2
    res = await read_json(mcp, "analytics://anomalies/active")
    assert len(res["anomalies"]) == 2
    assert res["anomalies"][0]["metric"] == "temp_c"


async def test_flag_anomaly_empty_metric_rejected(srv):
    mcp, w = srv
    out = await call_json(mcp, "flag_anomaly", {"metric": "", "zone": "z", "deviation": 1.0})
    assert out["ok"] is False and out["rejected"] is True
    assert w.get("analytics")["anomalies"] == []


async def test_propose_experiment_appends(srv):
    mcp, w = srv
    r1 = await call_json(mcp, "propose_experiment", {"hypothesis": "higher CO2 boosts yield"})
    assert r1 == {"ok": True, "experiments": 1}
    r2 = await call_json(mcp, "propose_experiment", {"hypothesis": "cooler nights improve grade A"})
    assert r2["experiments"] == 2
    assert len(w.get("analytics")["experiments"]) == 2


async def test_propose_experiment_empty_rejected(srv):
    mcp, w = srv
    out = await call_json(mcp, "propose_experiment", {"hypothesis": ""})
    assert out["ok"] is False and out["rejected"] is True
    assert w.get("analytics")["experiments"] == []


async def test_analytics_domain_initialized(srv):
    mcp, w = srv
    a = w.get("analytics")
    assert a == {"forecast": None, "anomalies": [], "experiments": []}

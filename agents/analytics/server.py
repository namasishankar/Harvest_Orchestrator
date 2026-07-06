"""Analytics & Yield Forecasting Agent — MCP server (spec §4.7)."""
from __future__ import annotations

import json
import time
from collections import Counter
from statistics import mean

from mcp.server.fastmcp import FastMCP

from bus.bus import TelemetryBus
from harvest_common.runtime import record, reject
from sim.twin import ZONES, GlasshouseTwin
from sim.world import World

AGENT = "analytics"
YIELD_DROP_THRESHOLD = 0.05  # projected daily-yield drop (kg) that counts as anomalous


def build_server(world: World | None = None):
    if world is None:
        world = World()
    GlasshouseTwin(world).seed()
    if not world.get("analytics"):
        world.set("analytics", {"forecast": None, "anomalies": [], "experiments": []})
    bus = TelemetryBus(world)
    mcp = FastMCP("Analytics & Yield Forecasting")

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def generate_forecast_report() -> dict:
        """Aggregate cross-domain telemetry into a yield forecast report."""
        harvest = world.get("harvest")
        facility = world.get("facility")
        energy = world.get("energy")
        climate = world.get("climate")

        prev = world.get("analytics").get("forecast")
        current_ripe = sum(harvest["ripe_fruit"].values())
        report = {
            "ok": True,
            "current_ripe_fruit": current_ripe,
            "projected_daily_yield_kg": round(current_ripe * 0.025, 3),
            "cumulative_yield_kg": facility["kpis"]["yield_kg"],
            "avg_temp_c": round(mean(z["temp_c"] for z in climate["zones"].values()), 2),
            "energy_self_sufficiency_pct": energy["self_sufficiency_pct"],
            "generated_ts": time.time(),
        }
        # Escalation trigger: anomalous yield drop vs the previous forecast
        # (spec §4.1) — record it as an active anomaly.
        report["yield_drop_flagged"] = False
        if prev is not None:
            drop = prev.get("projected_daily_yield_kg", 0.0) - report["projected_daily_yield_kg"]
            if drop > YIELD_DROP_THRESHOLD:
                report["yield_drop_flagged"] = True
                anomaly = {"metric": "projected_daily_yield_kg", "zone": "facility",
                           "deviation": round(drop, 3), "ts": time.time()}
                world.update("analytics", lambda a: {**a, "anomalies": a["anomalies"] + [anomaly]})
        world.update("analytics", lambda a: {**a, "forecast": report})
        return record(world, AGENT, "generate_forecast_report", {}, report)

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def flag_anomaly(metric: str, zone: str, deviation: float) -> dict:
        """Record an observed anomaly for a metric in a zone."""
        args = {"metric": metric, "zone": zone, "deviation": deviation}
        if not metric:
            return reject(world, AGENT, "flag_anomaly", args, "metric must be non-empty")
        entry = {"metric": metric, "zone": zone, "deviation": deviation, "ts": time.time()}
        updated = world.update("analytics", lambda a: {**a, "anomalies": a["anomalies"] + [entry]})
        result = {"ok": True, "active_anomalies": len(updated["anomalies"])}
        return record(world, AGENT, "flag_anomaly", args, result)

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def propose_experiment(hypothesis: str) -> dict:
        """Log a hypothesis for a future controlled experiment."""
        args = {"hypothesis": hypothesis}
        if not hypothesis:
            return reject(world, AGENT, "propose_experiment", args, "hypothesis must be non-empty")
        entry = {"hypothesis": hypothesis, "ts": time.time()}
        updated = world.update("analytics", lambda a: {**a, "experiments": a["experiments"] + [entry]})
        result = {"ok": True, "experiments": len(updated["experiments"])}
        return record(world, AGENT, "propose_experiment", args, result)

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def explain(query: str = "") -> dict:
        """Answer "why did the system do X?" from the audit log in natural language.

        Summarizes recent control-plane decisions (spec §7 explainability), optionally
        filtered by a keyword in the query (an agent, tool, or zone name).
        """
        audit = world.read_audit(limit=100)
        q = (query or "").strip().lower()
        relevant = [
            a for a in audit
            if not q or q in a["tool"].lower() or q in json.dumps(a["args"]).lower()
        ]
        if not relevant:
            text = "No matching actions found in the recent audit log."
            return record(world, AGENT, "explain", {"query": query},
                          {"ok": True, "explanation": text, "considered": 0})

        taken = Counter(a["tool"] for a in relevant if a["decision"] in ("allow", "approved-executed"))
        held = [a for a in relevant if a["decision"] == "held"]
        rejected = [a for a in relevant if a["decision"] == "rejected"]

        parts = [f"Reviewed {len(relevant)} recent control-plane action(s)"]
        parts.append(f' matching "{query}".' if q else ".")
        if taken:
            top = ", ".join(f"{tool}×{n}" for tool, n in taken.most_common(6))
            parts.append(f" Actions carried out: {top}.")
        if held:
            reasons = {a["tool"]: a["result"].get("reason") or a["result"].get("held") for a in held}
            parts.append(" Held for human approval: "
                         + "; ".join(f"{t} ({r})" for t, r in reasons.items()) + ".")
        if rejected:
            reasons = {a["tool"]: a["result"].get("error") for a in rejected}
            parts.append(" Rejected by the safety envelope: "
                         + "; ".join(f"{t} ({r})" for t, r in reasons.items()) + ".")
        text = "".join(parts)
        return record(world, AGENT, "explain", {"query": query},
                      {"ok": True, "explanation": text, "considered": len(relevant)})

    @mcp.resource("analytics://forecast/latest")
    def forecast_latest() -> dict:
        return world.get("analytics").get("forecast") or {}

    @mcp.resource("analytics://anomalies/active")
    def anomalies_active() -> dict:
        return {"anomalies": world.get("analytics").get("anomalies", [])}

    return mcp, world


if __name__ == "__main__":
    server, _ = build_server()
    server.run()

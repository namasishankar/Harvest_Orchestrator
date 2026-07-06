"""Autonomous control loop — Phase 4: full autonomy with exception-based oversight.

This is the "MCP Client (LLM Agent / Orchestrator reasoning loop)" at the top of
the architecture diagram (spec §3, §10 Phase 4). It senses the simulated
facility, decides on corrective actions from each agent's objective function
(spec §4), and acts *through the Orchestrator gateway* so every action is
safety-gated and audited.

The autonomy is exception-based: routine actions (ventilation, irrigation, UV
patrol within cap, harvesting ripe fruit) run automatically because the gateway
allows them; material actions (feedstock loads, outbreak response) come back as
``pending_approval`` and are surfaced to humans rather than executed. The
controller never approves its own escalations — that is the human's job (spec §7).

A deterministic control policy is used rather than an LLM so the loop is
reproducible and testable (spec §8: "deterministic control loops for hard
real-time actuators"); the same tool-calling interface would let an LLM client
drive it instead.
"""

from __future__ import annotations

import json
from typing import Awaitable, Callable

from agents.harvest_vision.server import RIPE_THRESHOLD, ripeness_confidence
from orchestrator.escalation import run_stub_triggers
from sim.twin import GlasshouseTwin, ZONES
from sim.world import World

Invoke = Callable[[str, dict], Awaitable[dict]]

# -- control policy thresholds ------------------------------------------------
MOISTURE_MIN = 45.0        # below this, irrigate
MOISTURE_TARGET = 60.0
HUMIDITY_MAX = 78.0        # above this, ventilate
VENT_OPEN = 80.0
MOLD_RISK_MAX = 0.4        # above this, UV patrol
UV_DOSE = 15.0
UV_WEEKLY_CAP = 100.0
OUTBREAK_ESCALATE = 0.6    # at/above this, escalate (material -> human)
FEEDSTOCK_MIN = 25.0       # below this, request a feedstock load (material)
FEEDSTOCK_LOAD = 30.0
SELF_SUFFICIENCY_MIN = 60.0  # below this, flag an energy anomaly
REPORT_EVERY = 7           # analytics report cadence (a "week")


def _ripe_coordinate(zone: str) -> str | None:
    for i in range(500):
        c = f"{zone}:{i},0"
        if ripeness_confidence(c) >= RIPE_THRESHOLD:
            return c
    return None


def inprocess_invoker(orch) -> Invoke:
    """Adapt an in-process Orchestrator's ``dispatch`` into an Invoke callable."""
    async def invoke(name: str, args: dict) -> dict:
        res = await orch.dispatch(name, args)
        if res.structuredContent is not None:
            return res.structuredContent
        for c in res.content:
            text = getattr(c, "text", None)
            if text is not None:
                return json.loads(text)
        return {}
    return invoke


def session_invoker(session) -> Invoke:
    """Adapt an MCP ClientSession (e.g. an HTTP gateway) into an Invoke callable."""
    async def invoke(name: str, args: dict) -> dict:
        res = await session.call_tool(name, args)
        if getattr(res, "structuredContent", None):
            return res.structuredContent
        return json.loads(res.content[0].text)
    return invoke


class AutonomousController:
    """Runs the facility on its own, escalating only exceptions to humans."""

    def __init__(self, world: World, invoke: Invoke):
        self.world = world
        self.invoke = invoke
        self.twin = GlasshouseTwin(world)
        self.tick_count = 0
        self.stats = {"actions": 0, "exceptions": 0, "anomalies": 0,
                      "rejections": 0, "reports": 0, "harvested": 0}

    async def _act(self, summary: dict, name: str, args: dict) -> dict:
        """Invoke a gateway tool and classify the outcome (action/exception/reject)."""
        out = await self.invoke(name, args)
        if out.get("status") == "pending_approval":
            summary["exceptions"].append({"tool": name, "approval_id": out.get("approval_id")})
            self.stats["exceptions"] += 1
        elif out.get("ok") is True:
            summary["actions"].append(name)
            self.stats["actions"] += 1
        else:
            summary["rejections"].append({"tool": name, "error": out.get("error")})
            self.stats["rejections"] += 1
        return out

    async def tick(self) -> dict:
        """One sense→decide→act control cycle."""
        self.tick_count += 1
        summary = {"tick": self.tick_count, "actions": [], "exceptions": [],
                   "rejections": [], "anomalies": []}

        climate = self.world.get("climate")
        irrigation = self.world.get("irrigation")
        pest = self.world.get("pest")
        harvest = self.world.get("harvest")
        energy = self.world.get("energy")

        for zone in ZONES:
            cz = climate["zones"][zone]
            # Climate: ventilate when humid (spec §4.2 climate control).
            if cz["humidity_pct"] > HUMIDITY_MAX and cz["vent_position"] < VENT_OPEN:
                await self._act(summary, "climate.adjust_vents", {"zone": zone, "position": VENT_OPEN})

            # Irrigation: rehydrate dry root zones (spec §4.3).
            iz = irrigation["zones"][zone]
            if iz["moisture_pct"] < MOISTURE_MIN:
                need = min(50.0, round(MOISTURE_TARGET - iz["moisture_pct"], 1))
                await self._act(summary, "irrigation.dispense_water", {"zone": zone, "volume_liters": need})

            # Pest: UV patrol below the weekly cap; escalate active outbreaks (spec §4.4).
            pz = pest["zones"][zone]
            if pz["mold_risk"] > MOLD_RISK_MAX and pest["uv_dose_week"].get(zone, 0.0) + UV_DOSE <= UV_WEEKLY_CAP:
                await self._act(summary, "pest.dispatch_uv_robot", {"route": zone, "dose": UV_DOSE})
            if pz["outbreak_severity"] >= OUTBREAK_ESCALATE:
                await self._act(summary, "pest.flag_outbreak", {"zone": zone, "severity": pz["outbreak_severity"]})

            # Harvest: pick ripe fruit (spec §4.5 quality-gated pick).
            if harvest["ripe_fruit"].get(zone, 0) > 0:
                coord = _ripe_coordinate(zone)
                if coord:
                    out = await self._act(summary, "harvest.pick_fruit",
                                          {"arm_id": "arm-1", "coordinates": coord})
                    if out.get("picked"):
                        self.stats["harvested"] += 1

        # Energy: request feedstock when low (material -> escalates, spec §7).
        if energy["digester"]["feedstock_level"] < FEEDSTOCK_MIN:
            await self._act(summary, "energy.load_feedstock", {"quantity": FEEDSTOCK_LOAD})

        # Analytics: anomaly detection + periodic reporting (spec §4.7).
        if energy["self_sufficiency_pct"] < SELF_SUFFICIENCY_MIN:
            dev = round(SELF_SUFFICIENCY_MIN - energy["self_sufficiency_pct"], 2)
            await self.invoke("analytics.flag_anomaly",
                              {"metric": "energy_self_sufficiency_pct", "zone": "facility", "deviation": dev})
            summary["anomalies"].append("energy_self_sufficiency_pct")
            self.stats["anomalies"] += 1

        if self.tick_count % REPORT_EVERY == 0:
            await self.invoke("analytics.generate_forecast_report", {})
            self.stats["reports"] += 1
            summary["report"] = True

        # Scaffolded escalation triggers (spec §4.1) — sensor disagreement /
        # actuator failure. Wired in but currently non-functional (returns none).
        for esc in run_stub_triggers(self.world):
            summary["exceptions"].append({"tool": f"escalation.{esc.trigger}"})
            self.stats["exceptions"] += 1

        return summary

    async def run(self, ticks: int, steps_per_tick: int = 3) -> dict:
        """Advance the sim and run the control loop for ``ticks`` cycles."""
        history = []
        for _ in range(ticks):
            for _ in range(steps_per_tick):
                self.twin.step()
            history.append(await self.tick())
        return {"ticks": ticks, "stats": self.stats, "history": history}


async def _demo(ticks: int) -> None:
    from orchestrator.gateway import build_inprocess_orchestrator

    world = World()
    GlasshouseTwin(world).seed()
    orch = await build_inprocess_orchestrator(world)
    controller = AutonomousController(world, inprocess_invoker(orch))
    result = await controller.run(ticks)

    kpis = world.get("facility")["kpis"]
    pending = world.pending_approvals()
    s = result["stats"]
    print("=" * 60)
    print(f"  Autonomous run — {ticks} control ticks")
    print("=" * 60)
    print(f"  routine actions taken : {s['actions']}")
    print(f"  fruit harvested       : {s['harvested']}")
    print(f"  exceptions escalated  : {s['exceptions']}  (awaiting human approval)")
    print(f"  anomalies flagged     : {s['anomalies']}")
    print(f"  analytics reports     : {s['reports']}")
    print(f"  rejected by safety    : {s['rejections']}")
    print("-" * 60)
    print(f"  energy self-suff. %   : {kpis['energy_self_sufficiency_pct']}")
    print(f"  pending approvals     : {len(pending)}  (humans review these)")
    for a in pending:
        print(f"    #{a['id']} {a['context'].get('tool', a['action'])}")
    print("=" * 60)


def main() -> None:
    import argparse

    import anyio

    parser = argparse.ArgumentParser(description="Harvest Orchestrator autonomous control loop")
    parser.add_argument("--ticks", type=int, default=24, help="number of control cycles")
    args = parser.parse_args()
    anyio.run(_demo, args.ticks)


if __name__ == "__main__":
    main()

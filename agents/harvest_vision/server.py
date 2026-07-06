"""Harvest & Vision Agent — MCP server (spec §4.5)."""
from __future__ import annotations

import hashlib

from mcp.server.fastmcp import FastMCP

from bus.bus import TelemetryBus
from harvest_common.runtime import record, reject
from sim.twin import ARMS, ZONES, GlasshouseTwin
from sim.world import World

AGENT = "harvest"
RIPE_THRESHOLD = 0.7


class _NoFruit(Exception):
    """Internal signal: no ripe fruit available to pick at the target zone."""


def ripeness_confidence(coordinates: str) -> float:
    """Deterministic pseudo-confidence in [0,1) from the coordinate string."""
    return (int(hashlib.sha256(coordinates.encode()).hexdigest(), 16) % 1000) / 1000.0


def build_server(world: World | None = None):
    if world is None:
        world = World()
    GlasshouseTwin(world).seed()
    bus = TelemetryBus(world)  # noqa: F841  (facade; record() publishes via world)
    mcp = FastMCP("Harvest & Vision")

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def pick_fruit(arm_id: str, coordinates: str) -> dict:
        args = {"arm_id": arm_id, "coordinates": coordinates}
        if arm_id not in ARMS:
            return reject(world, AGENT, "pick_fruit", args, "unknown arm")
        zone = coordinates.split(":")[0]
        if zone not in ZONES:
            return reject(world, AGENT, "pick_fruit", args, "unknown zone in coordinates")
        conf = ripeness_confidence(coordinates)
        if conf < RIPE_THRESHOLD:
            result = {
                "ok": True,
                "picked": False,
                "flagged_for_secondary": True,
                "confidence": conf,
                "zone": zone,
            }
            return record(world, AGENT, "pick_fruit", args, result)

        # Decrement-and-count atomically: only record a pick when a ripe fruit
        # is actually removed, so a ripe-classified pick against an empty zone
        # cannot fabricate harvest totals (and two arms can't both take the
        # last fruit).
        def apply(h: dict) -> dict:
            if h["ripe_fruit"].get(zone, 0) <= 0:
                raise _NoFruit()
            h["ripe_fruit"][zone] -= 1
            h["daily_totals"]["count"] += 1
            h["daily_totals"]["grade_a"] += 1
            h["arms"][arm_id] = {"status": "picked", "position": coordinates}
            return h

        try:
            world.update("harvest", apply)
        except _NoFruit:
            result = {"ok": True, "picked": False, "reason": "no ripe fruit at location",
                      "confidence": conf, "zone": zone}
            return record(world, AGENT, "pick_fruit", args, result)
        result = {"ok": True, "picked": True, "confidence": conf, "grade": "A", "zone": zone}
        return record(world, AGENT, "pick_fruit", args, result)

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def route_arm(arm_id: str, path: str) -> dict:
        args = {"arm_id": arm_id, "path": path}
        if arm_id not in ARMS:
            return reject(world, AGENT, "route_arm", args, "unknown arm")
        arms = world.get("harvest")["arms"]
        for other, a in arms.items():
            if other != arm_id and a.get("status") == "moving" and a.get("position") == path:
                return reject(world, AGENT, "route_arm", args, "collision: target path occupied")

        def apply(h: dict) -> dict:
            h["arms"][arm_id] = {"status": "moving", "position": path}
            return h

        world.update("harvest", apply)
        result = {"ok": True, "arm_id": arm_id, "status": "moving", "position": path}
        return record(world, AGENT, "route_arm", args, result)

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def log_harvest(zone: str, count: int, grade: str) -> dict:
        args = {"zone": zone, "count": count, "grade": grade}
        if zone not in ZONES:
            return reject(world, AGENT, "log_harvest", args, "unknown zone")
        if count < 0:
            return reject(world, AGENT, "log_harvest", args, "count must be >= 0")
        if grade not in {"A", "B", "rejected"}:
            return reject(world, AGENT, "log_harvest", args, "invalid grade")

        bucket = {"A": "grade_a", "B": "grade_b", "rejected": "rejected"}[grade]

        def apply(h: dict) -> dict:
            h["daily_totals"][bucket] += count
            if grade in {"A", "B"}:
                h["daily_totals"]["count"] += count
            return h

        totals = world.update("harvest", apply)["daily_totals"]

        if grade in {"A", "B"}:
            def apply_kpi(f: dict) -> dict:
                f["kpis"]["yield_kg"] += count * 0.025
                return f

            world.update("facility", apply_kpi)

        result = {"ok": True, "totals": totals}
        return record(world, AGENT, "log_harvest", args, result)

    @mcp.tool(meta={"risk": "material", "agent": AGENT})
    def emergency_stop() -> dict:
        def apply(h: dict) -> dict:
            for a in h["arms"]:
                h["arms"][a] = {"status": "idle", "position": None}
            h["stopped"] = True
            return h

        world.update("harvest", apply)
        result = {"ok": True, "stopped": True}
        return record(world, AGENT, "emergency_stop", {}, result)

    @mcp.resource("harvest://arm-status/{arm_id}")
    def arm_status(arm_id: str) -> dict:
        if arm_id not in ARMS:
            return {"error": "unknown arm", "arm_id": arm_id}
        arm = world.get("harvest")["arms"][arm_id]
        return {**arm, "arm_id": arm_id}

    @mcp.resource("harvest://daily-totals")
    def daily_totals() -> dict:
        return world.get("harvest")["daily_totals"]

    return mcp, world


if __name__ == "__main__":
    server, _ = build_server()
    server.run()

"""Pest & Disease Agent — MCP server (spec §4.4)."""
from __future__ import annotations
from mcp.server.fastmcp import FastMCP
from harvest_common.runtime import record, reject
from harvest_common.safety import SafetyViolation
from sim.twin import ZONES, UV_WEEKLY_CAP, GlasshouseTwin
from sim.world import World
from bus.bus import TelemetryBus

AGENT = "pest"
OUTBREAK_THRESHOLD = 0.6


def build_server(world: World | None = None):
    if world is None:
        world = World()
    GlasshouseTwin(world).seed()
    bus = TelemetryBus(world)
    mcp = FastMCP("Pest & Disease")

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def dispatch_uv_robot(route: str, dose: float) -> dict:
        """Dispatch the UV-C robot to a zone to suppress mold/outbreak."""
        args = {"route": route, "dose": dose}
        if route not in ZONES or not (0 <= dose <= 50):
            return reject(world, AGENT, "dispatch_uv_robot", args, "invalid route or dose")

        # Enforce the weekly UV-dose cap INSIDE the atomic update so the check
        # and the accumulation cannot race (spec §4.4 hard guardrail).
        def apply(p: dict) -> dict:
            if p["uv_dose_week"].get(route, 0.0) + dose > UV_WEEKLY_CAP:
                raise SafetyViolation("UV weekly dose cap exceeded for zone")
            p["uv_dose_week"][route] += dose
            z = p["zones"][route]
            z["mold_risk"] = round(max(0.0, z["mold_risk"] - dose * 0.01), 4)
            z["outbreak_severity"] = round(max(0.0, z["outbreak_severity"] - dose * 0.01), 4)
            return p

        try:
            p = world.update("pest", apply)
        except SafetyViolation as exc:
            return reject(world, AGENT, "dispatch_uv_robot", args, str(exc))
        result = {"ok": True, "zone": route, "weekly_dose": p["uv_dose_week"][route]}
        return record(world, AGENT, "dispatch_uv_robot", args, result)

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def release_beneficials(species_id: str, zone: str, count: int) -> dict:
        """Release beneficial insects into a zone for biological pest control."""
        args = {"species_id": species_id, "zone": zone, "count": count}
        if zone not in ZONES or not (0 <= count <= 10000):
            return reject(world, AGENT, "release_beneficials", args, "invalid zone or count")

        def apply(p: dict) -> dict:
            p["beneficials_released"][zone] += count
            z = p["zones"][zone]
            z["pest_count"] = max(0, z["pest_count"] - count // 100)
            return p

        p = world.update("pest", apply)
        result = {
            "ok": True,
            "zone": zone,
            "beneficials_released": p["beneficials_released"][zone],
            "pest_count": p["zones"][zone]["pest_count"],
        }
        return record(world, AGENT, "release_beneficials", args, result)

    @mcp.tool(meta={"risk": "material", "agent": AGENT})
    def flag_outbreak(zone: str, severity: float) -> dict:
        """Flag an outbreak in a zone; escalates for human response if severe."""
        args = {"zone": zone, "severity": severity}
        if zone not in ZONES or not (0 <= severity <= 1):
            return reject(world, AGENT, "flag_outbreak", args, "invalid zone or severity")

        def apply(p: dict) -> dict:
            p["zones"][zone]["outbreak_severity"] = severity
            return p

        world.update("pest", apply)
        escalated = severity >= OUTBREAK_THRESHOLD
        if escalated:
            world.add_approval("pest.outbreak_response", {"zone": zone, "severity": severity})
        result = {"ok": True, "zone": zone, "escalated": escalated}
        return record(world, AGENT, "flag_outbreak", args, result)

    @mcp.tool(meta={"risk": "material", "agent": AGENT})
    def emergency_stop() -> dict:
        """Recall UV robots and halt pest actuation immediately."""
        def apply(p: dict) -> dict:
            p["stopped"] = True
            return p

        world.update("pest", apply)
        result = {"ok": True, "stopped": True}
        return record(world, AGENT, "emergency_stop", {}, result)

    @mcp.resource("pest://outbreak-map")
    def outbreak_map() -> dict:
        zones = world.get("pest")["zones"]
        return {z: zones[z]["outbreak_severity"] for z in zones}

    @mcp.resource("pest://uv-dose-log/{zone}")
    def uv_dose_log(zone: str) -> dict:
        return {"zone": zone, "weekly_dose": world.get("pest")["uv_dose_week"].get(zone, 0.0)}

    return mcp, world


if __name__ == "__main__":
    server, _ = build_server()
    server.run()

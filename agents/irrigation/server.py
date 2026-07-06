"""Irrigation & Root Health Agent — MCP server (spec §4.3)."""
from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from bus.bus import TelemetryBus
from harvest_common.runtime import record, reject
from harvest_common.safety import SafetyViolation
from sim.twin import ZONES, WATER_BUDGET_LITERS, GlasshouseTwin
from sim.world import World

AGENT = "irrigation"


def build_server(world: World | None = None):
    if world is None:
        world = World()
    GlasshouseTwin(world).seed()
    bus = TelemetryBus(world)
    mcp = FastMCP("Irrigation & Root Health")

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def dispense_water(zone: str, volume_liters: float) -> dict:
        """Dispense water into a zone, respecting leak and daily-budget limits."""
        args = {"zone": zone, "volume_liters": volume_liters}
        if zone not in ZONES:
            return reject(world, AGENT, "dispense_water", args, "unknown zone")
        if not (0 <= volume_liters <= 50):
            return reject(world, AGENT, "dispense_water", args, "volume_liters out of range")

        # Hard limits (leak-stop, daily budget) are enforced INSIDE the atomic
        # read-modify-write so the check and the increment cannot race with a
        # concurrent writer — the invariant "never exceed budget" (spec §4.3)
        # holds even under multiple simultaneous clients.
        def apply(irr: dict) -> dict:
            if irr["leak_detected"]:
                raise SafetyViolation("leak detected; irrigation halted")
            if irr["water_used_today_liters"] + volume_liters > irr["water_budget_liters"]:
                raise SafetyViolation("daily water budget exceeded")
            z = irr["zones"][zone]
            z["moisture_pct"] = min(100, z["moisture_pct"] + volume_liters)
            irr["water_used_today_liters"] += volume_liters
            irr["tanks"]["rainwater_liters"] = max(
                0, irr["tanks"]["rainwater_liters"] - volume_liters
            )
            return irr

        try:
            irr = world.update("irrigation", apply)
        except SafetyViolation as exc:
            return reject(world, AGENT, "dispense_water", args, str(exc))
        result = {
            "ok": True,
            "zone": zone,
            "moisture_pct": irr["zones"][zone]["moisture_pct"],
            "water_used_today_liters": irr["water_used_today_liters"],
        }
        return record(world, AGENT, "dispense_water", args, result)

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def dose_nutrients(zone: str, mix_id: str, quantity: float) -> dict:
        """Dose a nutrient mix into a zone, raising its electrical conductivity."""
        args = {"zone": zone, "mix_id": mix_id, "quantity": quantity}
        if zone not in ZONES:
            return reject(world, AGENT, "dose_nutrients", args, "unknown zone")
        if not (0 <= quantity <= 10):
            return reject(world, AGENT, "dose_nutrients", args, "quantity out of range")

        def apply(irr: dict) -> dict:
            z = irr["zones"][zone]
            z["ec"] = round(z["ec"] + quantity * 0.1, 3)
            return irr

        irr = world.update("irrigation", apply)
        result = {"ok": True, "zone": zone, "ec": irr["zones"][zone]["ec"]}
        return record(world, AGENT, "dose_nutrients", args, result)

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def open_drain(zone: str) -> dict:
        """Open a zone's drain, shedding excess moisture."""
        args = {"zone": zone}
        if zone not in ZONES:
            return reject(world, AGENT, "open_drain", args, "unknown zone")

        def apply(irr: dict) -> dict:
            z = irr["zones"][zone]
            z["drainage_open"] = True
            z["moisture_pct"] = max(0, z["moisture_pct"] - 10)
            return irr

        irr = world.update("irrigation", apply)
        z = irr["zones"][zone]
        result = {
            "ok": True,
            "zone": zone,
            "drainage_open": z["drainage_open"],
            "moisture_pct": z["moisture_pct"],
        }
        return record(world, AGENT, "open_drain", args, result)

    @mcp.tool(meta={"risk": "material", "agent": AGENT})
    def emergency_stop() -> dict:
        """Halt irrigation: close every drain and latch the stopped flag."""
        def apply(irr: dict) -> dict:
            for z in irr["zones"].values():
                z["drainage_open"] = False
            irr["stopped"] = True
            return irr

        world.update("irrigation", apply)
        result = {"ok": True, "stopped": True}
        return record(world, AGENT, "emergency_stop", {}, result)

    @mcp.resource("irrigation://moisture/{zone}")
    def moisture(zone: str) -> dict:
        irr = world.get("irrigation")
        if zone not in irr["zones"]:
            return {"error": "unknown zone"}
        return {**irr["zones"][zone], "zone": zone}

    @mcp.resource("irrigation://tank-levels")
    def tank_levels() -> dict:
        irr = world.get("irrigation")
        return {
            "tanks": irr["tanks"],
            "water_used_today_liters": irr["water_used_today_liters"],
            "water_budget_liters": irr["water_budget_liters"],
        }

    return mcp, world


if __name__ == "__main__":
    server, _ = build_server()
    server.run()

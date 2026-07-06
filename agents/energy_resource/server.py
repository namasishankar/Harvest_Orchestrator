"""Energy & Resource Agent — MCP server (spec §4.6)."""
from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from bus.bus import TelemetryBus
from harvest_common.runtime import record, reject
from harvest_common.safety import SafetyViolation
from sim.twin import GlasshouseTwin
from sim.world import World

AGENT = "energy"


def build_server(world: World | None = None):
    if world is None:
        world = World()
    GlasshouseTwin(world).seed()
    bus = TelemetryBus(world)
    mcp = FastMCP("Energy & Resource")

    @mcp.tool(meta={"risk": "material", "agent": AGENT})
    def load_feedstock(quantity: float) -> dict:
        """Load anaerobic-digester feedstock (spec §7: needs human approval)."""
        args = {"quantity": quantity}
        if not (0 <= quantity <= 100):
            return reject(world, AGENT, "load_feedstock", args, "quantity out of range")

        def _apply(e: dict) -> dict:
            dig = e["digester"]
            dig["feedstock_level"] = min(100.0, dig["feedstock_level"] + quantity)
            dig["running"] = True
            return e

        e = world.update("energy", _apply)
        result = {"ok": True, "feedstock_level": e["digester"]["feedstock_level"]}
        return record(world, AGENT, "load_feedstock", args, result)

    @mcp.tool(meta={"risk": "routine", "agent": AGENT})
    def route_power(destination: str, kw: float) -> dict:
        """Route electrical power to the glasshouse or export to the grid."""
        args = {"destination": destination, "kw": kw}
        if destination not in {"glasshouse", "grid"} or kw < 0:
            return reject(world, AGENT, "route_power", args, "invalid destination or kw")

        def _apply(e: dict) -> dict:
            if destination == "glasshouse":
                e["power_flows"]["glasshouse_kw"] = kw
            else:
                e["power_flows"]["grid_export_kw"] = kw
            return e

        world.update("energy", _apply)
        result = {"ok": True, "destination": destination, "kw": kw}
        return record(world, AGENT, "route_power", args, result)

    @mcp.tool(meta={"risk": "material", "agent": AGENT})
    def schedule_digestate_application(field_id: str, volume: float) -> dict:
        """Apply digestate to a field (hard-limited by available storage)."""
        args = {"field_id": field_id, "volume": volume}
        if volume <= 0:
            return reject(world, AGENT, "schedule_digestate_application", args, "volume must be positive")

        # Check storage INSIDE the atomic update so two concurrent applications
        # can't both pass the check and overdraw storage.
        def _apply(e: dict) -> dict:
            if volume > e["digestate_storage"]:
                raise SafetyViolation("insufficient digestate storage")
            e["digestate_storage"] -= volume
            return e

        try:
            e = world.update("energy", _apply)
        except SafetyViolation as exc:
            return reject(world, AGENT, "schedule_digestate_application", args, str(exc))
        result = {"ok": True, "field_id": field_id, "remaining_storage": e["digestate_storage"]}
        return record(world, AGENT, "schedule_digestate_application", args, result)

    @mcp.tool(meta={"risk": "material", "agent": AGENT})
    def emergency_stop() -> dict:
        """Halt the digester and flag the energy domain as stopped (spec §7)."""
        def _apply(e: dict) -> dict:
            e["digester"]["running"] = False
            e["digester"]["gas_output_rate"] = 0.0
            e["stopped"] = True
            return e

        world.update("energy", _apply)
        result = {"ok": True, "stopped": True}
        return record(world, AGENT, "emergency_stop", {}, result)

    @mcp.resource("energy://digester-status")
    def digester_status() -> dict:
        e = world.get("energy")
        return {**e["digester"], "self_sufficiency_pct": e["self_sufficiency_pct"]}

    @mcp.resource("energy://power-flows")
    def power_flows() -> dict:
        return world.get("energy")["power_flows"]

    return mcp, world


if __name__ == "__main__":
    server, _ = build_server()
    server.run()

"""Climate & Rotation Agent — MCP server (spec §4.2)."""
from __future__ import annotations
from mcp.server.fastmcp import FastMCP
from harvest_common.runtime import record, reject
from sim.twin import ZONES, WHEELS, GlasshouseTwin
from sim.world import World
from bus.bus import TelemetryBus

AGENT = "climate"


def build_server(world: World | None = None):
    if world is None:
        world = World()
    GlasshouseTwin(world).seed()
    bus = TelemetryBus(world)
    mcp = FastMCP("Climate & Rotation")

    @mcp.tool(name="set_rotation_speed", meta={"risk": "routine", "agent": AGENT})
    def set_rotation_speed(wheel_id: str, rpm: float) -> dict:
        """Set a growing-wheel's rotation speed (rpm)."""
        args = {"wheel_id": wheel_id, "rpm": rpm}
        if wheel_id not in WHEELS:
            return reject(world, AGENT, "set_rotation_speed", args, f"unknown wheel: {wheel_id}")
        if not (0 <= rpm <= 5.0):
            return reject(world, AGENT, "set_rotation_speed", args, f"rpm out of range: {rpm}")

        def apply(c: dict) -> dict:
            c["wheels"][wheel_id]["rpm"] = rpm
            return c

        world.update("climate", apply)
        return record(world, AGENT, "set_rotation_speed", args,
                      {"ok": True, "wheel_id": wheel_id, "rpm": rpm})

    @mcp.tool(name="set_led_intensity", meta={"risk": "routine", "agent": AGENT})
    def set_led_intensity(zone: str, level: float) -> dict:
        """Set a zone's LED intensity (0-100 %)."""
        args = {"zone": zone, "level": level}
        if zone not in ZONES:
            return reject(world, AGENT, "set_led_intensity", args, f"unknown zone: {zone}")
        if not (0 <= level <= 100):
            return reject(world, AGENT, "set_led_intensity", args, f"level out of range: {level}")

        def apply(c: dict) -> dict:
            c["zones"][zone]["led_level"] = level
            return c

        world.update("climate", apply)
        return record(world, AGENT, "set_led_intensity", args,
                      {"ok": True, "zone": zone, "level": level})

    @mcp.tool(name="adjust_vents", meta={"risk": "routine", "agent": AGENT})
    def adjust_vents(zone: str, position: float) -> dict:
        """Set a zone's vent position (0-100 % open)."""
        args = {"zone": zone, "position": position}
        if zone not in ZONES:
            return reject(world, AGENT, "adjust_vents", args, f"unknown zone: {zone}")
        if not (0 <= position <= 100):
            return reject(world, AGENT, "adjust_vents", args, f"position out of range: {position}")

        def apply(c: dict) -> dict:
            c["zones"][zone]["vent_position"] = position
            return c

        world.update("climate", apply)
        return record(world, AGENT, "adjust_vents", args,
                      {"ok": True, "zone": zone, "position": position})

    @mcp.tool(name="emergency_stop", meta={"risk": "material", "agent": AGENT})
    def emergency_stop() -> dict:
        """Halt all wheels, cut LEDs, and open all vents (safe state)."""
        def apply(c: dict) -> dict:
            for wh in c["wheels"].values():
                wh["rpm"] = 0
            for z in c["zones"].values():
                z["led_level"] = 0
                z["vent_position"] = 100
            c["stopped"] = True
            return c

        world.update("climate", apply)
        return record(world, AGENT, "emergency_stop", {},
                      {"ok": True, "stopped": True})

    @mcp.resource("climate://sensors/{zone}")
    def zone_sensors(zone: str) -> dict:
        z = world.get("climate")["zones"].get(zone, {"error": "unknown zone"})
        return {**z, "zone": zone}

    @mcp.resource("climate://wheel-status/{wheel_id}")
    def wheel_status(wheel_id: str) -> dict:
        wh = world.get("climate")["wheels"].get(wheel_id, {"error": "unknown wheel"})
        return {**wh, "wheel_id": wheel_id}

    return mcp, world


if __name__ == "__main__":
    server, _ = build_server()
    server.run()

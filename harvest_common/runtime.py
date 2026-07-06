"""Boilerplate shared by every agent MCP server.

``bootstrap`` wires an agent to the shared world + telemetry bus and ensures the
twin is seeded; ``record`` writes the per-action audit entry and publishes
telemetry to the bus (spec §5.6, §6).
"""

from __future__ import annotations

from typing import Any

from bus.bus import TelemetryBus
from sim.twin import GlasshouseTwin
from sim.world import World


def bootstrap() -> tuple[World, GlasshouseTwin, TelemetryBus]:
    world = World()
    twin = GlasshouseTwin(world)
    twin.seed()
    return world, twin, TelemetryBus(world)


def record(
    world: World,
    agent: str,
    tool: str,
    args: dict[str, Any],
    result: Any,
    decision: str = "allow",
) -> Any:
    """Audit a completed agent action and publish it to the telemetry bus."""
    world.audit(f"agent:{agent}", f"{agent}.{tool}", args, result, decision)
    world.publish(
        f"{agent}.action",
        {"tool": tool, "args": args, "result": result, "decision": decision},
    )
    return result


def reject(
    world: World,
    agent: str,
    tool: str,
    args: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    """Standard server-side safety rejection: refuse to act, audit, and return.

    Used by agents to enforce hard physical limits independent of any client or
    gateway check (spec §4.3, §11). No state is mutated by the caller when this
    is returned.
    """
    result = {"ok": False, "error": reason, "rejected": True}
    world.audit(f"agent:{agent}", f"{agent}.{tool}", args, result, "rejected")
    world.publish(
        f"{agent}.action",
        {"tool": tool, "args": args, "result": result, "decision": "rejected"},
    )
    return result

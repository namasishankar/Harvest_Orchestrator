"""Declarative tool input bounds (spec §5.5).

SCAFFOLDED / NON-ENFORCING. Spec §5.5 shows tool ``inputSchema`` carrying JSON-Schema
``minimum``/``maximum`` bounds (e.g. ``volume_liters`` 0–50). Today those numeric
ranges are enforced *in code* by each agent's safety envelope (server-side,
client-independent — §4.3/§11), not declared in the published schema.

This registry documents the intended per-parameter bounds in one place. It is a
reference table only: ``apply_bounds_to_schema`` is a stub that does NOT mutate
the live tool schemas, so behavior is unchanged. Wiring it into ``@mcp.tool``
schema generation would make the bounds part of the published contract.
"""

from __future__ import annotations

# tool (bare name) -> { param: {"minimum": ..., "maximum": ...} }
TOOL_PARAM_BOUNDS: dict[str, dict[str, dict]] = {
    "set_rotation_speed": {"rpm": {"minimum": 0, "maximum": 5}},
    "set_led_intensity": {"level": {"minimum": 0, "maximum": 100}},
    "adjust_vents": {"position": {"minimum": 0, "maximum": 100}},
    "dispense_water": {"volume_liters": {"minimum": 0, "maximum": 50}},  # the §5.5 example
    "dose_nutrients": {"quantity": {"minimum": 0, "maximum": 10}},
    "dispatch_uv_robot": {"dose": {"minimum": 0, "maximum": 50}},
    "release_beneficials": {"count": {"minimum": 0, "maximum": 10000}},
    "flag_outbreak": {"severity": {"minimum": 0, "maximum": 1}},
    "load_feedstock": {"quantity": {"minimum": 0, "maximum": 100}},
}

ENFORCED_IN_SCHEMA = False  # bounds live in code today, not in the published schema


def apply_bounds_to_schema(tool_name: str, input_schema: dict) -> dict:
    """STUB — would inject the declared minimum/maximum into ``input_schema``.

    Currently a no-op: returns the schema unchanged so the running contract is
    exactly what the agents publish today.
    """
    return input_schema

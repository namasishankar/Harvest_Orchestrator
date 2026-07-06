"""Escalation triggers (spec §4.1).

Two triggers are FUNCTIONAL and live where the data is:
  * repeated agent action rejection — ``Orchestrator._note_rejection`` (gateway)
  * anomalous yield drop — ``analytics.generate_forecast_report``

The other two listed in §4.1 are SCAFFOLDED STUBS. The detection hooks and the
registry exist so they can be wired into the control loop, but they always
return "no escalation": the simulation has no redundant sensors to disagree and
no actuator fault-injection to fail, so there is nothing real to detect yet.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Escalation:
    trigger: str
    detail: dict


FUNCTIONAL_TRIGGERS = ("repeated_agent_rejection", "anomalous_yield_drop")
STUB_TRIGGERS = ("sensor_disagreement", "actuator_failure")


def check_sensor_disagreement(world) -> Escalation | None:
    """STUB — needs redundant sensors to cross-check (spec §4.1, §11). Always None."""
    return None


def check_actuator_failure(world) -> Escalation | None:
    """STUB — needs actuator fault telemetry / injection (spec §4.1). Always None."""
    return None


def run_stub_triggers(world) -> list[Escalation]:
    """Evaluate the scaffolded (non-functional) triggers. Currently always empty."""
    candidates = (check_sensor_disagreement(world), check_actuator_failure(world))
    return [e for e in candidates if e is not None]

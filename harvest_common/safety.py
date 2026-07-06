"""Safety-envelope framework (spec §5.6, §6, §7).

Two independent layers, per the spec's defense-in-depth requirement (§11
"malicious or malformed tool calls"):

1. **Gateway gating** (``evaluate_gate``): the Orchestrator decides, per call,
   whether to ALLOW, REJECT, or hold for HUMAN APPROVAL — based on the tool's
   declared risk tier and the current facility mode. Routine actions run
   autonomously; material actions require human approval (spec §7).

2. **Server-side hard limits**: each agent enforces its own physical constraints
   (water budget, UV cap, leak stop) inside the tool body by raising
   :class:`SafetyViolation`, independent of any client-side check (spec §4.3).
"""

from __future__ import annotations

from dataclasses import dataclass

# Risk tiers declared per tool via FastMCP ``meta={"risk": ...}``.
ROUTINE = "routine"  # runs autonomously
MATERIAL = "material"  # material cost/safety impact -> requires human approval

ALLOW = "allow"
REJECT = "reject"
APPROVAL = "approval"


class SafetyViolation(Exception):
    """Raised inside an agent tool when a hard safety limit would be breached."""


@dataclass
class GateResult:
    decision: str  # ALLOW | REJECT | APPROVAL
    reason: str = ""


def evaluate_gate(tool_name: str, risk: str, facility_mode: str) -> GateResult:
    """Decide how the gateway should handle a downstream tool call.

    * ``emergency`` mode: only emergency-stop and orchestrator-native tools pass;
      everything else is rejected (spec §7 kill switches).
    * ``maintenance`` mode: all actuator (agent) tools require human approval.
    * ``normal`` mode: material-risk tools require approval; routine tools pass.
    """
    # Classify by exact namespace segments, not substring trust: a tool named
    # e.g. "climate.foo_emergency_stop" must NOT inherit kill-switch privileges.
    segments = tool_name.split(".")
    is_emergency_stop = segments[-1] == "emergency_stop"
    is_orchestrator = segments[0] == "orchestrator"

    if facility_mode == "emergency":
        if is_emergency_stop or is_orchestrator:
            return GateResult(ALLOW)
        return GateResult(REJECT, "facility is in emergency mode; only emergency controls permitted")

    if is_emergency_stop or is_orchestrator:
        return GateResult(ALLOW)

    if facility_mode == "maintenance":
        return GateResult(APPROVAL, "facility in maintenance mode; operator approval required")

    if risk == MATERIAL:
        return GateResult(APPROVAL, "material-impact action requires operator approval")

    return GateResult(ALLOW)

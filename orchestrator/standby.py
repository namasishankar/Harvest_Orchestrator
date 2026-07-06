"""Hot-standby gateway for high availability (spec §11).

SCAFFOLDED STUB. The spec calls for a "health-checked hot standby gateway
instance" so the Orchestrator is not a single point of failure. The health-check
and failover *interfaces* exist here so an HA deployment can wire a standby, but
promotion/failover is NOT implemented — a real version needs process
supervision, a shared VIP or DNS record, and leader election, none of which the
single-process simulation provides.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class GatewayHealth:
    healthy: bool
    role: str  # "primary" | "standby"
    detail: str = ""


class HotStandbyGateway:
    """Placeholder HA controller. Reports healthy but performs no real probing."""

    functional = False

    def __init__(self, role: str = "primary"):
        self.role = role

    def health_check(self) -> GatewayHealth:
        # Stub: no real liveness/readiness probing of the primary.
        return GatewayHealth(healthy=True, role=self.role, detail="stub: no real health probing")

    def promote(self) -> None:
        """Promote this standby to primary on primary failure."""
        raise NotImplementedError("hot-standby failover is a scaffolded stub — not implemented")

    def failover(self) -> None:
        raise NotImplementedError("hot-standby failover is a scaffolded stub — not implemented")

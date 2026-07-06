"""Agent registry used by the Orchestrator gateway for discovery (spec §4.1).

Maps each downstream agent to its launch module, namespace prefix, and — for the
production HTTP transport (spec §5.3) — its internal host/port. Over stdio the
gateway spawns each agent as a subprocess; over HTTP each agent runs as its own
Streamable HTTP server on an internal port and the gateway connects as a client.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

# Internal network binding for the HTTP transport (spec §5.3). Overridable via
# env so a deployment can place agents on a private segment.
HTTP_HOST = os.environ.get("HARVEST_HTTP_HOST", "127.0.0.1")
GATEWAY_PORT = int(os.environ.get("HARVEST_GATEWAY_PORT", "8800"))
_BASE_AGENT_PORT = int(os.environ.get("HARVEST_AGENT_BASE_PORT", "8801"))


@dataclass(frozen=True)
class AgentSpec:
    key: str
    prefix: str
    module: str
    description: str
    port: int

    def url(self, host: str = HTTP_HOST) -> str:
        return f"http://{host}:{self.port}/mcp"


AGENTS: list[AgentSpec] = [
    AgentSpec("climate", "climate", "agents.climate_rotation.server",
              "Climate & Rotation — wheels, LEDs, temperature/humidity/CO2", _BASE_AGENT_PORT + 0),
    AgentSpec("irrigation", "irrigation", "agents.irrigation.server",
              "Irrigation & Root Health — water/nutrient dosing, drainage", _BASE_AGENT_PORT + 1),
    AgentSpec("pest", "pest", "agents.pest_disease.server",
              "Pest & Disease — UV robots, beneficial insects, outbreaks", _BASE_AGENT_PORT + 2),
    AgentSpec("harvest", "harvest", "agents.harvest_vision.server",
              "Harvest & Vision — ripeness detection, robotic picking", _BASE_AGENT_PORT + 3),
    AgentSpec("energy", "energy", "agents.energy_resource.server",
              "Energy & Resource — digester, power/heat/CO2 routing", _BASE_AGENT_PORT + 4),
    AgentSpec("analytics", "analytics", "agents.analytics.server",
              "Analytics & Yield Forecasting — anomalies, forecasts", _BASE_AGENT_PORT + 5),
]

AGENTS_BY_KEY = {a.key: a for a in AGENTS}
AGENTS_BY_PREFIX = {a.prefix: a for a in AGENTS}

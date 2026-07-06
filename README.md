# Harvest Orchestrator

**Agentic AI system for autonomous vertical farming** — inspired by Dyson Farming's Hybrid Vertical Growing System (HVGS), a real-world strawberry glasshouse that uses rotating growing wheels, robotics, and AI decision-support to achieve 2.5x yield over conventional growing.

Harvest Orchestrator generalizes that concept into a software architecture: a set of autonomous, cooperating AI agents that sense, decide, and act on a controlled-environment growing facility, each exposed as an **MCP (Model Context Protocol) server**, coordinated by an Orchestrator MCP gateway, with human operators supervising exceptions rather than micromanaging routine operations.

Full technical specification: [`agentic_ai_vertical_farm_spec.md`](./agentic_ai_vertical_farm_spec.md) · Setup & deployment: [`DEPLOYMENT.md`](./DEPLOYMENT.md)

---

## Why

Controlled-environment agriculture generates enormous amounts of sensor data and requires constant, interdependent micro-decisions (light, water, pests, energy, harvest timing). A single monolithic controller doesn't scale well to this complexity or provide the transparency operators need to trust it. Harvest Orchestrator splits responsibility across specialized agents, each an expert in one subsystem and each speaking a standard protocol (MCP), coordinated by a supervising Orchestrator — making the system easier to reason about, test, extend, and connect to any MCP-compatible LLM client (including Claude).

## Architecture at a glance

```
                    ┌─────────────────────────────┐
                    │   MCP Client (LLM Agent /    │
                    │  Orchestrator reasoning loop) │
                    └──────────────┬───────────────┘
                                   │ MCP protocol (tools/list, tools/call)
                    ┌──────────────▼───────────────┐
                    │     Orchestrator MCP Server   │
                    │ (goal arbitration, safety,    │
                    │  scheduling, human handoff)   │
                    └──────────────┬───────────────┘
        ┌────────────┬─────────────┼─────────────┬────────────┐
        ▼            ▼             ▼             ▼            ▼
 ┌────────────┐ ┌──────────┐ ┌───────────┐ ┌────────────┐ ┌───────────┐
 │  Climate & │ │Irrigation│ │  Pest &   │ │  Harvest   │ │  Energy & │
 │ MCP Server │ │MCP Server│ │MCP Server │ │ MCP Server │ │MCP Server │
 └────────────┘ └──────────┘ └───────────┘ └────────────┘ └───────────┘
        │            │             │             │            │
        └────────────┴─────────────┴─────────────┴────────────┘
                       Shared Sensor & Actuator Bus
                              │
                    ┌─────────────────────┐
                    │  Analytics & Yield   │
                    │  Forecasting Agent   │
                    │    (MCP Server)      │
                    └─────────────────────┘
```

Every agent runs its own MCP server exposing its actions as MCP tools; the Orchestrator aggregates them behind one gateway endpoint so external clients only ever talk to one place. See the [full spec](./agentic_ai_vertical_farm_spec.md#3-high-level-architecture) for details.

## Agents

| Agent | MCP tool prefix | Responsibility |
|---|---|---|
| **Orchestrator** (gateway) | `orchestrator.*` | Task scheduling, conflict arbitration, safety envelope enforcement, human escalation, tool aggregation |
| **Climate & Rotation** | `climate.*` | Wheel rotation, LED supplementation, temperature/humidity/CO2 control |
| **Irrigation & Root Health** | `irrigation.*` | Water/nutrient dosing, drainage, leak detection |
| **Pest & Disease** | `pest.*` | UV mold-control robots, beneficial-insect release, outbreak detection |
| **Harvest & Vision** | `harvest.*` | Ripeness detection, robotic arm picking, quality grading |
| **Energy & Resource** | `energy.*` | Anaerobic digester feedstock, power/heat/CO2 routing, digestate scheduling |
| **Analytics & Yield Forecasting** | `analytics.*` | Cross-agent anomaly detection, yield forecasting, experiment proposals |

Full tool/resource definitions in [spec §4](./agentic_ai_vertical_farm_spec.md#4-agent-specifications) and MCP architecture details in [spec §5](./agentic_ai_vertical_farm_spec.md#5-mcp-server-architecture).

## MCP integration

- **Pattern:** Gateway. The Orchestrator is itself an MCP client to the six downstream agent servers, aggregating their tools/resources under namespaced prefixes (`climate.*`, `irrigation.*`, etc.) and re-exposing them as one unified toolset.
- **Transport:** stdio for local/dev and simulation; Streamable HTTP for production.
- **Tools vs. resources:** Tools (`tools/call`) are used for anything that changes state and are safety-gated; resources (`resources/read`) are used for read-only sensor/status data.
- **Safety:** Every tool call passing through the gateway is checked against each agent's safety envelope before being forwarded, and can be held for human approval.

Full details in [spec §5](./agentic_ai_vertical_farm_spec.md#5-mcp-server-architecture).

## Repository structure

```
.
├── README.md                          # you are here
├── DEPLOYMENT.md                      # setup & deployment guide
├── Dockerfile                         # full HTTP stack in one container
├── agentic_ai_vertical_farm_spec.md   # full technical specification
├── agents/                            # agent implementations, each an MCP server (per spec §4)
│   ├── climate_rotation/              #   climate.*  — server.py = FastMCP stdio server
│   ├── irrigation/                    #   irrigation.*
│   ├── pest_disease/                  #   pest.*
│   ├── harvest_vision/                #   harvest.*
│   ├── energy_resource/               #   energy.*
│   └── analytics/                     #   analytics.*
├── orchestrator/                      # MCP gateway server (aggregation, safety-gating, approvals)
│   ├── gateway.py                     #   the Orchestrator (low-level MCP Server; stdio + HTTP)
│   ├── downstream.py                  #   in-process / stdio / HTTP downstream adapters
│   └── autonomy.py                    #   Phase 4 autonomous control loop
├── harvest_common/                    # shared MCP contract (safety envelope, agent registry, audit)
│   ├── launch.py                      #   run one agent over Streamable HTTP
│   └── run_http.py                    #   bring up the whole stack over HTTP
├── bus/                                # sensor/actuator pub-sub (telemetry plane)
├── sim/                                # digital twin: shared world (SQLite) + physics + driver
├── dashboard/                          # operator console (an MCP client to the gateway)
└── tests/                             # pytest suite (per-agent, gateway, protocol, e2e)
```

> Note: the shared MCP contract lives in `harvest_common/` rather than `mcp/` — the latter would shadow the `mcp` SDK package on import. The whole world (twin state, telemetry bus, approval queue, audit trail) is backed by one SQLite database so independently-spawned stdio agent processes share one simulated facility.

## Status

✅ **Phases 0–4 implemented (in simulation).** All seven MCP servers, the digital twin, the telemetry bus, safety-gating with human-in-the-loop approvals, the operator console, both stdio and production Streamable HTTP transports, and an **autonomous control loop with exception-based oversight** are implemented and covered by 120 passing tests. Because there is no physical hardware, the phased rollout is realized as one simulated system rather than staged field deployments.

| Phase | Description | Status |
|---|---|---|
| 0 | Digital twin + agent MCP servers (stdio) in simulation | ✅ Implemented |
| 1 | Single-zone pilot (Climate + Irrigation, human-supervised) | ✅ Simulated (safety-gated, human approval) |
| 2 | Add Pest & Harvest agents | ✅ Simulated |
| 3 | Energy Agent + production HTTP transport | ✅ Implemented (Streamable HTTP transport) |
| 4 | Full autonomy, exception-based oversight | ✅ Implemented (autonomous control loop, §4) |

## Quickstart (simulation)

```bash
uv sync                                   # install deps (mcp, pydantic) + dev tools
uv run pytest -q                          # run the full test suite (120 tests)

uv run python -m sim.run --reset --ticks 20   # seed + advance the simulated facility
uv run python -m dashboard.app --once         # spawn the full stack, print an operator snapshot
uv run python -m dashboard.app                # interactive operator console
uv run python -m orchestrator.autonomy        # run the autonomous control loop (Phase 4)
```

The dashboard spawns the Orchestrator gateway, which spawns all six agent MCP servers over stdio and re-exposes their tools under one namespaced endpoint (`climate.*`, `irrigation.*`, …). In the interactive console, `approve <id>` / `reject <id>` drive the human-in-the-loop queue, `mode <normal|maintenance|emergency>` sets the facility mode, and `stop` trips the kill switch. Any MCP-compatible client (including Claude) can connect to `orchestrator.gateway` the same way.

### Autonomous operation (Phase 4, spec §10)

`orchestrator.autonomy` is the reasoning/control loop at the top of the architecture diagram. Each cycle it senses facility state and acts through the gateway from each agent's objective function: it ventilates humid zones, irrigates dry root zones, runs UV patrols under the weekly cap, and harvests ripe fruit — all **automatically**, because those routine actions pass the safety envelope. Material actions (feedstock loads, outbreak response) come back as `pending_approval` and are surfaced to a human rather than executed; the loop never approves its own escalations. A typical 24-tick run takes ~180 routine actions autonomously while escalating only a handful of exceptions to the operator queue — full autonomy with exception-based oversight (spec §7). It's a deterministic policy so it's reproducible and testable, but the same MCP tool interface lets an LLM client drive it instead.

### Production transport (Streamable HTTP, spec §5.3)

```bash
uv run python -m harvest_common.run_http       # 6 agent HTTP servers + the gateway
# → Gateway ready at http://127.0.0.1:8800/mcp
```

Each agent runs as its own Streamable HTTP server on an internal port (`8801`–`8806`); the gateway connects to them as an MCP client and re-exposes the aggregated, safety-gated toolset at a stable endpoint (`http://127.0.0.1:8800/mcp` by default — override host/ports via `HARVEST_HTTP_HOST` / `HARVEST_GATEWAY_PORT` / `HARVEST_AGENT_BASE_PORT`). Point any remote MCP client at that URL. To run a single agent over HTTP: `uv run python -m harvest_common.launch climate`.

**Authentication (spec §5.6).** Set `HARVEST_API_TOKEN=<secret>` before starting the HTTP gateway to require `Authorization: Bearer <secret>` on every request — anonymous calls get `401`. Left unset for local simulation. (A production deployment would swap this bearer check for OAuth2 client-credentials / operator SSO.)

### Explainability & oversight

- **Why did the system do X?** `analytics.explain(query)` summarizes recent control-plane decisions from the audit log in natural language — actions taken, what was held for approval and why, what the safety envelope rejected (spec §7). Pass a keyword (an agent, tool, or zone) to focus it.
- **Escalation triggers (spec §4.1):** the gateway escalates an agent that rejects several actions in a row (repeated-rejection → operator review), and the analytics agent flags an anomalous yield drop between forecasts.
- **KPIs (spec §9):** `facility://kpis` reports water used, water-per-kg-fruit, energy self-sufficiency, pesticide usage (zero), harvest damage rate, control-plane call volume + rejection rate, human-intervention count, and the pending-approval backlog.

### Scaffolded (non-functional) features

Several spec items are **scaffolded as inert stubs** — the interfaces, config wiring, and selection factories exist so a production build can drop in a real implementation, but they are not functional and default to the working in-process behavior (selecting one either no-ops, returns a placeholder, or fails loudly). They do not change a normal run.

| Spec | Stub | Where | Behavior when selected |
|---|---|---|---|
| §5.6 | OAuth2 client-credentials / operator SSO | `harvest_common/auth.py` (`HARVEST_AUTH_MODE=oauth2\|sso`) | HTTP `501`; bearer-token mode is functional |
| §4.1 | Sensor-disagreement / actuator-failure triggers | `orchestrator/escalation.py` (wired into the autonomy loop) | always "no escalation" |
| §11 | Health-checked hot-standby gateway | `orchestrator/standby.py` | `health_check()` placeholder; `failover()` raises |
| §4.4 | Nocturnal-only UV window | `sim/clock.py` (`HARVEST_ENFORCE_NOCTURNAL_UV`) | clock exists; not enforced by the pest agent |
| §8 | MQTT/Kafka, InfluxDB/Timescale, Triton, LangGraph | `bus/backends.py` (`HARVEST_*_BACKEND`) | factories default to in-process; stubs raise if used |
| §5.5 | Declarative JSON-schema min/max bounds | `harvest_common/schemas.py` | reference table only; ranges enforced in-code today |

## Suggested tech stack

- **Agent framework:** LangGraph / AutoGen (reasoning agents) + deterministic control loops for hard real-time actuators
- **Control-plane protocol:** MCP — one server per agent, aggregated by an Orchestrator MCP gateway (official Python/TypeScript MCP SDKs)
- **Messaging (telemetry plane):** MQTT or Kafka for sensor/actuator pub-sub
- **Vision:** Fine-tuned CV models served via low-latency inference (e.g., Triton)
- **Time-series storage:** InfluxDB / TimescaleDB
- **Simulation:** Custom digital twin of the glasshouse environment
- **Dashboard:** Operator UI for agent status, KPIs, and approval queue — itself an MCP client

Full rationale in [spec §8](./agentic_ai_vertical_farm_spec.md#8-suggested-tech-stack).

## Safety & human oversight

Routine actions run autonomously; actions with material cost or safety impact require human approval via the Orchestrator gateway before an MCP tool call is forwarded downstream. Every actuator agent exposes an `emergency_stop()` MCP tool, and all `tools/call` invocations are logged with caller identity, inputs, and results for auditability. Details in [spec §7](./agentic_ai_vertical_farm_spec.md#7-human-in-the-loop--safety).

## Key metrics (KPIs)

- Yield per m² per year (target: 2.5x baseline)
- Water usage per kg fruit
- Energy self-sufficiency %
- Synthetic pesticide usage (target: zero)
- Harvest accuracy / damage rate
- Forecast accuracy (predicted vs. actual yield)
- MCP control-plane latency & rejection rate

Full list in [spec §9](./agentic_ai_vertical_farm_spec.md#9-key-performance-indicators).

## Contributing

This is an early-stage specification. Before implementation begins, the spec should be reviewed by domain agronomists, controls engineers, and safety reviewers — see the note at the end of the [full spec](./agentic_ai_vertical_farm_spec.md).

## License

TBD.

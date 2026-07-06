# Specification: Agentic AI System for Autonomous Vertical Farming
**Codename:** *Harvest Orchestrator*
**Inspired by:** Dyson Farming's Hybrid Vertical Growing System (HVGS) — Lincolnshire strawberry glasshouse

---

## 1. Background & Vision

Dyson's glasshouse demonstrates what's possible when heavy engineering, robotics, and AI-based decision support converge: 24m rotating growing wheels, UV robots for mold control, biological pest-control bots, 16 robotic harvesting arms, and an anaerobic digester supplying power, heat, CO2, and fertilizer — all coordinated to deliver a 2.5x yield increase over conventional growing.

This spec generalizes that physical system into a **software agentic AI architecture**: a set of autonomous, cooperating AI agents that continuously sense, decide, and act on a controlled-environment growing facility, with human operators supervising exceptions rather than micromanaging routine operations. Agent capabilities are exposed via a standardized **MCP (Model Context Protocol) server layer**, so any MCP-compatible LLM client can reason over and control the facility through a uniform tool-calling interface.

**Core goal:** Maximize yield, quality, and resource efficiency (light, water, energy, agrochemical-free pest control) while minimizing manual intervention and downtime.

---

## 2. System Scope

| In Scope | Out of Scope |
|---|---|
| Agent architecture & responsibilities | Physical robot hardware design |
| Decision logic, tool/action interfaces | Building/glasshouse construction |
| MCP server layer & tool schemas | Anaerobic digester civil engineering |
| Sensor data ingestion & fusion | Crop genetics/breeding |
| Human-in-the-loop controls & overrides | Retail/supply-chain logistics beyond farm gate |
| Simulation/testing environment | |

---

## 3. High-Level Architecture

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
 │  Rotation  │ │ & Root   │ │ Disease   │ │  & Vision  │ │ Resource  │
 │ MCP Server │ │  Health  │ │MCP Server │ │ MCP Server │ │MCP Server │
 │            │ │MCP Server│ │           │ │            │ │           │
 └────────────┘ └──────────┘ └───────────┘ └────────────┘ └───────────┘
        │            │             │             │            │
        └────────────┴─────────────┴─────────────┴────────────┘
                       Shared Sensor & Actuator Bus
                (IoT sensors, robot controllers, cameras)
                              │
                    ┌─────────────────────┐
                    │  Analytics & Yield   │
                    │  Forecasting Agent   │
                    │  (MCP Server,        │
                    │   cross-cutting)     │
                    └─────────────────────┘
```

Each specialized agent runs its own **MCP server**, exposing its `tools/actions` (§4) as standard MCP tools with typed schemas. The **Orchestrator MCP Server** acts as an MCP *gateway*: it aggregates and re-exposes all sub-agent tools behind a single endpoint, adding safety-gating, priority arbitration, and human-approval workflows before forwarding calls downstream. An MCP client (an LLM-driven reasoning loop, or a human operator's console) talks to the Orchestrator server exclusively — it never calls sub-agent servers directly. All agents also publish state to the shared **Sensor & Actuator Bus** (pub/sub), independent of the MCP control path, for telemetry and monitoring.

---

## 4. Agent Specifications

Each agent below is implemented as an **MCP server** exposing the listed actions as MCP tools (`tools/call`), plus MCP *resources* for read-only state (e.g., current sensor readings) that clients can fetch via `resources/read`.

### 4.1 Orchestrator Agent (MCP Gateway Server)
**Role:** Top-level supervisor and MCP gateway. Arbitrates competing resource demands (e.g., irrigation vs. energy load), sequences tasks, enforces safety envelopes, and escalates anomalies to human operators.

- **Inputs:** Status/health reports from all sub-agent MCP servers; facility-wide KPIs; operator commands.
- **Decisions:** Priority scheduling (e.g., defer non-urgent wheel rotation during a harvest cycle); conflict resolution; emergency shutdown triggers.
- **MCP Tools:** `pause_agent(agent_id)`, `resume_agent(agent_id)`, `broadcast_alert(message, severity)`, `request_human_approval(action, context)`, `set_facility_mode(mode)` [normal / maintenance / emergency].
- **MCP Resources:** `facility://status`, `facility://kpis`, `facility://approval-queue`.
- **Aggregation behavior:** On startup, discovers all downstream MCP servers via config, calls `tools/list` on each, and re-exposes their tools under namespaced prefixes (e.g., `climate.set_rotation_speed`) so an MCP client sees one unified toolset.
- **Escalation triggers:** sensor disagreement beyond threshold, actuator failure, repeated agent action rejection, anomalous yield drop.

### 4.2 Climate & Rotation Agent (MCP Server)
**Role:** Manages the rotating growing-wheel system and glasshouse climate to optimize light exposure, temperature, humidity, and CO2 levels — mirroring the HVGS wheels and LED supplementation.

- **Inputs:** Ambient light sensors, wheel position encoders, temperature/humidity/CO2 sensors, weather forecast feed, digester CO2 output.
- **Decisions:** Wheel rotation speed/schedule; LED supplemental lighting intensity and timing; vent/heating setpoints.
- **MCP Tools:** `set_rotation_speed(wheel_id, rpm)`, `set_led_intensity(zone, level)`, `adjust_vents(zone, position)`.
- **MCP Resources:** `climate://sensors/{zone}`, `climate://wheel-status/{wheel_id}`.
- **Objective function:** Maximize cumulative photosynthetically active radiation (PAR) per plant per day within energy budget.

### 4.3 Irrigation & Root Health Agent (MCP Server)
**Role:** Maintains root-zone health via the continuous irrigation/drainage system.

- **Inputs:** Soil/substrate moisture sensors, drainage flow sensors, nutrient/EC (electrical conductivity) sensors, rainwater tank levels.
- **Decisions:** Irrigation timing/volume per zone; nutrient dosing; drainage valve control.
- **MCP Tools:** `dispense_water(zone, volume)`, `dose_nutrients(zone, mix_id, quantity)`, `open_drain(zone)`.
- **MCP Resources:** `irrigation://moisture/{zone}`, `irrigation://tank-levels`.
- **Safety constraint:** Never exceed max daily water budget; hard-stop on leak-detection sensor trip. Enforced server-side, not just by the calling client.

### 4.4 Pest & Disease Agent (MCP Server)
**Role:** Coordinates UV-emitting mold-control robots and beneficial-insect distributor bots — biological/physical pest control with zero synthetic pesticides.

- **Inputs:** Leaf-surface imaging (mold/mildew detection via CV), pest population sensors/traps, humidity (mold-risk correlate).
- **Decisions:** UV robot patrol routes and dosage/timing (typically nocturnal to avoid plant/fruit exposure risk); beneficial-insect release schedule and location.
- **MCP Tools:** `dispatch_uv_robot(route, dose)`, `release_beneficials(species_id, zone, count)`, `flag_outbreak(zone, severity)`.
- **MCP Resources:** `pest://outbreak-map`, `pest://uv-dose-log/{zone}`.
- **Guardrail:** UV dose capped per plant per week; outbreak beyond threshold auto-escalates to Orchestrator + human agronomist.

### 4.5 Harvest & Vision Agent (MCP Server)
**Role:** Runs the robotic arm fleet that identifies and picks ripe fruit, replicating the 16-arm harvesting system.

- **Inputs:** Multi-camera vision feed (ripeness classification via CV model), robotic arm telemetry, throughput targets.
- **Decisions:** Which fruit to pick now vs. defer; arm task allocation/routing to avoid collisions; reject damaged fruit.
- **MCP Tools:** `pick_fruit(arm_id, coordinates)`, `route_arm(arm_id, path)`, `log_harvest(zone, count, grade)`.
- **MCP Resources:** `harvest://arm-status/{arm_id}`, `harvest://daily-totals`.
- **Quality gate:** Confidence threshold on ripeness classifier before pick; low-confidence cases flagged for a secondary check.

### 4.6 Energy & Resource Agent (MCP Server)
**Role:** Manages the anaerobic digester and the closed-loop energy/fertilizer cycle (electricity, heat, CO2, digestate).

- **Inputs:** Digester feedstock levels, gas output rate, electricity demand forecast (from Climate Agent), heat demand, digestate storage levels.
- **Decisions:** Feedstock loading schedule; power routing (glasshouse vs. grid export); digestate application scheduling to fields.
- **MCP Tools:** `load_feedstock(quantity)`, `route_power(destination, kw)`, `schedule_digestate_application(field_id, volume)`.
- **MCP Resources:** `energy://digester-status`, `energy://power-flows`.
- **Objective function:** Meet glasshouse energy/heat/CO2 demand at minimum feedstock cost; maximize self-sufficiency.

### 4.7 Analytics & Yield Forecasting Agent (MCP Server, cross-cutting)
**Role:** Continuously models expected yield, detects anomalies across all agents' data, and feeds forecasts back into the Orchestrator's scheduling decisions.

- **Inputs:** Aggregated historical + real-time data from all agents (via bus subscription, not MCP).
- **Outputs:** Yield forecasts, efficiency reports, anomaly alerts, A/B experiment results (e.g., testing rotation speed variants).
- **MCP Tools:** `generate_forecast_report()`, `flag_anomaly(metric, zone, deviation)`, `propose_experiment(hypothesis)`.
- **MCP Resources:** `analytics://forecast/latest`, `analytics://anomalies/active`.

---

## 5. MCP Server Architecture

### 5.1 Rationale
Exposing each agent as an MCP server standardizes how any reasoning client (an LLM, a human console, a third-party integration) discovers and invokes farm capabilities — without hardcoding integrations per agent. This mirrors how Claude and other MCP clients connect to external tools generically, rather than through bespoke APIs per subsystem.

### 5.2 Topology
- **Gateway pattern:** The Orchestrator runs as an MCP server that itself acts as a client to the six downstream agent MCP servers, aggregating their tools/resources into one namespaced endpoint. This is the single point of contact for external MCP clients.
- **Direct-connect option (advanced/debug only):** Individual agent MCP servers can also be exposed directly for local testing, bypassing the gateway — but production traffic always routes through the Orchestrator for safety-gating.

### 5.3 Transport
- **Local/dev:** stdio transport for each agent server during simulation (Phase 0).
- **Production:** Streamable HTTP transport, with the Orchestrator server reachable at a stable internal endpoint (e.g., `https://orchestrator.harvest.internal/mcp`) and downstream agent servers on an internal network segment not exposed externally.

### 5.4 Tool Naming & Namespacing
All tools are namespaced by agent to avoid collisions once aggregated by the gateway:

| Agent | Tool namespace prefix | Example |
|---|---|---|
| Climate & Rotation | `climate.*` | `climate.set_rotation_speed` |
| Irrigation & Root Health | `irrigation.*` | `irrigation.dispense_water` |
| Pest & Disease | `pest.*` | `pest.dispatch_uv_robot` |
| Harvest & Vision | `harvest.*` | `harvest.pick_fruit` |
| Energy & Resource | `energy.*` | `energy.load_feedstock` |
| Analytics | `analytics.*` | `analytics.generate_forecast_report` |
| Orchestrator (native) | `orchestrator.*` | `orchestrator.set_facility_mode` |

### 5.5 Example Tool Schema
```json
{
  "name": "irrigation.dispense_water",
  "description": "Dispense a specified volume of water to an irrigation zone.",
  "inputSchema": {
    "type": "object",
    "properties": {
      "zone": { "type": "string", "description": "Zone identifier, e.g. 'wheel-3-tier-2'" },
      "volume_liters": { "type": "number", "minimum": 0, "maximum": 50 }
    },
    "required": ["zone", "volume_liters"]
  }
}
```

### 5.6 Authorization & Safety Gating
- Every tool call passing through the Orchestrator gateway is checked against the **safety envelope** defined per agent (§6) before being forwarded downstream — the gateway can reject or hold a call pending `request_human_approval()`.
- MCP servers authenticate clients (OAuth2 client-credentials for service-to-service; operator SSO for the dashboard) — no anonymous tool calls in production.
- All `tools/call` invocations and their results are logged as part of the audit trail (§6), tagged with the calling client's identity.

### 5.7 Resources vs. Tools
- **Resources** (`resources/read`) are used for read-only state (sensor snapshots, status, logs) — cheap, side-effect-free, cacheable.
- **Tools** (`tools/call`) are used for anything that changes physical or system state (dispensing water, moving a robot arm, changing facility mode) and are the only calls subject to safety-gating and approval workflows.

---

## 6. Data & Sensor Inputs (Summary)

| Category | Examples |
|---|---|
| Light | PAR sensors, wheel position encoders, LED status |
| Climate | Temp, humidity, CO2 ppm, vent position |
| Water/Nutrients | Moisture, EC, drainage flow, tank levels |
| Vision | RGB + multispectral cameras (ripeness, mold, pest detection) |
| Robotics telemetry | Arm position/force feedback, UV robot location/dose log |
| Energy | Digester gas output, feedstock levels, power meters |
| External | Weather forecast API, market demand signals |

Note: sensor data flows over the **Sensor & Actuator Bus** (MQTT/Kafka), not MCP — MCP is reserved for the tool-calling/control-plane path described in §5. Agents translate raw bus telemetry into MCP resources for client consumption.

---

## 7. Human-in-the-Loop & Safety

- **Tiered autonomy:** Routine actions (irrigation cycles, rotation, standard harvesting) run fully autonomously. Actions with material cost/safety impact (digester feedstock changes, outbreak response, hardware faults) require Orchestrator-mediated human approval before the MCP gateway forwards the call.
- **Kill switches:** Every physical actuator agent exposes an immediate `emergency_stop()` MCP tool callable by the Orchestrator or a human operator dashboard.
- **Audit trail:** Every MCP `tools/call` is logged with caller identity, inputs, reasoning summary (if from an LLM client), and result, for traceability and agronomist review.
- **Explainability:** Analytics Agent must be able to answer "why did the system do X?" queries from logs in natural language for operator trust-building.

---

## 8. Suggested Tech Stack

| Layer | Options |
|---|---|
| Agent framework | LangGraph / AutoGen / custom orchestration on top of an LLM for reasoning agents; deterministic control loops for hard real-time actuator control |
| Control-plane protocol | MCP (Model Context Protocol) — one server per agent, aggregated by an Orchestrator MCP gateway server |
| MCP SDKs | Official Python or TypeScript MCP SDKs for server/client implementation |
| Messaging bus | MQTT or Kafka for sensor/actuator pub-sub (telemetry plane, separate from MCP control plane) |
| Vision models | Fine-tuned CV models (ripeness, mold, pest ID) served via a low-latency inference server (e.g., Triton) |
| Time-series storage | InfluxDB / TimescaleDB for sensor history |
| Digital twin/simulation | A simulated glasshouse environment for safe agent training/testing before deployment |
| Dashboard | Operator UI showing agent status, KPIs, and approval queue; itself an MCP client |

---

## 9. Key Performance Indicators

- Yield per m² per year (target: 2.5x baseline, matching HVGS benchmark)
- Water usage per kg fruit
- Energy self-sufficiency % (digester-supplied vs. grid)
- Pesticide/synthetic chemical usage (target: zero)
- Harvest accuracy (ripe-fruit capture rate, damage rate)
- Mean time between human interventions
- Forecast accuracy (predicted vs. actual yield)
- MCP tool-call latency & error/rejection rate (control-plane health)

---

## 10. Phased Rollout Plan

1. **Phase 0 — Simulation:** Build digital twin; stand up MCP servers (stdio transport) for each agent against the simulated environment; train/validate agents against historical Dyson-style benchmarks.
2. **Phase 1 — Single-zone pilot:** Deploy Climate & Irrigation MCP servers on one wheel/zone behind the Orchestrator gateway, with human override on every action.
3. **Phase 2 — Add Pest & Harvest Agents:** Introduce vision-based agent MCP servers once baseline climate/irrigation loop is stable.
4. **Phase 3 — Energy Agent integration:** Close the loop with digester-based power/heat/CO2 management; move gateway to production HTTP transport.
5. **Phase 4 — Full autonomy with exception-based human oversight:** Orchestrator gateway manages all agents; humans review only flagged exceptions and weekly analytics reports.

---

## 11. Risks & Mitigations

| Risk | Mitigation |
|---|---|
| Vision model misclassifies ripeness/disease | Confidence thresholds + human spot-check sampling |
| Agent conflict (e.g., irrigation vs. energy draw) | Orchestrator arbitration with explicit priority rules |
| Sensor failure/drift | Redundant sensors + anomaly detection cross-checks |
| Over-automation reducing agronomist trust | Explainability logs + gradual autonomy rollout |
| Digester supply variability affecting climate control | Grid-power fallback with automatic failover |
| MCP gateway becomes a single point of failure | Health-checked hot standby gateway instance; downstream agents fail safe (hold state) if gateway is unreachable |
| Malicious or malformed tool calls reaching actuators | Server-side schema validation + safety envelope checks on every `tools/call`, independent of client-side checks |

---

*This specification is a starting framework and should be refined with domain agronomists, controls engineers, and safety reviewers before implementation.*

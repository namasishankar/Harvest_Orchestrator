# Harvest Orchestrator — Setup & Deployment

This guide covers installing, running, and deploying the Harvest Orchestrator
simulation (all seven MCP servers + gateway + operator console + autonomous
control loop). It is a **simulation** — there is no physical hardware — so
"deployment" means running the control plane as a service that MCP clients
(including Claude) can connect to.

- [1. Prerequisites](#1-prerequisites)
- [2. Install](#2-install)
- [3. Verify](#3-verify)
- [4. Run locally (stdio)](#4-run-locally-stdio)
- [5. Connect an MCP client](#5-connect-an-mcp-client)
- [6. Run over HTTP](#6-run-over-http)
- [7. Production deployment](#7-production-deployment)
- [8. Configuration reference](#8-configuration-reference)
- [9. Operations runbook](#9-operations-runbook)
- [10. Troubleshooting](#10-troubleshooting)

---

## 1. Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Python | ≥ 3.12 | pinned to 3.12 in `.python-version` |
| [uv](https://docs.astral.sh/uv/) | ≥ 0.5 | manages the venv + lockfile |
| git | any | to clone |
| OS | Linux / macOS | uses stdio + local TCP; Windows works via WSL |

Install uv (if needed):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

No external services (databases, brokers) are required — the whole world
(state, telemetry bus, approval queue, audit log) lives in a single local
SQLite file.

---

## 2. Install

```bash
git clone <your-repo-url> Kaggle-Project
cd Kaggle-Project
uv sync                 # creates .venv and installs mcp + pydantic (+ dev tools)
```

For a runtime-only install (no test tooling), use `uv sync --no-dev`.

---

## 3. Verify

```bash
uv run pytest -q         # 120 tests should pass in a few seconds
```

If the suite is green, the install is good.

---

## 4. Run locally (stdio)

The default transport is stdio: the gateway spawns all six agent servers as
subprocesses and shares one simulated world with them.

```bash
# Advance the simulated facility a few ticks (seeds world.db in the cwd)
uv run python -m sim.run --reset --ticks 20

# Operator console — spawns the whole stack and drops into an interactive prompt
uv run python -m dashboard.app
#   commands: refresh | approve <id> | reject <id> | mode <normal|maintenance|emergency>
#             pause <agent> | resume <agent> | alert <severity> <msg> | stop | quit

# One-shot operator snapshot (no prompt)
uv run python -m dashboard.app --once

# Autonomous control loop (Phase 4) — runs the farm on its own, escalating exceptions
uv run python -m orchestrator.autonomy --ticks 24
```

All of these share `world.db` in the working directory (override with
`HARVEST_WORLD_DB`). Delete it to reset, or use `sim.run --reset`.

---

## 5. Connect an MCP client

### Claude Desktop / any stdio MCP client

Add the gateway as an MCP server. It runs over stdio and spawns the agents itself:

```json
{
  "mcpServers": {
    "harvest-orchestrator": {
      "command": "uv",
      "args": ["run", "python", "-m", "orchestrator.gateway"],
      "cwd": "/absolute/path/to/Kaggle-Project"
    }
  }
}
```

The client will see one unified, namespaced toolset (`climate.*`, `irrigation.*`,
…, `orchestrator.*`) and the `facility://` resources.

### HTTP MCP client

Point the client at the gateway's Streamable HTTP endpoint (see §6) — e.g.
`http://<host>:8800/mcp` — sending `Authorization: Bearer <token>` when a token
is configured.

---

## 6. Run over HTTP

Bring up the full stack as HTTP services on one host:

```bash
uv run python -m harvest_common.run_http
# → agent climate      → http://127.0.0.1:8801/mcp
#   ... (6 agents on 8801–8806)
#   Gateway ready at http://127.0.0.1:8800/mcp  (auth: none)
```

Each agent is its own Streamable HTTP server on an internal port; the gateway
connects to them as an MCP client and re-exposes the aggregated, safety-gated
toolset on the gateway port. Run a **single** agent over HTTP with
`uv run python -m harvest_common.launch climate --port 8801`.

Enable authentication (recommended for anything non-local):

```bash
export HARVEST_API_TOKEN="$(openssl rand -hex 24)"
uv run python -m harvest_common.run_http        # gateway now requires the bearer token
```

---

## 7. Production deployment

The recommended topology matches the spec (§5.3): **agents bound to localhost,
the gateway behind a TLS-terminating reverse proxy**, with a bearer token
required on the gateway.

### 7a. Configuration

Create an env file, e.g. `/etc/harvest/harvest.env`:

```ini
HARVEST_HTTP_HOST=127.0.0.1
HARVEST_GATEWAY_PORT=8800
HARVEST_AGENT_BASE_PORT=8801
HARVEST_WORLD_DB=/var/lib/harvest/world.db
HARVEST_API_TOKEN=replace-with-a-long-random-secret
```

### 7b. systemd (single unit runs the whole stack)

`run_http` supervises the agents and the gateway in one process group, so one
unit is enough. `/etc/systemd/system/harvest-orchestrator.service`:

```ini
[Unit]
Description=Harvest Orchestrator (MCP control plane)
After=network.target

[Service]
Type=simple
User=harvest
WorkingDirectory=/opt/harvest/Kaggle-Project
EnvironmentFile=/etc/harvest/harvest.env
ExecStart=/usr/bin/uv run python -m harvest_common.run_http
Restart=on-failure
RestartSec=3
# world.db location must be writable by the service user
StateDirectory=harvest

[Install]
WantedBy=multi-user.target
```

```bash
sudo useradd -r -s /usr/sbin/nologin harvest
sudo mkdir -p /var/lib/harvest && sudo chown harvest /var/lib/harvest
sudo systemctl daemon-reload
sudo systemctl enable --now harvest-orchestrator
sudo journalctl -u harvest-orchestrator -f
```

### 7c. TLS reverse proxy (only the gateway is public)

Expose **only** the gateway (`8800`); keep the agent ports (`8801–8806`) on
localhost. Example Caddy config:

```
orchestrator.harvest.example.com {
    reverse_proxy 127.0.0.1:8800
}
```

Or nginx:

```nginx
server {
    listen 443 ssl;
    server_name orchestrator.harvest.example.com;
    # ssl_certificate / ssl_certificate_key ...
    location /mcp {
        proxy_pass http://127.0.0.1:8800/mcp;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_buffering off;          # Streamable HTTP needs unbuffered streaming
        proxy_read_timeout 3600s;
    }
}
```

Clients then connect to `https://orchestrator.harvest.example.com/mcp` with
`Authorization: Bearer <HARVEST_API_TOKEN>`.

### 7d. Docker

A `Dockerfile` and `.dockerignore` are included. Build and run:

```bash
docker build -t harvest-orchestrator .
docker run --rm -p 8800:8800 \
  -e HARVEST_API_TOKEN=your-secret \
  -v harvest-data:/data \
  harvest-orchestrator
```

Only port `8800` (the gateway) is published; the agent ports stay inside the
container. `world.db` persists in the `harvest-data` volume (`/data/world.db`).
Put a TLS proxy (§7c) in front for public exposure.

### 7e. Persistence & backup

State is a single SQLite file (`HARVEST_WORLD_DB`, default `./world.db`). Back it
up with a consistent snapshot:

```bash
sqlite3 /var/lib/harvest/world.db ".backup '/backups/world-$(date +%F).db'"
```

To reset the facility: stop the service, delete `world.db*` (the `-wal`/`-shm`
sidecars too), restart (it reseeds), or run `uv run python -m sim.run --reset`.

### 7f. High availability

The gateway is a single point of failure. A health-checked hot-standby is
**scaffolded but not implemented** (`orchestrator/standby.py`, spec §11). For now
rely on `Restart=on-failure` (systemd) or the container orchestrator's restart
policy; the world persists in SQLite, so a restart resumes cleanly.

---

## 8. Configuration reference

All configuration is via environment variables.

| Variable | Default | Purpose |
|---|---|---|
| `HARVEST_WORLD_DB` | `./world.db` | SQLite file backing the shared world (state, bus, approvals, audit) |
| `HARVEST_HTTP_HOST` | `127.0.0.1` | Bind host for agent + gateway HTTP servers |
| `HARVEST_GATEWAY_PORT` | `8800` | Gateway Streamable HTTP port |
| `HARVEST_AGENT_BASE_PORT` | `8801` | First agent port; agents use base…base+5 |
| `HARVEST_API_TOKEN` | *(unset)* | If set, gateway requires `Authorization: Bearer <token>` |
| `HARVEST_AUTH_MODE` | `token` if token set, else `none` | `none` \| `token` \| `oauth2`* \| `sso`* |

\* `oauth2` / `sso` are **scaffolded stubs** — selecting them makes the gateway
answer `501`. The following are also scaffolded stubs (default to the functional
in-process behavior; see README → *Scaffolded features*):

| Variable | Default | Stub options |
|---|---|---|
| `HARVEST_TELEMETRY_BACKEND` | `inprocess` | `mqtt`, `kafka` |
| `HARVEST_TSDB_BACKEND` | `none` | `influxdb`, `timescaledb` |
| `HARVEST_VISION_BACKEND` | `deterministic` | `triton` |
| `HARVEST_REASONING_BACKEND` | `deterministic-policy` | `langgraph` |
| `HARVEST_ENFORCE_NOCTURNAL_UV` | *(off)* | `1` (not wired into the pest agent) |

---

## 9. Operations runbook

- **Approve/deny actions.** Material actions (feedstock loads, outbreak
  response) are held in the approval queue. Resolve them from the console
  (`approve <id>` / `reject <id>`) or via the `orchestrator.resolve_approval`
  tool. Read the queue at `facility://approval-queue`.
- **Facility mode.** `mode maintenance` forces every actuator action to require
  approval; `mode emergency` blocks all non-emergency actuation. Return to
  `mode normal` to clear latched emergency stops.
- **Kill switch.** `stop` in the console (or `orchestrator.emergency_stop_all`)
  sets emergency mode and stops every actuator agent.
- **Monitor KPIs.** Read `facility://kpis` — water use, water-per-kg,
  energy self-sufficiency, harvest damage rate, control-plane call volume +
  rejection rate, human-intervention count, pending approvals.
- **Explain a decision.** Call `analytics.explain("<agent|tool|zone>")` for a
  natural-language summary of recent control-plane actions from the audit log.
- **Audit.** Every `tools/call` is logged (caller, args, result, decision) in the
  `audit` table of `world.db`.

---

## 10. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `ModuleNotFoundError: mcp` | run inside the venv — prefix commands with `uv run`, and run from the repo root |
| `agent '<x>' failed to start on port …` | port already in use — change `HARVEST_AGENT_BASE_PORT` / `HARVEST_GATEWAY_PORT`, or free the port |
| HTTP client gets `401` | `HARVEST_API_TOKEN` is set — send `Authorization: Bearer <token>` |
| HTTP client gets `501` | `HARVEST_AUTH_MODE` is `oauth2`/`sso` (scaffolded stub) — use `token` or unset it |
| `307` redirect loops in a custom HTTP client | the endpoint is `/mcp`; enable follow-redirects (the official MCP client does this automatically) |
| Stale/odd facility state | reset with `sim.run --reset` or delete `world.db*` while the service is stopped |
| Want a clean slate in tests | tests use isolated temp DBs automatically; no action needed |
```

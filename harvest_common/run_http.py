"""Bring up the whole facility over HTTP: six agent servers + the gateway.

    uv run python -m harvest_common.run_http

Spawns each agent as its own Streamable HTTP server on its internal port, waits
for them to accept connections, then starts the Orchestrator gateway (which
connects to them as an MCP client and serves the aggregated toolset at
http://<host>:<gateway-port>/mcp). Ctrl-C tears everything down.
"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time

from harvest_common.config import AGENTS, GATEWAY_PORT, HTTP_HOST
from sim.twin import GlasshouseTwin
from sim.world import World, default_db_path


def _wait_port(host: str, port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex((host, port)) == 0:
                return True
        time.sleep(0.2)
    return False


def main() -> None:
    db = default_db_path()
    env = {**os.environ, "HARVEST_WORLD_DB": db}
    GlasshouseTwin(World(db)).seed()

    procs: list[subprocess.Popen] = []
    try:
        for spec in AGENTS:
            p = subprocess.Popen(
                [sys.executable, "-m", "harvest_common.launch", spec.key], env=env, cwd=os.getcwd()
            )
            procs.append(p)
        for spec in AGENTS:
            if not _wait_port(HTTP_HOST, spec.port):
                print(f"agent '{spec.key}' failed to start on port {spec.port}", file=sys.stderr)
                return
            print(f"  agent {spec.key:11} → http://{HTTP_HOST}:{spec.port}/mcp", flush=True)

        gateway = subprocess.Popen(
            [sys.executable, "-m", "orchestrator.gateway", "--http"], env=env, cwd=os.getcwd()
        )
        procs.append(gateway)
        _wait_port(HTTP_HOST, GATEWAY_PORT)
        print(f"\nGateway ready at http://{HTTP_HOST}:{GATEWAY_PORT}/mcp  (Ctrl-C to stop)", flush=True)
        gateway.wait()
    except KeyboardInterrupt:
        print("\nshutting down", flush=True)
    finally:
        for p in procs:
            p.send_signal(signal.SIGINT)
        for p in procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    main()

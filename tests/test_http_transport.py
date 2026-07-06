"""Integration tests for the production Streamable HTTP transport (spec §5.3).

These spawn real HTTP server processes (agents, and the full stack behind the
gateway) and drive them through a real MCP HTTP ClientSession. Slower than the
in-process tests, but they exercise the actual production wire path.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time

import pytest
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from sim.twin import GlasshouseTwin
from sim.world import World


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_port(port: int, timeout: float = 25.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.2)
    return False


def _stop(proc: subprocess.Popen) -> None:
    proc.send_signal(signal.SIGINT)
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()


def _seeded_env(tmp_path, **extra) -> tuple[dict, str]:
    db = str(tmp_path / "world.db")
    GlasshouseTwin(World(db)).seed()
    env = {**os.environ, "HARVEST_WORLD_DB": db, "PYTHONPATH": os.getcwd(), **extra}
    return env, db


async def test_single_agent_over_http(tmp_path):
    env, db = _seeded_env(tmp_path)
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "harvest_common.launch", "climate", "--port", str(port)],
        env=env, cwd=os.getcwd(),
    )
    try:
        assert _wait_port(port), "agent HTTP server did not start"
        async with streamable_http_client(f"http://127.0.0.1:{port}/mcp") as (r, w, _):
            async with ClientSession(r, w) as sess:
                await sess.initialize()
                names = {t.name for t in (await sess.list_tools()).tools}
                assert "set_led_intensity" in names
                res = await sess.call_tool("set_led_intensity", {"zone": "wheel-1-tier-1", "level": 42})
                assert res.isError is False
                body = json.loads((await sess.read_resource("climate://sensors/wheel-1-tier-1")).contents[0].text)
                assert body["led_level"] == 42
        # state persisted to the shared world
        assert World(db).get("climate")["zones"]["wheel-1-tier-1"]["led_level"] == 42
    finally:
        _stop(proc)


async def test_full_stack_over_http(tmp_path):
    base = _free_port()
    gw = _free_port()
    while base <= gw <= base + 5:  # keep the gateway port out of the agent range
        gw = _free_port()
    env, db = _seeded_env(
        tmp_path,
        HARVEST_HTTP_HOST="127.0.0.1",
        HARVEST_AGENT_BASE_PORT=str(base),
        HARVEST_GATEWAY_PORT=str(gw),
    )
    proc = subprocess.Popen(
        [sys.executable, "-m", "harvest_common.run_http"], env=env, cwd=os.getcwd()
    )
    try:
        assert _wait_port(gw, timeout=40), "gateway HTTP endpoint did not come up"
        async with streamable_http_client(f"http://127.0.0.1:{gw}/mcp") as (r, w, _):
            async with ClientSession(r, w) as sess:
                await sess.initialize()
                names = {t.name for t in (await sess.list_tools()).tools}
                # aggregated, namespaced toolset served over HTTP
                assert "climate.set_led_intensity" in names
                assert "orchestrator.emergency_stop_all" in names
                # routine call forwarded downstream over HTTP
                res = await sess.call_tool("climate.set_led_intensity", {"zone": "wheel-1-tier-1", "level": 33})
                assert res.isError is False
                # material call safety-gated by the gateway
                held = await sess.call_tool("energy.load_feedstock", {"quantity": 10})
                payload = held.structuredContent or json.loads(held.content[0].text)
                assert payload["status"] == "pending_approval"
        assert World(db).get("climate")["zones"]["wheel-1-tier-1"]["led_level"] == 33
    finally:
        _stop(proc)


async def test_gateway_requires_auth_token_when_set(tmp_path):
    """§5.6: with HARVEST_API_TOKEN set, anonymous calls are rejected."""
    base = _free_port()
    gw = _free_port()
    while base <= gw <= base + 5:
        gw = _free_port()
    token = "s3cret-token"
    env, _ = _seeded_env(
        tmp_path,
        HARVEST_HTTP_HOST="127.0.0.1",
        HARVEST_AGENT_BASE_PORT=str(base),
        HARVEST_GATEWAY_PORT=str(gw),
        HARVEST_API_TOKEN=token,
    )
    proc = subprocess.Popen([sys.executable, "-m", "harvest_common.run_http"], env=env, cwd=os.getcwd())
    url = f"http://127.0.0.1:{gw}/mcp"
    try:
        import httpx

        assert _wait_port(gw, timeout=40)
        # no token -> rejected (401)
        with pytest.raises(Exception):
            async with httpx.AsyncClient(follow_redirects=True) as hc:
                async with streamable_http_client(url, http_client=hc) as (r, w, _):
                    async with ClientSession(r, w) as sess:
                        await sess.initialize()
        # correct token -> allowed
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {token}"}, follow_redirects=True
        ) as hc:
            async with streamable_http_client(url, http_client=hc) as (r, w, _):
                async with ClientSession(r, w) as sess:
                    await sess.initialize()
                    names = {t.name for t in (await sess.list_tools()).tools}
                    assert "climate.set_led_intensity" in names
    finally:
        _stop(proc)

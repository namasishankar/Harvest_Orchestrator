"""Operator dashboard app: render facility state and drive the approval queue.

Run the whole simulated facility behind the gateway and open an operator console:

    uv run python -m dashboard.app            # interactive console
    uv run python -m dashboard.app --once      # print one snapshot and exit

Interactive commands:
    refresh                 re-fetch and redraw
    approve <id> [note]     approve a pending request (executes it downstream)
    reject  <id> [note]     reject a pending request
    mode <normal|maintenance|emergency>
    pause <agent> / resume <agent>
    alert <severity> <message>
    stop                    emergency-stop all actuators (kill switch)
    quit
"""

from __future__ import annotations

import argparse
import os
import sys
from contextlib import AsyncExitStack

from dashboard.client import GatewayClient

MODE_BADGE = {"normal": "● NORMAL", "maintenance": "◐ MAINTENANCE", "emergency": "✖ EMERGENCY"}


def render_snapshot(status: dict, kpis: dict, approvals: list[dict], tool_count: int) -> str:
    mode = status.get("mode", "?")
    lines = []
    lines.append("=" * 62)
    lines.append("  HARVEST ORCHESTRATOR — Operator Console")
    lines.append("=" * 62)
    lines.append(f"  Mode: {MODE_BADGE.get(mode, mode):16}   Tick: {status.get('tick', 0):<8} Tools: {tool_count}")
    paused = [a for a, p in status.get("paused", {}).items() if p]
    agents = status.get("agents", [])
    agent_line = ", ".join(
        (f"[{a}]" if a in paused else a) for a in agents
    )
    lines.append(f"  Agents: {agent_line}")
    if paused:
        lines.append(f"  PAUSED: {', '.join(paused)}")
    lines.append("-" * 62)
    lines.append("  KPIs")
    for k, v in kpis.items():
        lines.append(f"    {k:32} {v}")
    lines.append("-" * 62)
    lines.append(f"  Approval queue ({len(approvals)} pending)")
    if not approvals:
        lines.append("    (empty)")
    for a in approvals:
        ctx = a.get("context", {})
        tool = ctx.get("tool", a.get("action", "?"))
        reason = ctx.get("reason", "")
        lines.append(f"    #{a['id']:<3} {tool:32} {reason}")
    lines.append("=" * 62)
    return "\n".join(lines)


async def snapshot(client: GatewayClient) -> str:
    status = await client.facility_status()
    kpis = await client.kpis()
    approvals = await client.approvals()
    names = await client.tool_names()
    return render_snapshot(status, kpis, approvals, len(names))


async def handle_command(client: GatewayClient, line: str) -> str:
    """Execute one operator command; returns a short result message."""
    parts = line.split()
    if not parts:
        return ""
    cmd, rest = parts[0], parts[1:]
    try:
        if cmd in ("refresh", "r"):
            return await snapshot(client)
        if cmd == "approve":
            out = await client.approve(int(rest[0]), " ".join(rest[1:]))
            return f"approved #{rest[0]}: executed={out.get('executed')} result={out.get('result')}"
        if cmd == "reject":
            out = await client.reject(int(rest[0]), " ".join(rest[1:]))
            return f"rejected #{rest[0]}: {out.get('status')}"
        if cmd == "mode":
            out = await client.set_mode(rest[0])
            return f"mode -> {out.get('mode', out.get('error'))}"
        if cmd == "pause":
            return f"paused {(await client.pause_agent(rest[0])).get('paused')}"
        if cmd == "resume":
            return f"resumed {(await client.resume_agent(rest[0])).get('resumed')}"
        if cmd == "alert":
            await client.broadcast(" ".join(rest[1:]), rest[0])
            return "alert broadcast"
        if cmd == "stop":
            out = await client.emergency_stop_all()
            return f"EMERGENCY STOP — stopped: {out.get('stopped')}"
        if cmd in ("quit", "q", "exit"):
            return "__quit__"
        return f"unknown command: {cmd}"
    except (IndexError, ValueError) as exc:
        return f"bad arguments for '{cmd}': {exc}"


async def _connect_and_run(once: bool) -> None:
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    from sim.world import default_db_path

    env = {**os.environ, "HARVEST_WORLD_DB": default_db_path()}
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "orchestrator.gateway"], env=env, cwd=os.getcwd()
    )
    async with AsyncExitStack() as stack:
        read, write = await stack.enter_async_context(stdio_client(params))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        client = GatewayClient(session)
        print(await snapshot(client))
        if once:
            return
        import anyio

        while True:
            line = (await anyio.to_thread.run_sync(lambda: input("\nharvest> "))).strip()
            msg = await handle_command(client, line)
            if msg == "__quit__":
                break
            if msg:
                print(msg)


def main() -> None:
    import anyio

    parser = argparse.ArgumentParser(description="Harvest Orchestrator operator dashboard")
    parser.add_argument("--once", action="store_true", help="print one snapshot and exit")
    args = parser.parse_args()
    anyio.run(_connect_and_run, args.once)


if __name__ == "__main__":
    main()

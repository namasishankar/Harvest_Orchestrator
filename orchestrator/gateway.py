"""Orchestrator MCP gateway server (spec §4.1, §5).

Acts as the single point of contact for external MCP clients. It:

* discovers each downstream agent and re-exposes their tools under namespaced
  prefixes (``climate.set_rotation_speed``, ...) — spec §4.1 aggregation, §5.4;
* safety-gates every ``tools/call`` against the tool's risk tier and the current
  facility mode, rejecting or holding calls for human approval (spec §5.6, §7);
* adds native ``orchestrator.*`` supervisory tools and ``facility://`` resources;
* audits every call through the shared world (spec §5.6, §7).

The gateway is transport-agnostic over its downstreams (in-process for tests,
stdio subprocesses for the production-faithful run — see ``downstream.py``).
"""

from __future__ import annotations

import json
from contextlib import AsyncExitStack

from mcp import types
from mcp.server.lowlevel import Server

from harvest_common.config import AGENTS
from harvest_common.safety import ALLOW, APPROVAL, REJECT, evaluate_gate
from orchestrator.downstream import Downstream
from sim.world import World

FACILITY_MODES = {"normal", "maintenance", "emergency"}
REJECT_ESCALATION_THRESHOLD = 3  # consecutive rejections from one agent before escalating (spec §4.1)


def _obj(prop: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": prop, "required": required}


# Native orchestrator.* tools (spec §4.1). Names are pre-namespaced.
NATIVE_TOOLS: list[types.Tool] = [
    types.Tool(
        name="orchestrator.pause_agent",
        description="Pause a downstream agent; the gateway will reject its tool calls until resumed.",
        inputSchema=_obj({"agent_id": {"type": "string"}}, ["agent_id"]),
        _meta={"risk": "routine", "agent": "orchestrator"},
    ),
    types.Tool(
        name="orchestrator.resume_agent",
        description="Resume a previously paused agent.",
        inputSchema=_obj({"agent_id": {"type": "string"}}, ["agent_id"]),
        _meta={"risk": "routine", "agent": "orchestrator"},
    ),
    types.Tool(
        name="orchestrator.broadcast_alert",
        description="Broadcast an operator alert onto the telemetry bus.",
        inputSchema=_obj(
            {"message": {"type": "string"}, "severity": {"type": "string", "enum": ["info", "warning", "critical"]}},
            ["message", "severity"],
        ),
        _meta={"risk": "routine", "agent": "orchestrator"},
    ),
    types.Tool(
        name="orchestrator.request_human_approval",
        description="Queue an action for human approval and return its approval id.",
        inputSchema=_obj({"action": {"type": "string"}, "context": {"type": "object"}}, ["action"]),
        _meta={"risk": "routine", "agent": "orchestrator"},
    ),
    types.Tool(
        name="orchestrator.set_facility_mode",
        description="Set facility mode: normal | maintenance | emergency.",
        inputSchema=_obj({"mode": {"type": "string", "enum": sorted(FACILITY_MODES)}}, ["mode"]),
        _meta={"risk": "material", "agent": "orchestrator"},
    ),
    types.Tool(
        name="orchestrator.list_approvals",
        description="List pending human-approval requests.",
        inputSchema=_obj({}, []),
        _meta={"risk": "routine", "agent": "orchestrator"},
    ),
    types.Tool(
        name="orchestrator.resolve_approval",
        description="Approve or reject a pending request; approved actions are executed downstream.",
        inputSchema=_obj(
            {
                "approval_id": {"type": "integer"},
                "decision": {"type": "string", "enum": ["approved", "rejected"]},
                "note": {"type": "string"},
            },
            ["approval_id", "decision"],
        ),
        _meta={"risk": "material", "agent": "orchestrator"},
    ),
    types.Tool(
        name="orchestrator.emergency_stop_all",
        description="Kill switch: set emergency mode and emergency-stop every actuator agent (spec §7).",
        inputSchema=_obj({}, []),
        _meta={"risk": "material", "agent": "orchestrator"},
    ),
]

FACILITY_RESOURCES = [
    types.Resource(uri="facility://status", name="Facility status", mimeType="application/json"),
    types.Resource(uri="facility://kpis", name="Facility KPIs", mimeType="application/json"),
    types.Resource(uri="facility://approval-queue", name="Approval queue", mimeType="application/json"),
]


def _result(obj, is_error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(obj))],
        structuredContent=obj if isinstance(obj, dict) else None,
        isError=is_error,
    )


def _summarize(content: list) -> dict:
    for c in content:
        text = getattr(c, "text", None)
        if text is not None:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"text": text}
    return {}


class Orchestrator:
    def __init__(self, world: World, downstreams: dict[str, Downstream]):
        self.world = world
        self.downstreams = downstreams
        self.server = Server("Harvest Orchestrator")
        self._tools: list[types.Tool] = []
        self._route: dict[str, tuple[Downstream, str, str]] = {}  # nsname -> (ds, bare, risk)
        self._reject_streak: dict[str, int] = {}  # per-agent consecutive rejections (spec §4.1)
        self._register_handlers()

    # -- discovery / aggregation (spec §4.1) ------------------------------
    async def refresh(self) -> None:
        tools = list(NATIVE_TOOLS)
        route: dict[str, tuple[Downstream, str, str]] = {}
        for prefix, ds in self.downstreams.items():
            for t in await ds.tools():
                ns = f"{prefix}.{t.name}"
                meta = dict(t.meta or {})
                tools.append(
                    types.Tool(name=ns, description=t.description, inputSchema=t.inputSchema, _meta=meta)
                )
                route[ns] = (ds, t.name, meta.get("risk", "routine"))
        self._tools = tools
        self._route = route

    def _facility(self) -> dict:
        return self.world.get("facility")

    # -- request dispatch (spec §5.6 safety-gating) -----------------------
    async def dispatch(self, name: str, arguments: dict | None) -> types.CallToolResult:
        args = arguments or {}
        if name.startswith("orchestrator."):
            return await self._native(name, args)

        if name not in self._route:
            await self.refresh()
        if name not in self._route:
            return _result({"ok": False, "error": f"unknown tool '{name}'"}, is_error=True)

        ds, bare, risk = self._route[name]
        prefix = name.split(".", 1)[0]
        facility = self._facility()
        mode = facility.get("mode", "normal")
        paused = facility.get("paused", {})

        is_estop = bare == "emergency_stop"  # exact-segment, not name-suffix trust

        if paused.get(prefix) and not is_estop:
            self.world.audit("gateway", name, args, {"error": "agent paused"}, "rejected")
            self._note_rejection(prefix)
            return _result({"ok": False, "error": f"agent '{prefix}' is paused"}, is_error=True)

        # Enforce a latched agent-level emergency stop (spec §7): once an agent
        # is emergency-stopped, the gateway blocks its actuation until the
        # operator clears it (resume_agent, or set_facility_mode normal).
        if self.world.get(prefix).get("stopped") and not is_estop:
            self.world.audit("gateway", name, args, {"error": "agent emergency-stopped"}, "rejected")
            self._note_rejection(prefix)
            return _result(
                {"ok": False, "error": f"agent '{prefix}' is emergency-stopped", "rejected": True},
                is_error=True,
            )

        gate = evaluate_gate(name, risk, mode)
        if gate.decision == REJECT:
            self.world.audit("gateway", name, args, {"error": gate.reason}, "rejected")
            self._note_rejection(prefix)
            return _result({"ok": False, "error": gate.reason, "rejected": True}, is_error=True)
        if gate.decision == APPROVAL:
            aid = self.world.add_approval(name, {"tool": name, "args": args, "reason": gate.reason})
            self.world.audit("gateway", name, args,
                             {"held": True, "approval_id": aid, "reason": gate.reason}, "held")
            return _result(
                {"ok": False, "status": "pending_approval", "approval_id": aid, "reason": gate.reason}
            )

        # ALLOW -> forward downstream, then track the outcome for escalation.
        result = await ds.call(bare, args)
        summary = _summarize(result.content)
        self.world.audit("gateway", name, args, summary, "allow")
        if summary.get("ok") is False:
            self._note_rejection(prefix)
        else:
            self._reject_streak[prefix] = 0
        return result

    def _note_rejection(self, prefix: str) -> None:
        """Track consecutive rejections per agent; escalate a persistent one (spec §4.1)."""
        streak = self._reject_streak.get(prefix, 0) + 1
        self._reject_streak[prefix] = streak
        if streak >= REJECT_ESCALATION_THRESHOLD:
            self._reject_streak[prefix] = 0
            self.world.publish("orchestrator.alert", {
                "message": f"agent '{prefix}' rejected {streak} consecutive actions",
                "severity": "warning",
            })
            self.world.add_approval(
                "escalation.repeated_rejection",
                {"agent": prefix, "consecutive": streak,
                 "reason": "repeated agent action rejection — operator review"},
            )
            self.world.audit("gateway", "orchestrator.escalation", {"agent": prefix},
                             {"escalated": True, "consecutive": streak}, "escalated")

    # -- native orchestrator tools (spec §4.1) ----------------------------
    async def _native(self, name: str, args: dict) -> types.CallToolResult:
        op = name.split(".", 1)[1]
        w = self.world

        if op == "pause_agent":
            aid = args["agent_id"]
            w.update("facility", lambda f: f.__setitem__("paused", {**f.get("paused", {}), aid: True}) or f)
            w.audit("operator", name, args, {"ok": True}, "allow")
            return _result({"ok": True, "paused": aid})

        if op == "resume_agent":
            aid = args["agent_id"]
            w.update("facility", lambda f: f.__setitem__("paused", {**f.get("paused", {}), aid: False}) or f)
            # also clear a latched agent-level emergency stop for this agent
            if w.get(aid):
                w.update(aid, lambda d: d.__setitem__("stopped", False) or d)
            w.audit("operator", name, args, {"ok": True}, "allow")
            return _result({"ok": True, "resumed": aid})

        if op == "broadcast_alert":
            w.publish("orchestrator.alert", {"message": args["message"], "severity": args["severity"]})
            w.audit("operator", name, args, {"ok": True}, "allow")
            return _result({"ok": True})

        if op == "request_human_approval":
            aid = w.add_approval(args["action"], args.get("context", {}))
            w.audit("operator", name, args, {"approval_id": aid}, "allow")
            return _result({"ok": True, "approval_id": aid})

        if op == "set_facility_mode":
            mode = args["mode"]
            if mode not in FACILITY_MODES:
                return _result({"ok": False, "error": f"invalid mode '{mode}'"}, is_error=True)
            w.update("facility", lambda f: f.__setitem__("mode", mode) or f)
            # Returning to normal is the operator's explicit "all clear": lift
            # any latched agent-level emergency stops so actuation can resume.
            if mode == "normal":
                for prefix in self.downstreams:
                    if w.get(prefix).get("stopped"):
                        w.update(prefix, lambda d: d.__setitem__("stopped", False) or d)
            w.audit("operator", name, args, {"ok": True, "mode": mode}, "allow")
            return _result({"ok": True, "mode": mode})

        if op == "list_approvals":
            return _result({"ok": True, "approvals": w.pending_approvals()})

        if op == "resolve_approval":
            return await self._resolve_approval(args)

        if op == "emergency_stop_all":
            return await self._emergency_stop_all()

        return _result({"ok": False, "error": f"unknown orchestrator tool '{name}'"}, is_error=True)

    async def _resolve_approval(self, args: dict) -> types.CallToolResult:
        w = self.world
        aid = args["approval_id"]
        decision = args["decision"]
        note = args.get("note", "")
        appr = w.get_approval(aid)
        if not appr or appr["status"] != "pending":
            return _result({"ok": False, "error": "no such pending approval"}, is_error=True)

        # A human is resolving an exception — count it (KPI: mean time between
        # human interventions, spec §9).
        w.update("facility", lambda f: f["kpis"].__setitem__(
            "human_interventions", f["kpis"].get("human_interventions", 0) + 1) or f)

        if decision == "rejected":
            w.resolve_approval(aid, "rejected", note=note)
            w.audit("operator", "orchestrator.resolve_approval", args, {"rejected": aid}, "allow")
            return _result({"ok": True, "approval_id": aid, "status": "rejected", "executed": False})

        # approved -> re-check the safety envelope at EXECUTION time, then run.
        # The facility may have entered emergency mode, or the agent may have
        # been paused, since the action was queued — approval must not become a
        # way to bypass the kill switch (spec §7).
        ctx = appr["context"]
        tool = ctx.get("tool")
        call_args = ctx.get("args", {})
        route = None

        # Re-evaluate the safety envelope for a held actuator action. If it is
        # now blocked, leave the request pending (do not consume it) so it can
        # run once the facility is safe again.
        if tool:
            if tool not in self._route:
                await self.refresh()
            if tool not in self._route:
                return self._blocked(aid, args, f"tool '{tool}' no longer available")
            ds, bare, risk = self._route[tool]
            prefix = tool.split(".", 1)[0]
            facility = self._facility()
            mode = facility.get("mode", "normal")
            if facility.get("paused", {}).get(prefix):
                return self._blocked(aid, args, f"agent '{prefix}' is paused")
            gate = evaluate_gate(tool, risk, mode)
            if gate.decision == REJECT:
                return self._blocked(aid, args, gate.reason)
            route = (ds, bare)

        # Claim the approval atomically BEFORE actuating, so two concurrent
        # resolve calls cannot both pass the pending check and double-execute.
        if not w.claim_approval(aid, "approved", note=note):
            return _result({"ok": False, "error": "approval already resolved"}, is_error=True)

        executed = False
        exec_result = None
        if route is not None:
            ds, bare = route
            forwarded = await ds.call(bare, call_args)
            exec_result = _summarize(forwarded.content)
            executed = True
            w.audit("operator", tool, call_args, exec_result, "approved-executed")

        return _result(
            {"ok": True, "approval_id": aid, "status": "approved", "executed": executed, "result": exec_result}
        )

    def _blocked(self, aid: int, args: dict, reason: str) -> types.CallToolResult:
        self.world.audit("operator", "orchestrator.resolve_approval", args, {"blocked": reason}, "blocked")
        return _result(
            {"ok": False, "approval_id": aid, "status": "pending", "executed": False, "blocked": reason}
        )

    async def _emergency_stop_all(self) -> types.CallToolResult:
        w = self.world
        w.update("facility", lambda f: f.__setitem__("mode", "emergency") or f)
        stopped = []
        for prefix, ds in self.downstreams.items():
            tool_names = {t.name for t in await ds.tools()}
            if "emergency_stop" in tool_names:
                await ds.call("emergency_stop", {})
                stopped.append(prefix)
        w.publish("orchestrator.alert", {"message": "EMERGENCY STOP ALL", "severity": "critical"})
        w.audit("operator", "orchestrator.emergency_stop_all", {}, {"stopped": stopped}, "allow")
        return _result({"ok": True, "mode": "emergency", "stopped": stopped})

    # -- resources (spec §4.1) --------------------------------------------
    def _facility_status(self) -> dict:
        f = self._facility()
        return {
            "mode": f.get("mode", "normal"),
            "tick": f.get("tick", 0),
            "paused": f.get("paused", {}),
            "agents": [a.key for a in AGENTS],
        }

    def _facility_kpis(self) -> dict:
        """Facility KPIs (spec §9), aggregated across agent domains."""
        w = self.world
        f = self._facility()
        kpis = dict(f.get("kpis", {}))
        irr = w.get("irrigation")
        energy = w.get("energy")
        totals = w.get("harvest").get("daily_totals", {})

        water = irr.get("water_used_today_liters", 0.0)
        yield_kg = kpis.get("yield_kg", 0.0)
        picked = totals.get("count", 0)
        damaged = totals.get("rejected", 0)
        audit = w.read_audit(limit=500)
        calls = len(audit)
        rejections = sum(1 for a in audit if a["decision"] == "rejected")

        kpis.update({
            "water_used_liters": round(water, 2),
            "water_per_kg_fruit": round(water / yield_kg, 2) if yield_kg else None,
            "energy_self_sufficiency_pct": energy.get("self_sufficiency_pct", 0.0),
            "pesticide_usage": kpis.get("pesticide_usage", 0.0),  # target: zero (spec §9)
            "harvest_count": picked,
            "harvest_damage_rate": round(damaged / (picked + damaged), 3) if (picked + damaged) else 0.0,
            "control_plane_calls": calls,
            "control_plane_rejection_rate": round(rejections / calls, 3) if calls else 0.0,
            "human_interventions": kpis.get("human_interventions", 0),
            "pending_approvals": len(w.pending_approvals()),
        })
        return kpis

    async def read_resource(self, uri: str) -> str:
        if uri == "facility://status":
            return json.dumps(self._facility_status())
        if uri == "facility://kpis":
            return json.dumps(self._facility_kpis())
        if uri == "facility://approval-queue":
            return json.dumps({"pending": self.world.pending_approvals()})
        # proxy downstream resource reads by scheme (climate://, irrigation://, ...)
        scheme = uri.split("://", 1)[0]
        ds = self.downstreams.get(scheme)
        if ds is not None:
            return await ds.read(uri)
        return json.dumps({"error": f"unknown resource '{uri}'"})

    # -- MCP server handler registration ----------------------------------
    def _register_handlers(self) -> None:
        server = self.server

        @server.list_tools()
        async def _list_tools() -> list[types.Tool]:
            await self.refresh()
            return self._tools

        @server.call_tool()
        async def _call_tool(name: str, arguments: dict) -> types.CallToolResult:
            return await self.dispatch(name, arguments)

        @server.list_resources()
        async def _list_resources() -> list[types.Resource]:
            return list(FACILITY_RESOURCES)

        @server.read_resource()
        async def _read_resource(uri) -> str:
            return await self.read_resource(str(uri))


def build_inprocess_downstreams(world: World) -> dict[str, Downstream]:
    """Build all six agent servers in-process, sharing one world (spec §3)."""
    import importlib

    from orchestrator.downstream import InProcessDownstream

    downstreams: dict[str, Downstream] = {}
    for spec in AGENTS:
        module = importlib.import_module(spec.module)
        mcp, _ = module.build_server(world)
        downstreams[spec.prefix] = InProcessDownstream(spec.prefix, mcp)
    return downstreams


async def build_inprocess_orchestrator(world: World) -> Orchestrator:
    """Assemble a fully-wired, ready-to-use Orchestrator over in-process agents."""
    orch = Orchestrator(world, build_inprocess_downstreams(world))
    await orch.refresh()
    return orch


async def serve_stdio() -> None:
    """Production-faithful run: spawn agent subprocesses and serve over stdio."""
    from mcp.server.stdio import stdio_server

    from sim.twin import GlasshouseTwin
    from sim.world import default_db_path
    from orchestrator.downstream import connect_stdio_downstreams

    world = World()
    GlasshouseTwin(world).seed()
    async with AsyncExitStack() as stack:
        downstreams = await connect_stdio_downstreams(stack, AGENTS, default_db_path())
        orch = Orchestrator(world, downstreams)
        await orch.refresh()
        async with stdio_server() as (read, write):
            await orch.server.run(read, write, orch.server.create_initialization_options())


async def serve_http() -> None:
    """Production run: connect to agents over HTTP and serve the gateway over
    Streamable HTTP at a stable endpoint (spec §5.3).

    Agents must already be running as HTTP servers on their internal ports
    (``harvest_common.launch`` / ``harvest_common.run_http``).
    """
    import uvicorn
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Mount
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

    from harvest_common.auth import get_auth_provider
    from harvest_common.config import GATEWAY_PORT, HTTP_HOST
    from sim.twin import GlasshouseTwin
    from orchestrator.downstream import connect_http_downstreams

    # Client authentication (spec §5.6): no anonymous tool calls in production.
    # Bearer token is functional; oauth2/sso are scaffolded stubs (HTTP 501).
    auth = get_auth_provider()

    world = World()
    GlasshouseTwin(world).seed()
    async with AsyncExitStack() as stack:
        downstreams = await connect_http_downstreams(stack, AGENTS, HTTP_HOST)
        orch = Orchestrator(world, downstreams)
        await orch.refresh()

        manager = StreamableHTTPSessionManager(app=orch.server, stateless=True)

        async def handle(scope, receive, send):
            headers = dict(scope.get("headers") or [])
            try:
                allowed = auth.authorize(headers)
            except NotImplementedError as exc:
                await JSONResponse({"error": str(exc)}, status_code=501)(scope, receive, send)
                return
            if not allowed:
                await JSONResponse({"error": "unauthorized"}, status_code=401)(scope, receive, send)
                return
            await manager.handle_request(scope, receive, send)

        app = Starlette(routes=[Mount("/mcp", app=handle)])
        config = uvicorn.Config(app, host=HTTP_HOST, port=GATEWAY_PORT, log_level="warning")
        server = uvicorn.Server(config)
        await stack.enter_async_context(manager.run())
        note = "" if auth.functional else "  [STUB auth mode — requests will 501]"
        print(f"Orchestrator gateway on http://{HTTP_HOST}:{GATEWAY_PORT}/mcp "
              f"(auth: {auth.mode}){note}", flush=True)
        await server.serve()


def main() -> None:
    import argparse

    import anyio

    parser = argparse.ArgumentParser(description="Harvest Orchestrator gateway")
    parser.add_argument("--http", action="store_true", help="serve over Streamable HTTP (default: stdio)")
    args = parser.parse_args()
    anyio.run(serve_http if args.http else serve_stdio)


if __name__ == "__main__":
    main()

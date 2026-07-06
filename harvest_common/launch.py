"""Launch a single agent MCP server over Streamable HTTP (spec §5.3).

    uv run python -m harvest_common.launch climate            # on its configured port
    uv run python -m harvest_common.launch energy --port 9005

All agents share one simulated world via ``HARVEST_WORLD_DB``; run several in
separate processes to stand up the internal agent network the gateway connects to.
"""

from __future__ import annotations

import argparse
import importlib

from harvest_common.config import AGENTS_BY_KEY, HTTP_HOST


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one Harvest agent over Streamable HTTP")
    parser.add_argument("agent", choices=sorted(AGENTS_BY_KEY), help="agent key, e.g. 'climate'")
    parser.add_argument("--host", default=HTTP_HOST)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()

    spec = AGENTS_BY_KEY[args.agent]
    module = importlib.import_module(spec.module)
    mcp, _ = module.build_server()
    mcp.settings.host = args.host
    mcp.settings.port = args.port or spec.port
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()

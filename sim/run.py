"""Simulation driver: seed the world and advance physics in a loop.

Usage:
    uv run python -m sim.run           # step forever (~1 Hz)
    uv run python -m sim.run --reset   # wipe and reseed the world
    uv run python -m sim.run --ticks N # step N times then exit
"""

from __future__ import annotations

import argparse
import time

from sim.twin import GlasshouseTwin
from sim.world import World


def main() -> None:
    parser = argparse.ArgumentParser(description="Harvest Orchestrator sim driver")
    parser.add_argument("--reset", action="store_true", help="wipe and reseed the world")
    parser.add_argument("--ticks", type=int, default=0, help="number of ticks then exit (0 = forever)")
    parser.add_argument("--interval", type=float, default=1.0, help="seconds between ticks")
    args = parser.parse_args()

    world = World()
    twin = GlasshouseTwin(world)
    twin.seed(force=args.reset)
    if args.reset:
        print("world reset and reseeded")

    n = 0
    try:
        while args.ticks == 0 or n < args.ticks:
            tick = twin.step()
            n += 1
            if args.ticks:
                print(f"tick {tick}")
            if args.ticks == 0 or n < args.ticks:
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()

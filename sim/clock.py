"""Facility day/night clock for time-of-day operations (spec §4.4).

SCAFFOLDED STUB. UV mold-control robots should run "typically nocturnal to avoid
plant/fruit exposure." The clock and the nocturnal-window flag exist here, but
they are NOT wired into the Pest agent's ``dispatch_uv_robot`` — UV dispatch
currently ignores time of day. Flip ``HARVEST_ENFORCE_NOCTURNAL_UV=1`` and add a
guard in the pest agent to make it functional.
"""

from __future__ import annotations

import os

# Not enforced anywhere yet — default off.
NOCTURNAL_ENFORCED = os.environ.get("HARVEST_ENFORCE_NOCTURNAL_UV") == "1"

TICKS_PER_HOUR = 12
NIGHT_START_HOUR = 20  # 20:00
NIGHT_END_HOUR = 6     # 06:00


def hour_of_day(tick: int) -> int:
    """Placeholder clock: map a sim tick to an hour 0–23."""
    return (tick // TICKS_PER_HOUR) % 24


def is_nocturnal(tick: int) -> bool:
    """Whether the given tick falls in the night window (stub — not enforced)."""
    h = hour_of_day(tick)
    return h >= NIGHT_START_HOUR or h < NIGHT_END_HOUR

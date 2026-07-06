"""Digital twin of the HVGS-style glasshouse.

Defines the facility topology (rotating wheels, growing zones, harvest arms) and
a lightweight physics ``step`` that evolves the simulated environment so agents
have something live to sense and act upon. The dynamics are intentionally simple
but directionally realistic: moisture depletes via evapotranspiration, mold risk
tracks humidity, ripe fruit accrues over time, the digester consumes feedstock,
and so on. This is a simulation for exercising the agent/MCP control plane, not a
validated agronomic model (see spec §11).
"""

from __future__ import annotations

from sim.world import World

# -- facility topology --------------------------------------------------------
WHEELS = ["wheel-1", "wheel-2", "wheel-3"]
ZONES = [f"{w}-tier-{t}" for w in WHEELS for t in (1, 2)]
ARMS = [f"arm-{i}" for i in range(1, 17)]  # 16 harvesting arms (spec §4.5)

DOMAINS = ["facility", "climate", "irrigation", "pest", "harvest", "energy"]

# -- setpoints / limits used by physics and by agent safety envelopes ---------
TARGET_TEMP_C = 21.0
TARGET_CO2_PPM = 900.0
WATER_BUDGET_LITERS = 800.0  # per-day facility water budget (spec §4.3)
UV_WEEKLY_CAP = 100.0  # UV dose cap per zone per week (spec §4.4)


def _default_state() -> dict[str, dict]:
    """The seeded initial world."""
    return {
        "facility": {
            "mode": "normal",  # normal | maintenance | emergency
            "tick": 0,
            "kpis": {
                "yield_kg": 0.0,
                "water_used_liters": 0.0,
                "energy_self_sufficiency_pct": 0.0,
                "pesticide_usage": 0.0,
                "human_interventions": 0,
            },
        },
        "climate": {
            "wheels": {w: {"rpm": 0.5, "position_deg": 0.0} for w in WHEELS},
            "zones": {
                z: {
                    "temp_c": 20.0,
                    "humidity_pct": 65.0,
                    "co2_ppm": 800.0,
                    "par": 120.0,  # photosynthetically active radiation
                    "led_level": 40.0,  # 0-100 %
                    "vent_position": 20.0,  # 0-100 % open
                }
                for z in ZONES
            },
        },
        "irrigation": {
            "zones": {
                z: {"moisture_pct": 55.0, "ec": 1.8, "drainage_open": False}
                for z in ZONES
            },
            "tanks": {"rainwater_liters": 5000.0},
            "water_used_today_liters": 0.0,
            "water_budget_liters": WATER_BUDGET_LITERS,
            "leak_detected": False,
        },
        "pest": {
            "zones": {
                z: {"mold_risk": 0.1, "outbreak_severity": 0.0, "pest_count": 2}
                for z in ZONES
            },
            "uv_dose_week": {z: 0.0 for z in ZONES},
            "beneficials_released": {z: 0 for z in ZONES},
        },
        "harvest": {
            "arms": {a: {"status": "idle", "position": None} for a in ARMS},
            "ripe_fruit": {z: 0 for z in ZONES},
            "daily_totals": {"count": 0, "grade_a": 0, "grade_b": 0, "rejected": 0},
        },
        "energy": {
            "digester": {
                "feedstock_level": 60.0,  # 0-100 %
                "gas_output_rate": 50.0,  # arbitrary units
                "running": True,
            },
            "power_flows": {"glasshouse_kw": 120.0, "grid_export_kw": 0.0, "demand_kw": 140.0},
            "digestate_storage": 30.0,
            "self_sufficiency_pct": 80.0,
        },
    }


class GlasshouseTwin:
    """Owns seeding and physics stepping of the shared :class:`World`."""

    def __init__(self, world: World):
        self.world = world

    def seed(self, force: bool = False) -> None:
        if force or not self.world.has_state():
            for domain, data in _default_state().items():
                self.world.set(domain, data)

    # -- physics ----------------------------------------------------------
    def step(self, dt: float = 1.0) -> int:
        """Advance the simulated environment by ``dt`` ticks. Returns new tick."""
        climate = self.world.get("climate")
        energy = self.world.get("energy")
        digester_running = energy.get("digester", {}).get("running", True)

        def step_climate(c: dict) -> dict:
            for z in c["zones"].values():
                # LEDs add heat and PAR; vents cool.
                heat = (z["led_level"] - z["vent_position"]) * 0.02
                z["temp_c"] = round(z["temp_c"] + heat + (TARGET_TEMP_C - z["temp_c"]) * 0.05 * dt, 3)
                z["par"] = round(80.0 + z["led_level"] * 1.5, 3)
                # CO2 consumed by photosynthesis, replenished if digester runs.
                replenish = 8.0 if digester_running else 0.0
                z["co2_ppm"] = round(max(400.0, z["co2_ppm"] - 5.0 * dt + replenish * dt), 3)
                # humidity drifts up without ventilation.
                z["humidity_pct"] = round(
                    min(95.0, max(30.0, z["humidity_pct"] + (2.0 - z["vent_position"] * 0.05) * dt)), 3
                )
            for wh in c["wheels"].values():
                wh["position_deg"] = round((wh["position_deg"] + wh["rpm"] * 6.0 * dt) % 360.0, 3)
            return c

        climate = self.world.update("climate", step_climate)

        def step_irrigation(irr: dict) -> dict:
            for z in irr["zones"].values():
                # evapotranspiration; faster when warm.
                z["moisture_pct"] = round(max(0.0, z["moisture_pct"] - 1.5 * dt), 3)
                z["ec"] = round(max(0.5, z["ec"] + 0.01 * dt), 3)
            return irr

        self.world.update("irrigation", step_irrigation)

        humidity_by_zone = {z: climate["zones"][z]["humidity_pct"] for z in climate["zones"]}

        def step_pest(p: dict) -> dict:
            for zid, z in p["zones"].items():
                hum = humidity_by_zone.get(zid, 65.0)
                # mold risk rises with humidity, falls with recent UV dosing.
                uv = p["uv_dose_week"].get(zid, 0.0)
                z["mold_risk"] = round(
                    min(1.0, max(0.0, z["mold_risk"] + (hum - 70.0) * 0.004 * dt - uv * 0.0005)), 4
                )
                # outbreak grows when risk is high and unmanaged.
                if z["mold_risk"] > 0.6:
                    z["outbreak_severity"] = round(min(1.0, z["outbreak_severity"] + 0.05 * dt), 4)
                else:
                    z["outbreak_severity"] = round(max(0.0, z["outbreak_severity"] - 0.02 * dt), 4)
            return p

        self.world.update("pest", step_pest)

        def step_harvest(h: dict) -> dict:
            # ripe fruit accrues; growth tempered by climate closeness to target.
            for zid in h["ripe_fruit"]:
                temp = climate["zones"][zid]["temp_c"]
                growth = 1 if abs(temp - TARGET_TEMP_C) < 4 else 0
                h["ripe_fruit"][zid] += growth
            return h

        self.world.update("harvest", step_harvest)

        def step_energy(e: dict) -> dict:
            dig = e["digester"]
            if dig["running"]:
                dig["feedstock_level"] = round(max(0.0, dig["feedstock_level"] - 0.5 * dt), 3)
                if dig["feedstock_level"] <= 0.0:
                    dig["running"] = False
                    dig["gas_output_rate"] = 0.0
            supply = dig["gas_output_rate"] * 2.0
            demand = e["power_flows"]["demand_kw"]
            e["power_flows"]["glasshouse_kw"] = round(min(supply, demand), 3)
            e["power_flows"]["grid_export_kw"] = round(max(0.0, supply - demand), 3)
            e["self_sufficiency_pct"] = round(min(100.0, (supply / demand * 100.0) if demand else 100.0), 2)
            return e

        energy = self.world.update("energy", step_energy)

        def step_facility(f: dict) -> dict:
            f["tick"] = f.get("tick", 0) + 1
            f["kpis"]["energy_self_sufficiency_pct"] = energy["self_sufficiency_pct"]
            return f

        facility = self.world.update("facility", step_facility)
        return facility["tick"]

"""Bug-test the shared foundation: world, twin physics, bus, safety, queues."""

from __future__ import annotations

from harvest_common.safety import ALLOW, APPROVAL, MATERIAL, REJECT, ROUTINE, evaluate_gate
from sim.twin import ARMS, ZONES, GlasshouseTwin


def test_seed_creates_all_domains(world):
    GlasshouseTwin(world).seed()
    domains = world.all_domains()
    for d in ["facility", "climate", "irrigation", "pest", "harvest", "energy"]:
        assert d in domains
    assert len(ZONES) == 6
    assert len(ARMS) == 16
    assert world.get("climate")["zones"].keys() == set(ZONES).intersection(world.get("climate")["zones"].keys())


def test_seed_is_idempotent(world):
    t = GlasshouseTwin(world)
    t.seed()
    world.update("facility", lambda f: f.update({"mode": "maintenance"}) or f)
    t.seed()  # should NOT overwrite existing state
    assert world.get("facility")["mode"] == "maintenance"
    t.seed(force=True)  # force reseeds
    assert world.get("facility")["mode"] == "normal"


def test_step_advances_physics(twin, world):
    before = world.get("irrigation")["zones"][ZONES[0]]["moisture_pct"]
    tick = twin.step()
    after = world.get("irrigation")["zones"][ZONES[0]]["moisture_pct"]
    assert tick == 1
    assert after < before  # evapotranspiration depletes moisture


def test_step_accrues_ripe_fruit(twin, world):
    for _ in range(5):
        twin.step()
    total = sum(world.get("harvest")["ripe_fruit"].values())
    assert total > 0


def test_atomic_update(world):
    world.set("counter", {"n": 0})
    for _ in range(50):
        world.update("counter", lambda c: c.update({"n": c["n"] + 1}) or c)
    assert world.get("counter")["n"] == 50


def test_bus_publish_and_read(world):
    from bus.bus import TelemetryBus

    bus = TelemetryBus(world)
    i1 = bus.publish("climate.action", {"tool": "set_led_intensity"})
    bus.publish("irrigation.action", {"tool": "dispense_water"})
    all_events = bus.read()
    assert len(all_events) == 2
    climate_only = bus.read(topic_prefix="climate.")
    assert len(climate_only) == 1
    since = bus.read(since_id=i1)
    assert len(since) == 1 and since[0]["topic"] == "irrigation.action"


def test_approval_queue(world):
    aid = world.add_approval("energy.load_feedstock", {"quantity": 10})
    assert any(a["id"] == aid for a in world.pending_approvals())
    resolved = world.resolve_approval(aid, "approved", "alice", "ok")
    assert resolved["status"] == "approved"
    assert not world.pending_approvals()


def test_audit_trail(world):
    world.audit("agent:climate", "climate.set_led_intensity", {"zone": "z", "level": 50}, {"ok": True}, "allow")
    entries = world.read_audit()
    assert entries[0]["tool"] == "climate.set_led_intensity"
    assert entries[0]["decision"] == "allow"


def test_gate_routine_allowed_in_normal():
    assert evaluate_gate("climate.set_led_intensity", ROUTINE, "normal").decision == ALLOW


def test_gate_material_needs_approval():
    assert evaluate_gate("energy.load_feedstock", MATERIAL, "normal").decision == APPROVAL


def test_gate_emergency_blocks_all_but_estop():
    assert evaluate_gate("climate.set_led_intensity", ROUTINE, "emergency").decision == REJECT
    assert evaluate_gate("harvest.emergency_stop", MATERIAL, "emergency").decision == ALLOW
    assert evaluate_gate("orchestrator.set_facility_mode", ROUTINE, "emergency").decision == ALLOW


def test_gate_maintenance_needs_approval():
    assert evaluate_gate("irrigation.dispense_water", ROUTINE, "maintenance").decision == APPROVAL

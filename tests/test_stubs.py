"""Verify the scaffolded (non-functional) spec features exist and stay inert.

Each stub must be present and wired, default to the functional/off behavior, and
fail loudly (NotImplementedError) only when explicitly exercised — so nothing
changes for a normal run.
"""

from __future__ import annotations

import pytest


# -- §5.6 auth providers ------------------------------------------------------
def test_auth_defaults_and_stubs(monkeypatch):
    from harvest_common.auth import (BearerTokenAuth, NoAuth, OAuth2ClientCredentialsAuth,
                                      OperatorSSOAuth, get_auth_provider)

    monkeypatch.delenv("HARVEST_AUTH_MODE", raising=False)
    monkeypatch.delenv("HARVEST_API_TOKEN", raising=False)
    assert isinstance(get_auth_provider(), NoAuth)  # open by default (dev)

    monkeypatch.setenv("HARVEST_API_TOKEN", "abc")
    p = get_auth_provider()
    assert isinstance(p, BearerTokenAuth) and p.functional
    assert p.authorize({b"authorization": b"Bearer abc"}) is True
    assert p.authorize({b"authorization": b"Bearer nope"}) is False

    monkeypatch.setenv("HARVEST_AUTH_MODE", "oauth2")
    oauth = get_auth_provider()
    assert isinstance(oauth, OAuth2ClientCredentialsAuth) and oauth.functional is False
    with pytest.raises(NotImplementedError):
        oauth.authorize({})

    monkeypatch.setenv("HARVEST_AUTH_MODE", "sso")
    assert isinstance(get_auth_provider(), OperatorSSOAuth)
    with pytest.raises(NotImplementedError):
        get_auth_provider().authorize({})


# -- §4.1 escalation-trigger stubs -------------------------------------------
def test_escalation_stubs_inert(world):
    from orchestrator.escalation import (FUNCTIONAL_TRIGGERS, STUB_TRIGGERS,
                                         check_actuator_failure, check_sensor_disagreement,
                                         run_stub_triggers)
    assert "sensor_disagreement" in STUB_TRIGGERS and "actuator_failure" in STUB_TRIGGERS
    assert "repeated_agent_rejection" in FUNCTIONAL_TRIGGERS
    assert check_sensor_disagreement(world) is None
    assert check_actuator_failure(world) is None
    assert run_stub_triggers(world) == []  # wired into autonomy but produces nothing


# -- §11 hot-standby gateway stub --------------------------------------------
def test_hot_standby_stub():
    from orchestrator.standby import HotStandbyGateway

    hsb = HotStandbyGateway(role="standby")
    assert hsb.functional is False
    h = hsb.health_check()
    assert h.role == "standby" and h.healthy is True  # placeholder, no real probe
    with pytest.raises(NotImplementedError):
        hsb.promote()
    with pytest.raises(NotImplementedError):
        hsb.failover()


# -- §4.4 nocturnal UV clock stub --------------------------------------------
def test_nocturnal_clock_stub():
    from sim import clock

    assert clock.NOCTURNAL_ENFORCED is False  # not enforced by the pest agent
    assert isinstance(clock.is_nocturnal(0), bool)
    assert 0 <= clock.hour_of_day(240) <= 23


# -- §8 tech-stack backend stubs ---------------------------------------------
def test_backend_factories_default_functional(monkeypatch):
    from bus import backends

    for var in ["HARVEST_TELEMETRY_BACKEND", "HARVEST_TSDB_BACKEND",
                "HARVEST_VISION_BACKEND", "HARVEST_REASONING_BACKEND"]:
        monkeypatch.delenv(var, raising=False)
    assert backends.get_telemetry_backend().functional is True
    assert backends.get_timeseries_backend().functional is True
    assert backends.get_vision_backend().functional is True
    assert backends.get_reasoning_backend().functional is True


def test_backend_stubs_raise_when_selected(monkeypatch):
    from bus import backends

    monkeypatch.setenv("HARVEST_TELEMETRY_BACKEND", "mqtt")
    mqtt = backends.get_telemetry_backend()
    assert mqtt.functional is False
    with pytest.raises(NotImplementedError):
        mqtt.publish("t", {})

    monkeypatch.setenv("HARVEST_VISION_BACKEND", "triton")
    with pytest.raises(NotImplementedError):
        backends.get_vision_backend().classify_ripeness(None)

    monkeypatch.setenv("HARVEST_REASONING_BACKEND", "langgraph")
    with pytest.raises(NotImplementedError):
        backends.get_reasoning_backend().decide({})

    monkeypatch.setenv("HARVEST_TSDB_BACKEND", "influxdb")
    with pytest.raises(NotImplementedError):
        backends.get_timeseries_backend().write("m", {})


# -- §5.5 declarative schema bounds (reference only, not enforced) ------------
def test_schema_bounds_reference_not_enforced():
    from harvest_common import schemas

    assert schemas.ENFORCED_IN_SCHEMA is False
    assert schemas.TOOL_PARAM_BOUNDS["dispense_water"]["volume_liters"] == {"minimum": 0, "maximum": 50}
    # the stub does not mutate the live schema
    original = {"type": "object", "properties": {}}
    assert schemas.apply_bounds_to_schema("dispense_water", original) is original

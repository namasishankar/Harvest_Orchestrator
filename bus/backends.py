"""Pluggable backend adapters for the suggested production stack (spec §8).

The simulation runs entirely in-process (the SQLite event log is the telemetry
bus, a deterministic hash is the vision "model", the autonomy policy is the
"reasoning agent"). The heavier production options in §8 —
MQTT/Kafka messaging, InfluxDB/TimescaleDB time-series, a Triton vision server,
and a LangGraph/AutoGen reasoning agent — are SCAFFOLDED STUBS: the adapter
interfaces and selection factories exist so a deployment can swap them in, but
the stubs are not functional and raise if used. Every factory DEFAULTS to the
functional in-process adapter, so nothing changes unless explicitly selected.

Selection (env): HARVEST_TELEMETRY_BACKEND / HARVEST_TSDB_BACKEND /
HARVEST_VISION_BACKEND / HARVEST_REASONING_BACKEND.
"""

from __future__ import annotations

import os

_STUB = "is a scaffolded stub — not implemented"


# -- telemetry bus (spec §6, §8: MQTT / Kafka) --------------------------------
class TelemetryBackend:
    name = "inprocess"
    functional = True


class InProcessTelemetry(TelemetryBackend):
    """Functional: the shared SQLite event log (see ``bus.bus.TelemetryBus``)."""


class MQTTTelemetry(TelemetryBackend):
    name = "mqtt"
    functional = False

    def publish(self, topic: str, payload: dict) -> None:
        raise NotImplementedError(f"MQTT telemetry backend {_STUB}")


class KafkaTelemetry(TelemetryBackend):
    name = "kafka"
    functional = False

    def publish(self, topic: str, payload: dict) -> None:
        raise NotImplementedError(f"Kafka telemetry backend {_STUB}")


# -- time-series storage (spec §8: InfluxDB / TimescaleDB) --------------------
class TimeSeriesBackend:
    name = "none"
    functional = True

    def write(self, measurement: str, fields: dict) -> None:
        return None  # no-op sink


class InfluxDBTimeSeries(TimeSeriesBackend):
    name = "influxdb"
    functional = False

    def write(self, measurement: str, fields: dict) -> None:
        raise NotImplementedError(f"InfluxDB time-series backend {_STUB}")


class TimescaleTimeSeries(TimeSeriesBackend):
    name = "timescaledb"
    functional = False

    def write(self, measurement: str, fields: dict) -> None:
        raise NotImplementedError(f"TimescaleDB time-series backend {_STUB}")


# -- vision inference (spec §8: Triton-served CV model) ----------------------
class VisionBackend:
    name = "deterministic"
    functional = True


class TritonVision(VisionBackend):
    name = "triton"
    functional = False

    def classify_ripeness(self, image) -> float:
        raise NotImplementedError(f"Triton vision backend {_STUB}")


# -- reasoning agent (spec §8: LangGraph / AutoGen) --------------------------
class ReasoningBackend:
    name = "deterministic-policy"
    functional = True


class LangGraphReasoner(ReasoningBackend):
    name = "langgraph"
    functional = False

    def decide(self, observation: dict) -> list:
        raise NotImplementedError(f"LangGraph reasoning backend {_STUB}")


_TELEMETRY = {"inprocess": InProcessTelemetry, "mqtt": MQTTTelemetry, "kafka": KafkaTelemetry}
_TSDB = {"none": TimeSeriesBackend, "influxdb": InfluxDBTimeSeries, "timescaledb": TimescaleTimeSeries}
_VISION = {"deterministic": VisionBackend, "triton": TritonVision}
_REASONING = {"deterministic-policy": ReasoningBackend, "langgraph": LangGraphReasoner}


def _select(registry, env_var, default):
    return registry.get(os.environ.get(env_var, default), registry[default])()


def get_telemetry_backend() -> TelemetryBackend:
    return _select(_TELEMETRY, "HARVEST_TELEMETRY_BACKEND", "inprocess")


def get_timeseries_backend() -> TimeSeriesBackend:
    return _select(_TSDB, "HARVEST_TSDB_BACKEND", "none")


def get_vision_backend() -> VisionBackend:
    return _select(_VISION, "HARVEST_VISION_BACKEND", "deterministic")


def get_reasoning_backend() -> ReasoningBackend:
    return _select(_REASONING, "HARVEST_REASONING_BACKEND", "deterministic-policy")

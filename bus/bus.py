"""Telemetry bus facade over the shared world's append-only event log.

In production this plane would be MQTT/Kafka (spec §6, §8); here it is a thin
pub/sub facade over the ``events`` table so every process shares one stream.
Subscription is poll-based (``read`` since a cursor), which is all the analytics
agent and dashboard need for the simulation.
"""

from __future__ import annotations

from typing import Any

from sim.world import World


class TelemetryBus:
    def __init__(self, world: World):
        self.world = world

    def publish(self, topic: str, payload: dict[str, Any]) -> int:
        return self.world.publish(topic, payload)

    def read(
        self, since_id: int = 0, topic_prefix: str | None = None, limit: int = 1000
    ) -> list[dict[str, Any]]:
        return self.world.read_events(since_id=since_id, topic_prefix=topic_prefix, limit=limit)

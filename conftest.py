"""Pytest fixtures and path setup for the Harvest Orchestrator test suite."""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))

from sim.twin import GlasshouseTwin  # noqa: E402
from sim.world import World  # noqa: E402


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A fresh, isolated world backed by a temp SQLite DB.

    Sets ``HARVEST_WORLD_DB`` so any subprocess spawned in integration tests
    shares the same simulated facility.
    """
    db = tmp_path / "world.db"
    monkeypatch.setenv("HARVEST_WORLD_DB", str(db))
    w = World(str(db))
    yield w
    w.close()


@pytest.fixture
def twin(world):
    t = GlasshouseTwin(world)
    t.seed()
    return t

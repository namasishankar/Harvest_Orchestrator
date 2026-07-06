"""Shared world state for the Harvest Orchestrator simulation.

Backed by a single SQLite database so that independently-spawned MCP server
processes (each agent runs as its own stdio server, spec §5.3) all observe the
same simulated facility. Holds four planes:

* ``state``     — per-domain facility state (climate, irrigation, ...), the digital twin.
* ``events``    — the telemetry bus (spec §6): append-only pub/sub log.
* ``approvals`` — the human-in-the-loop approval queue (spec §7).
* ``audit``     — the tools/call audit trail (spec §5.6, §7).

Concurrency is handled with WAL mode + ``BEGIN IMMEDIATE`` transactions and a
busy timeout, which is sufficient for the low-throughput control plane.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any, Callable

DEFAULT_DB_ENV = "HARVEST_WORLD_DB"


def default_db_path() -> str:
    return os.environ.get(DEFAULT_DB_ENV, os.path.join(os.getcwd(), "world.db"))


class World:
    """Process-safe accessor to the shared simulation database."""

    def __init__(self, path: str | None = None):
        self.path = path or default_db_path()
        self._local = threading.local()
        self._init_schema()

    # -- connection management (one connection per thread) -----------------
    @property
    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA busy_timeout=30000")
            self._local.conn = c
        return c

    def close(self) -> None:
        c = getattr(self._local, "conn", None)
        if c is not None:
            c.close()
            self._local.conn = None

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS state (
                domain TEXT PRIMARY KEY,
                data   TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                ts      REAL NOT NULL,
                topic   TEXT NOT NULL,
                payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS approvals (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                ts         REAL NOT NULL,
                action     TEXT NOT NULL,
                context    TEXT NOT NULL,
                status     TEXT NOT NULL,
                decided_ts REAL,
                decided_by TEXT,
                note       TEXT
            );
            CREATE TABLE IF NOT EXISTS audit (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                ts       REAL NOT NULL,
                caller   TEXT NOT NULL,
                tool     TEXT NOT NULL,
                args     TEXT NOT NULL,
                result   TEXT NOT NULL,
                decision TEXT NOT NULL
            );
            """
        )

    # -- domain state (the digital twin) -----------------------------------
    def get(self, domain: str) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT data FROM state WHERE domain=?", (domain,)
        ).fetchone()
        return json.loads(row["data"]) if row else {}

    def all_domains(self) -> dict[str, Any]:
        rows = self.conn.execute("SELECT domain, data FROM state").fetchall()
        return {r["domain"]: json.loads(r["data"]) for r in rows}

    def set(self, domain: str, data: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT INTO state(domain, data) VALUES(?, ?) "
            "ON CONFLICT(domain) DO UPDATE SET data=excluded.data",
            (domain, json.dumps(data)),
        )

    def update(self, domain: str, fn: Callable[[dict], Any]) -> dict[str, Any]:
        """Atomic read-modify-write of a domain's state.

        ``fn`` receives the current state dict and may mutate it in place and/or
        return a replacement dict. Runs inside an IMMEDIATE transaction so
        concurrent writers from other processes are serialized.
        """
        c = self.conn
        c.execute("BEGIN IMMEDIATE")
        try:
            row = c.execute(
                "SELECT data FROM state WHERE domain=?", (domain,)
            ).fetchone()
            obj = json.loads(row["data"]) if row else {}
            returned = fn(obj)
            if returned is not None:
                obj = returned
            c.execute(
                "INSERT INTO state(domain, data) VALUES(?, ?) "
                "ON CONFLICT(domain) DO UPDATE SET data=excluded.data",
                (domain, json.dumps(obj)),
            )
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        return obj

    def has_state(self) -> bool:
        row = self.conn.execute("SELECT COUNT(*) AS n FROM state").fetchone()
        return row["n"] > 0

    # -- telemetry bus (events plane, spec §6) -----------------------------
    def publish(self, topic: str, payload: dict[str, Any]) -> int:
        cur = self.conn.execute(
            "INSERT INTO events(ts, topic, payload) VALUES(?, ?, ?)",
            (time.time(), topic, json.dumps(payload)),
        )
        return int(cur.lastrowid)

    def read_events(
        self,
        since_id: int = 0,
        topic_prefix: str | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        if topic_prefix:
            rows = self.conn.execute(
                "SELECT id, ts, topic, payload FROM events "
                "WHERE id > ? AND topic LIKE ? ORDER BY id LIMIT ?",
                (since_id, topic_prefix + "%", limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT id, ts, topic, payload FROM events "
                "WHERE id > ? ORDER BY id LIMIT ?",
                (since_id, limit),
            ).fetchall()
        return [
            {"id": r["id"], "ts": r["ts"], "topic": r["topic"], "payload": json.loads(r["payload"])}
            for r in rows
        ]

    # -- approval queue (human-in-the-loop, spec §7) -----------------------
    def add_approval(self, action: str, context: dict[str, Any]) -> int:
        cur = self.conn.execute(
            "INSERT INTO approvals(ts, action, context, status) VALUES(?, ?, ?, 'pending')",
            (time.time(), action, json.dumps(context)),
        )
        return int(cur.lastrowid)

    def get_approval(self, approval_id: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM approvals WHERE id=?", (approval_id,)
        ).fetchone()
        return self._approval_row(row) if row else None

    def pending_approvals(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM approvals WHERE status='pending' ORDER BY id"
        ).fetchall()
        return [self._approval_row(r) for r in rows]

    def resolve_approval(
        self, approval_id: int, status: str, decided_by: str = "operator", note: str = ""
    ) -> dict[str, Any] | None:
        self.conn.execute(
            "UPDATE approvals SET status=?, decided_ts=?, decided_by=?, note=? "
            "WHERE id=? AND status='pending'",
            (status, time.time(), decided_by, note, approval_id),
        )
        return self.get_approval(approval_id)

    def claim_approval(self, approval_id: int, status: str = "approved",
                       decided_by: str = "operator", note: str = "") -> bool:
        """Atomically transition an approval from pending to ``status``.

        Returns True only for the caller that won the transition, so a held
        action is executed at most once even under concurrent resolve calls.
        """
        cur = self.conn.execute(
            "UPDATE approvals SET status=?, decided_ts=?, decided_by=?, note=? "
            "WHERE id=? AND status='pending'",
            (status, time.time(), decided_by, note, approval_id),
        )
        return cur.rowcount == 1

    @staticmethod
    def _approval_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "ts": row["ts"],
            "action": row["action"],
            "context": json.loads(row["context"]),
            "status": row["status"],
            "decided_ts": row["decided_ts"],
            "decided_by": row["decided_by"],
            "note": row["note"],
        }

    # -- audit trail (spec §5.6) -------------------------------------------
    def audit(
        self,
        caller: str,
        tool: str,
        args: dict[str, Any],
        result: Any,
        decision: str,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO audit(ts, caller, tool, args, result, decision) VALUES(?, ?, ?, ?, ?, ?)",
            (time.time(), caller, tool, json.dumps(args), json.dumps(result), decision),
        )
        return int(cur.lastrowid)

    def read_audit(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [
            {
                "id": r["id"],
                "ts": r["ts"],
                "caller": r["caller"],
                "tool": r["tool"],
                "args": json.loads(r["args"]),
                "result": json.loads(r["result"]),
                "decision": r["decision"],
            }
            for r in rows
        ]

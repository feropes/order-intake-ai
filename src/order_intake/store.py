import json
import sqlite3
import statistics
import threading
from datetime import UTC, datetime

from order_intake.schemas import ParsedOrder

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL,
    message TEXT,
    order_json TEXT NOT NULL,
    model TEXT,
    prompt_version TEXT,
    cost_usd REAL,
    latency_ms INTEGER,
    needs_clarification INTEGER NOT NULL
)
"""


class Store:
    """Order inbox + per-call metrics.

    shortcut: single-file SQLite, fine for one instance; move to Postgres (e.g. Supabase) when
    running more than one replica or on a host with an ephemeral disk.
    """

    def __init__(self, path: str = "orders.db"):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute(SCHEMA)

    def save(self, order: ParsedOrder, source: str, message: str | None) -> int:
        u = order.usage
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO orders (created_at, source, message, order_json, model,"
                " prompt_version, cost_usd, latency_ms, needs_clarification)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    datetime.now(UTC).isoformat(),
                    source,
                    message,
                    order.model_dump_json(exclude={"id"}),
                    u.model if u else None,
                    u.prompt_version if u else None,
                    u.cost_usd if u else None,
                    u.latency_ms if u else None,
                    order.needs_clarification is not None,
                ),
            )
        order.id = cur.lastrowid
        return order.id

    def list_orders(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, created_at, source, message, order_json FROM orders"
                " ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "created_at": r["created_at"],
                "source": r["source"],
                "message": r["message"],
                "order": json.loads(r["order_json"]) | {"id": r["id"]},
            }
            for r in rows
        ]

    def stats(self) -> dict:
        with self._lock:
            rows = self._conn.execute(
                "SELECT model, prompt_version, cost_usd, latency_ms, needs_clarification"
                " FROM orders"
            ).fetchall()
        latencies = [r["latency_ms"] for r in rows if r["latency_ms"]]
        costs = [r["cost_usd"] for r in rows if r["cost_usd"] is not None]
        by_model: dict[str, int] = {}
        for r in rows:
            key = f"{r['model']} / {r['prompt_version']}"
            by_model[key] = by_model.get(key, 0) + 1
        return {
            "orders": len(rows),
            "clarification_rate": round(sum(r["needs_clarification"] for r in rows) / len(rows), 3)
            if rows
            else None,
            "total_cost_usd": round(sum(costs), 4),
            "avg_cost_usd": round(statistics.mean(costs), 6) if costs else None,
            "p50_latency_ms": int(statistics.median(latencies)) if latencies else None,
            "p95_latency_ms": int(statistics.quantiles(latencies, n=20)[-1])
            if len(latencies) >= 2
            else None,
            "by_model_and_prompt": by_model,
        }

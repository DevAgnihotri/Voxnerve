"""Step 22 - Small helpers for the `agent_runs` table (one row per customer message that went through the graph).
The row is created when the run starts (approvals need it: foreign key) and finished when the run ends.
"""
from __future__ import annotations

import json
import sqlite3

from mcp_servers.common import open_db
from mcp_servers.write_schema import ensure_schema
from settings import get_settings


def _now() -> str:
    return get_settings().now().strftime("%Y-%m-%d %H:%M:%S")


def create_run(run_id: str, customer_id: str | None, db_path=None) -> None:
    conn = open_db(read_only=False, path=db_path)
    try:
        ensure_schema(conn)
        cust = customer_id if customer_id and conn.execute("SELECT 1 FROM customers WHERE customer_id = ?", [customer_id]).fetchone() else None
        conn.execute("INSERT OR IGNORE INTO agent_runs (run_id, customer_id, started_at) VALUES (?,?,?)", [run_id, cust, _now()])
        conn.commit()
    finally:
        conn.close()


def finish_run(run_id: str, ticket_id: str | None, final_decision: str | None, evaluator_score: float | None, trace: list, db_path=None) -> None:
    conn = open_db(read_only=False, path=db_path)
    try:
        conn.execute("UPDATE agent_runs SET ticket_id = COALESCE(?, ticket_id), final_decision = ?, evaluator_score = ?, trace_json = ? WHERE run_id = ?",
                     [ticket_id, final_decision, evaluator_score, json.dumps(trace, default=str), run_id])
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_run(run_id: str, db_path=None) -> dict | None:
    conn = open_db(read_only=True, path=db_path)
    try:
        r = conn.execute("SELECT * FROM agent_runs WHERE run_id = ?", [run_id]).fetchone()
        if r is None:
            return None
        d = dict(r)
        d["trace"] = json.loads(d.pop("trace_json") or "[]")
        return d
    finally:
        conn.close()

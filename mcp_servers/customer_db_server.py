"""Step 15 - MCP server: customer database, READ-ONLY.   Five tools:
    get_customer(customer_id)
    get_ticket_history(customer_id, days, status, limit)
    get_invoices(customer_id, status, limit)
    get_outages(city, from_date, to_date)
    count_recent_outages(customer_id, window_days)

Safety by design:
  * The database file is opened with mode=ro (read-only inside SQLite). A buggy or tricked agent cannot change data here.
  * Only parameterised SQL (? placeholders). Values are never glued into the SQL text.
  * Strict input checks and a fixed output shape (see mcp_servers/common.py). Every call goes to the audit log.
  * Every query uses an index from schema.sql (the comment on each tool says which).
  * These tools report FACTS (counts, lists). Policy decisions ("is this refundable?") belong to the Resolution agent + RAG.

Run as a real MCP server (stdio):  python mcp_servers/customer_db_server.py
Or use CustomerDB directly in Python (same code, no process): from mcp_servers.customer_db_server import CustomerDB
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.db.queries import FMT, densest_window, qualifying_outages   # noqa: E402
from mcp_servers.common import (AuditLog, ToolError, guarded, new_mcp_server, open_db, v_choice,   # noqa: E402
                                v_customer_id, v_date, v_int, v_text)
from settings import get_settings                                         # noqa: E402

TICKET_STATUSES = ("open", "in_progress", "resolved", "closed")
INVOICE_STATUSES = ("paid", "unpaid", "overdue", "refunded")


def _rows(cursor) -> list[dict]:
    return [dict(r) for r in cursor.fetchall()]


class CustomerDB:
    """The five tools as plain Python methods. Each returns the envelope {"ok": ..., "data"/"error": ...}."""

    server_name = "customer_db"

    def __init__(self, db_path=None, now: datetime | None = None, thresholds: dict | None = None) -> None:
        s = get_settings()
        self.conn = open_db(read_only=True, path=db_path)          # <- the read-only guardrail
        self.now = now or s.now()
        self.thr = thresholds or s.thresholds()
        self.audit = AuditLog(self.server_name, db_path)
        g = guarded(self.audit)
        # wrap every public tool with validation-envelope + audit logging
        for name in ("get_customer", "get_ticket_history", "get_invoices", "get_outages", "count_recent_outages"):
            setattr(self, name, g(getattr(self, "_" + name)))

    # ---------- tools (the underscore versions raise ToolError; the public versions return envelopes) ----------
    def _get_customer(self, customer_id: str) -> dict:
        """Customer profile + current subscription + plan.   Uses: primary keys."""
        cid = v_customer_id(customer_id)
        row = self.conn.execute(
            """SELECT c.customer_id, c.name, c.email, c.phone, c.city, c.segment, c.signup_date, c.tenure_months,
                      s.sub_id, s.plan_id, s.status AS subscription_status, s.start_date, s.end_date,
                      p.name AS plan_name, p.monthly_price, p.sla_hours, p.refund_eligible
               FROM customers c JOIN subscriptions s ON s.customer_id = c.customer_id
               JOIN service_plans p ON p.plan_id = s.plan_id WHERE c.customer_id = ?""", [cid]).fetchone()
        if row is None:
            raise ToolError("NOT_FOUND", f"no customer {cid}")
        out = dict(row)
        out["refund_eligible"] = bool(out["refund_eligible"])
        return out

    def _get_ticket_history(self, customer_id: str, days: int = 90, status: str | None = None, limit: int = 50) -> dict:
        """Tickets of one customer, newest first.   Uses: idx_tickets_customer_created."""
        cid = v_customer_id(customer_id)
        days, limit = v_int("days", days, 1, 3650), v_int("limit", limit, 1, 200)
        status = v_choice("status", status, TICKET_STATUSES)
        since = (self.now - timedelta(days=days)).strftime(FMT)
        sql = "SELECT ticket_id, category, description, status, created_at, resolved_at, resolution, sentiment FROM tickets WHERE customer_id = ? AND created_at >= ?"
        args: list = [cid, since]
        if status:
            sql += " AND status = ?"
            args.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        tickets = _rows(self.conn.execute(sql, args + [limit]))
        return {"customer_id": cid, "days": days, "since": since, "count": len(tickets), "tickets": tickets}

    def _get_invoices(self, customer_id: str, status: str | None = None, limit: int = 12) -> dict:
        """Invoices of one customer, newest first.   Uses: idx_invoices_customer_status (or customer index)."""
        cid = v_customer_id(customer_id)
        limit, status = v_int("limit", limit, 1, 60), v_choice("status", status, INVOICE_STATUSES)
        sql = "SELECT invoice_id, issue_date, due_date, amount, status FROM invoices WHERE customer_id = ?"
        args: list = [cid]
        if status:
            sql += " AND status = ?"
            args.append(status)
        sql += " ORDER BY issue_date DESC LIMIT ?"
        inv = _rows(self.conn.execute(sql, args + [limit]))
        overdue = self.conn.execute("SELECT COUNT(*) FROM invoices WHERE customer_id = ? AND status = 'overdue'", [cid]).fetchone()[0]
        return {"customer_id": cid, "count": len(inv), "overdue_count": overdue, "invoices": inv}

    def _get_outages(self, city: str, from_date: str, to_date: str) -> dict:
        """Outages in a city between two dates.   Uses: idx_outages_city_start."""
        city, a, b = v_text("city", city), v_date("from_date", from_date), v_date("to_date", to_date)
        if a > b:
            raise ToolError("VALIDATION_ERROR", "from_date must not be after to_date")
        out = _rows(self.conn.execute(
            """SELECT outage_id, city, start_time, end_time, cause, severity FROM outages
               WHERE city = ? COLLATE NOCASE AND start_time >= ? AND start_time <= ? ORDER BY start_time""", [city, a, b]))
        return {"city": city, "from": a, "to": b, "count": len(out), "outages": out}

    def _count_recent_outages(self, customer_id: str, window_days: int | None = None) -> dict:
        """The busiest `window_days` stretch of qualifying outages inside the claim window (sliding window / two pointers).
        'Qualifying' = in the customer's city, while the subscription was active, not planned maintenance."""
        cid = v_customer_id(customer_id)
        v, lists = self.thr["values"], self.thr["lists"]
        window = v_int("window_days", window_days if window_days is not None else v["window_days"], 1, 60)
        if self.conn.execute("SELECT 1 FROM customers WHERE customer_id = ?", [cid]).fetchone() is None:
            raise ToolError("NOT_FOUND", f"no customer {cid}")
        outs = qualifying_outages(self.conn, cid, self.now, v["claim_window_days"], lists["excluded_outage_causes"])
        dense = densest_window(outs, window)
        return {"customer_id": cid, "window_days": window, "claim_window_days": v["claim_window_days"],
                "as_of": self.now.strftime(FMT), "qualifying_outages_in_claim_window": len(outs),
                "max_outages_in_window": len(dense), "outage_ids_in_densest_window": [o["outage_id"] for o in dense],
                "densest_window": [dict(o) for o in dense]}


TOOL_NAMES = ("get_customer", "get_ticket_history", "get_invoices", "get_outages", "count_recent_outages")


def build_server(db: CustomerDB | None = None):
    """Create the MCP server object. Works with the MCP Python SDK v2 (MCPServer) and v1 (FastMCP)."""
    db = db or CustomerDB()
    server = new_mcp_server("voxnerve-customer-db")

    # The MCP library builds the tool's input schema from these type hints, so agents see exact types.
    @server.tool()
    def get_customer(customer_id: str, caller: str = "unknown") -> dict:
        """Customer profile, current subscription and plan (price, SLA hours, refund eligibility). Read-only."""
        return db.get_customer(customer_id, caller=caller)

    @server.tool()
    def get_ticket_history(customer_id: str, days: int = 90, status: str | None = None, limit: int = 50, caller: str = "unknown") -> dict:
        """Tickets of one customer from the last `days` days (1-3650), newest first. status: open, in_progress, resolved or closed. Read-only."""
        return db.get_ticket_history(customer_id, days=days, status=status, limit=limit, caller=caller)

    @server.tool()
    def get_invoices(customer_id: str, status: str | None = None, limit: int = 12, caller: str = "unknown") -> dict:
        """Invoices of one customer, newest first, with the count of overdue ones. status: paid, unpaid, overdue or refunded. Read-only."""
        return db.get_invoices(customer_id, status=status, limit=limit, caller=caller)

    @server.tool()
    def get_outages(city: str, from_date: str, to_date: str, caller: str = "unknown") -> dict:
        """Network outages in a city between two dates (format 2026-11-24). Read-only."""
        return db.get_outages(city, from_date, to_date, caller=caller)

    @server.tool()
    def count_recent_outages(customer_id: str, window_days: int = 7, caller: str = "unknown") -> dict:
        """Most qualifying outages the customer had inside any rolling `window_days` stretch of the last 30 days. Read-only."""
        return db.count_recent_outages(customer_id, window_days=window_days, caller=caller)

    return server


if __name__ == "__main__":
    build_server().run()          # stdio transport: an agent (MCP client) starts this file as a subprocess and talks to it

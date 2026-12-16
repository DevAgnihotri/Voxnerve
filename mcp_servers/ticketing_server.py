"""Step 16 - MCP server 1/4: TICKETING.   Tools: create_ticket, update_ticket, close_ticket.

Safety: ticket status follows the state machine in backend/db/models.py (open -> in_progress -> resolved -> closed).
A jump like open -> closed is refused with ILLEGAL_TRANSITION. Only callers in WRITE_CALLERS may use write tools.
Run as MCP server:  python mcp_servers/ticketing_server.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.db.models import IllegalTransition, assert_transition                        # noqa: E402
from mcp_servers.common import (AuditLog, ToolError, guarded, new_mcp_server, open_db,    # noqa: E402
                                v_choice, v_customer_id)
from mcp_servers.write_schema import ensure_schema                                        # noqa: E402
from settings import get_settings                                                         # noqa: E402

WRITE_CALLERS = {"resolution_agent", "approval_node", "execution_node", "supervisor", "demo_mcp"}   # the Evaluator is NOT here
CATEGORIES = tuple(json.loads((ROOT / "labels.json").read_text(encoding="utf-8"))["intents"])
SENTIMENTS = ("negative", "neutral", "positive")


class Ticketing:
    server_name = "ticketing"

    def __init__(self, db_path=None) -> None:
        self.settings = get_settings()
        self.conn = open_db(read_only=False, path=db_path)
        ensure_schema(self.conn)
        self.audit = AuditLog(self.server_name, db_path)
        g = guarded(self.audit, {n: WRITE_CALLERS for n in ("create_ticket", "update_ticket", "close_ticket")})
        for name in ("create_ticket", "update_ticket", "close_ticket"):
            setattr(self, name, g(getattr(self, "_" + name)))

    def _now(self) -> str:
        return self.settings.now().strftime("%Y-%m-%d %H:%M:%S")

    def _ticket(self, ticket_id: str):
        row = self.conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", [ticket_id]).fetchone()
        if row is None:
            raise ToolError("NOT_FOUND", f"no ticket {ticket_id}")
        return row

    def _create_ticket(self, customer_id: str, category: str, description: str, sentiment: str | None = None) -> dict:
        cid = v_customer_id(customer_id)
        v_choice("category", category, CATEGORIES, optional=False)
        v_choice("sentiment", sentiment, SENTIMENTS)
        if not isinstance(description, str) or not 5 <= len(description.strip()) <= 1000:
            raise ToolError("VALIDATION_ERROR", "description must be 5 to 1000 characters")
        if self.conn.execute("SELECT 1 FROM customers WHERE customer_id = ?", [cid]).fetchone() is None:
            raise ToolError("NOT_FOUND", f"no customer {cid}")
        nxt = self.conn.execute("SELECT COALESCE(MAX(CAST(SUBSTR(ticket_id, 2) AS INTEGER)), 0) + 1 FROM tickets").fetchone()[0]
        tid = f"T{nxt:05d}"
        self.conn.execute("INSERT INTO tickets (ticket_id, customer_id, category, description, status, created_at, sentiment) "
                          "VALUES (?,?,?,?,?,?,?)", [tid, cid, category, description.strip(), "open", self._now(), sentiment])
        self.conn.commit()
        return {"ticket_id": tid, "customer_id": cid, "status": "open", "category": category}

    def _move(self, ticket_id: str, new_status: str, resolution: str | None) -> dict:
        row = self._ticket(ticket_id)
        try:
            assert_transition("ticket", row["status"], new_status)       # the state machine decides, not us
        except IllegalTransition as exc:
            raise ToolError("ILLEGAL_TRANSITION", str(exc)) from exc
        if new_status in ("resolved", "closed") and not (resolution or row["resolution"]):
            raise ToolError("VALIDATION_ERROR", "a resolution text is required to resolve or close a ticket")
        self.conn.execute("UPDATE tickets SET status = ?, resolution = COALESCE(?, resolution), "
                          "resolved_at = CASE WHEN ? = 'resolved' THEN ? ELSE resolved_at END WHERE ticket_id = ?",
                          [new_status, resolution, new_status, self._now(), ticket_id])
        self.conn.commit()
        return {"ticket_id": ticket_id, "old_status": row["status"], "status": new_status}

    def _update_ticket(self, ticket_id: str, status: str, resolution: str | None = None) -> dict:
        v_choice("status", status, ("in_progress", "resolved", "closed"), optional=False)
        return self._move(ticket_id, status, resolution)

    def _close_ticket(self, ticket_id: str, resolution: str | None = None) -> dict:
        return self._move(ticket_id, "closed", resolution)


def build_server(impl: Ticketing | None = None):
    impl = impl or Ticketing()
    server = new_mcp_server("voxnerve-ticketing")

    @server.tool()
    def create_ticket(customer_id: str, category: str, description: str, sentiment: str | None = None, caller: str = "unknown") -> dict:
        """Open a new ticket (status open). category = one of the 10 intents, sentiment = negative/neutral/positive."""
        return impl.create_ticket(customer_id, category, description, sentiment, caller=caller)

    @server.tool()
    def update_ticket(ticket_id: str, status: str, resolution: str | None = None, caller: str = "unknown") -> dict:
        """Move a ticket forward: in_progress, resolved or closed. Illegal jumps are refused."""
        return impl.update_ticket(ticket_id, status, resolution, caller=caller)

    @server.tool()
    def close_ticket(ticket_id: str, resolution: str | None = None, caller: str = "unknown") -> dict:
        """Close a RESOLVED ticket."""
        return impl.close_ticket(ticket_id, resolution, caller=caller)

    return server


if __name__ == "__main__":
    build_server().run()

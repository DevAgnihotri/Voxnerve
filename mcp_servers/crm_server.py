"""Step 16 - MCP server 2/4: CRM.   Tools: log_interaction, update_customer_note.
APPEND-ONLY: both tools only add rows. Database triggers (write_schema.py) refuse UPDATE and DELETE on these tables.
Run as MCP server:  python mcp_servers/crm_server.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mcp_servers.common import AuditLog, ToolError, guarded, new_mcp_server, open_db, v_choice, v_customer_id   # noqa: E402
from mcp_servers.ticketing_server import WRITE_CALLERS                                                         # noqa: E402
from mcp_servers.write_schema import ensure_schema                                                             # noqa: E402
from settings import get_settings                                                                              # noqa: E402

CHANNELS = ("chat", "email", "phone", "system")


def _text(name: str, value, lo: int, hi: int) -> str:
    if not isinstance(value, str) or not lo <= len(value.strip()) <= hi:
        raise ToolError("VALIDATION_ERROR", f"{name} must be {lo} to {hi} characters")
    return value.strip()


class CRM:
    server_name = "crm"

    def __init__(self, db_path=None) -> None:
        self.settings = get_settings()
        self.conn = open_db(read_only=False, path=db_path)
        ensure_schema(self.conn)
        self.audit = AuditLog(self.server_name, db_path)
        g = guarded(self.audit, {n: WRITE_CALLERS for n in ("log_interaction", "update_customer_note")})
        for name in ("log_interaction", "update_customer_note"):
            setattr(self, name, g(getattr(self, "_" + name)))

    def _check_customer(self, cid: str) -> None:
        if self.conn.execute("SELECT 1 FROM customers WHERE customer_id = ?", [cid]).fetchone() is None:
            raise ToolError("NOT_FOUND", f"no customer {cid}")

    def _log_interaction(self, customer_id: str, channel: str, summary: str, run_id: str | None = None, actor: str = "agent") -> dict:
        cid = v_customer_id(customer_id)
        v_choice("channel", channel, CHANNELS, optional=False)
        summary = _text("summary", summary, 5, 1000)
        self._check_customer(cid)
        cur = self.conn.execute("INSERT INTO crm_log (ts, customer_id, channel, summary, run_id, actor) VALUES (?,?,?,?,?,?)",
                                [self.settings.now().strftime("%Y-%m-%d %H:%M:%S"), cid, channel, summary, run_id, actor])
        self.conn.commit()
        return {"log_id": cur.lastrowid, "customer_id": cid}

    def _update_customer_note(self, customer_id: str, note: str, author: str = "agent") -> dict:
        """Adds a NEW note row. The newest note is the current one; older notes stay as history."""
        cid = v_customer_id(customer_id)
        note = _text("note", note, 3, 1000)
        self._check_customer(cid)
        cur = self.conn.execute("INSERT INTO customer_notes (ts, customer_id, note, author) VALUES (?,?,?,?)",
                                [self.settings.now().strftime("%Y-%m-%d %H:%M:%S"), cid, note, author])
        self.conn.commit()
        return {"note_id": cur.lastrowid, "customer_id": cid}


def build_server(impl: CRM | None = None):
    impl = impl or CRM()
    server = new_mcp_server("voxnerve-crm")

    @server.tool()
    def log_interaction(customer_id: str, channel: str, summary: str, run_id: str | None = None, actor: str = "agent", caller: str = "unknown") -> dict:
        """Add one line to the customer's interaction history. channel: chat, email, phone or system. Append-only."""
        return impl.log_interaction(customer_id, channel, summary, run_id, actor, caller=caller)

    @server.tool()
    def update_customer_note(customer_id: str, note: str, author: str = "agent", caller: str = "unknown") -> dict:
        """Add a new customer note (older notes are kept as history)."""
        return impl.update_customer_note(customer_id, note, author, caller=caller)

    return server


if __name__ == "__main__":
    build_server().run()

"""Step 22 - The "hands" of the system: thin helpers over the 4 write-MCP servers (Step 16), used ONLY by the graph's
approval / execution nodes. The Resolution agent never touches this file (it only drafts).
Every call carries caller="execution_node", so the audit log shows who did what, and PERMISSION_DENIED protects the rest.
Each helper returns the envelope's data or raises ActionError (a failed write is never silently ignored).
"""
from __future__ import annotations

from mcp_servers.billing_server import Billing
from mcp_servers.crm_server import CRM
from mcp_servers.email_server import Email
from mcp_servers.ticketing_server import Ticketing

CALLER = "execution_node"


class ActionError(RuntimeError):
    pass


def _data(res: dict):
    if not res["ok"]:
        raise ActionError(f"{res['error']['code']}: {res['error']['message']}")
    return res["data"]


class Actions:
    def __init__(self, db_path=None, outbox_dir=None) -> None:
        self.db_path = db_path
        self.tickets, self.crm = Ticketing(db_path), CRM(db_path)
        self.billing, self.email = Billing(db_path), Email(db_path, outbox_dir)

    def open_ticket(self, customer_id: str, category: str, text: str, sentiment: str | None, status: str = "in_progress") -> str:
        tid = _data(self.tickets.create_ticket(customer_id, category, text[:1000], sentiment, caller=CALLER))["ticket_id"]
        if status in ("in_progress", "resolved", "closed"):
            _data(self.tickets.update_ticket(tid, "in_progress", caller=CALLER))
        return tid

    def move_ticket(self, ticket_id: str, status: str, resolution: str) -> None:
        """Walks the state machine one step at a time: in_progress -> resolved -> closed."""
        row = self.tickets.conn.execute("SELECT status FROM tickets WHERE ticket_id = ?", [ticket_id]).fetchone()
        order = ["open", "in_progress", "resolved", "closed"]
        for nxt in order[order.index(row["status"]) + 1: order.index(status) + 1]:
            _data(self.tickets.update_ticket(ticket_id, nxt, resolution, caller=CALLER))

    def log(self, customer_id: str, summary: str, run_id: str) -> None:
        _data(self.crm.log_interaction(customer_id, "system", summary[:1000], run_id, "execution_node", caller=CALLER))

    def note(self, customer_id: str, note: str) -> None:
        _data(self.crm.update_customer_note(customer_id, note[:1000], "execution_node", caller=CALLER))

    def send(self, customer_id: str, kind: str, subject: str, body: str, key: str, ticket_id=None, refund_id=None) -> dict:
        return _data(self.email.send_email(customer_id, subject, body, kind, ticket_id, refund_id, key, caller=CALLER))

    def request_refund(self, customer_id: str, amount: int, ticket_id: str, key: str) -> str:
        return _data(self.billing.create_refund_request(customer_id, amount, ticket_id, key, caller=CALLER))["refund_id"]

    def execute_refund(self, refund_id: str) -> dict:
        return _data(self.billing.execute_refund(refund_id, caller=CALLER))

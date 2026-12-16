"""Step 16 - MCP server 3/4: BILLING.   Tools: create_refund_request, execute_refund.

THE important safety rules (all enforced here, in code, not in a prompt):
  1. create_refund_request only makes a refund in status pending_approval. It never moves money.
  2. execute_refund works ONLY if the refund is `approved` AND an approved row exists in the approvals table.
     Otherwise it returns BLOCKED. An agent cannot approve (approval is backend/approvals.py, which is not a tool).
  3. Idempotency: the same idempotency_key creates ONE refund. Executing an already executed refund returns
     already_executed=true and does not pay again.
  4. The amount is capped by the plan price (nobody gets more than one month of plan).
Run as MCP server:  python mcp_servers/billing_server.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mcp_servers.common import AuditLog, ToolError, guarded, new_mcp_server, open_db, v_customer_id, v_int   # noqa: E402
from mcp_servers.ticketing_server import WRITE_CALLERS                                                      # noqa: E402
from mcp_servers.write_schema import ensure_schema                                                          # noqa: E402
from settings import get_settings                                                                           # noqa: E402

KEY = re.compile(r"^[\w\-:]{6,80}$")
REFUND_ID = re.compile(r"^R\d{4,8}$")


class Billing:
    server_name = "billing"

    def __init__(self, db_path=None) -> None:
        self.settings = get_settings()
        self.conn = open_db(read_only=False, path=db_path)
        ensure_schema(self.conn)
        self.audit = AuditLog(self.server_name, db_path)
        g = guarded(self.audit, {n: WRITE_CALLERS for n in ("create_refund_request", "execute_refund")})
        for name in ("create_refund_request", "execute_refund"):
            setattr(self, name, g(getattr(self, "_" + name)))

    def _create_refund_request(self, customer_id: str, amount: int, ticket_id: str | None, idempotency_key: str) -> dict:
        cid = v_customer_id(customer_id)
        amount = v_int("amount", amount, 1, 100000)
        if not isinstance(idempotency_key, str) or not KEY.match(idempotency_key):
            raise ToolError("VALIDATION_ERROR", "idempotency_key must be 6-80 characters (letters, digits, - _ :)")
        existing = self.conn.execute("SELECT * FROM refunds WHERE idempotency_key = ?", [idempotency_key]).fetchone()
        if existing is not None:                                  # replay: same key -> same refund, nothing new is created
            return {**dict(existing), "replayed": True}
        plan = self.conn.execute("SELECT p.monthly_price AS price_inr FROM subscriptions s JOIN service_plans p ON p.plan_id = s.plan_id "
                                 "WHERE s.customer_id = ?", [cid]).fetchone()
        if plan is None:
            raise ToolError("NOT_FOUND", f"no subscription for {cid}")
        if amount > plan["price_inr"]:
            raise ToolError("AMOUNT_TOO_HIGH", f"Rs {amount} is more than one month of the plan (Rs {plan['price_inr']})")
        if ticket_id is not None and self.conn.execute("SELECT 1 FROM tickets WHERE ticket_id = ? AND customer_id = ?", [ticket_id, cid]).fetchone() is None:
            raise ToolError("NOT_FOUND", f"ticket {ticket_id} does not exist for {cid}")
        nxt = self.conn.execute("SELECT COALESCE(MAX(CAST(SUBSTR(refund_id, 2) AS INTEGER)), 0) + 1 FROM refunds").fetchone()[0]
        rid = f"R{nxt:04d}"
        self.conn.execute("INSERT INTO refunds (refund_id, customer_id, ticket_id, amount, status, created_at, idempotency_key) VALUES (?,?,?,?,?,?,?)",
                          [rid, cid, ticket_id, amount, "pending_approval", self.settings.now().strftime("%Y-%m-%d %H:%M:%S"), idempotency_key])
        self.conn.commit()
        return {"refund_id": rid, "customer_id": cid, "ticket_id": ticket_id, "amount": amount, "status": "pending_approval", "replayed": False}

    def _execute_refund(self, refund_id: str) -> dict:
        if not isinstance(refund_id, str) or not REFUND_ID.match(refund_id):
            raise ToolError("VALIDATION_ERROR", "refund_id must look like R0123")
        self.conn.execute("BEGIN IMMEDIATE")                      # lock: two executes at once cannot both pay
        try:
            r = self.conn.execute("SELECT * FROM refunds WHERE refund_id = ?", [refund_id]).fetchone()
            if r is None:
                raise ToolError("NOT_FOUND", f"no refund {refund_id}")
            if r["status"] == "executed":
                self.conn.rollback()
                return {"refund_id": refund_id, "status": "executed", "already_executed": True, "amount": r["amount"]}
            appr = self.conn.execute("SELECT 1 FROM approvals WHERE status = 'approved' AND json_extract(proposed_action, '$.refund_id') = ?",
                                     [refund_id]).fetchone()
            if r["status"] != "approved" or appr is None:
                raise ToolError("BLOCKED", f"refund {refund_id} is '{r['status']}'. Money moves only after a human approval is recorded.")
            self.conn.execute("UPDATE refunds SET status = 'executed' WHERE refund_id = ?", [refund_id])
            self.conn.commit()
            return {"refund_id": refund_id, "status": "executed", "already_executed": False, "amount": r["amount"], "approved_by": r["approved_by"]}
        except Exception:
            if self.conn.in_transaction:
                self.conn.rollback()
            raise


def build_server(impl: Billing | None = None):
    impl = impl or Billing()
    server = new_mcp_server("voxnerve-billing")

    @server.tool()
    def create_refund_request(customer_id: str, amount: int, idempotency_key: str, ticket_id: str | None = None, caller: str = "unknown") -> dict:
        """Create a refund in status pending_approval (no money moves). Same idempotency_key = same refund."""
        return impl.create_refund_request(customer_id, amount, ticket_id, idempotency_key, caller=caller)

    @server.tool()
    def execute_refund(refund_id: str, caller: str = "unknown") -> dict:
        """Pay an APPROVED refund. Returns BLOCKED unless a human approval exists. Safe to call twice."""
        return impl.execute_refund(refund_id, caller=caller)

    return server


if __name__ == "__main__":
    build_server().run()

"""Step 16 - The human approval gate.   (NOT an MCP tool, on purpose.)

Why this is a plain Python function and not an MCP tool: agents can only call MCP tools. If "approve" were a tool, an agent
could approve its own refund. Only the human-facing code (the React dashboard's API in Step 23, or scripts/demo_mcp.py)
imports this file.

Rule (from thresholds.json -> auto_approve_limit_inr, the "Rs 500 rule" in the knowledge base):
    amount <= limit  -> a normal reviewer OR a senior reviewer may approve
    amount >  limit  -> ONLY a senior reviewer may approve
A refund that was rejected, or is not waiting for approval, cannot be approved.
"""
from __future__ import annotations

import json
import sqlite3
import uuid

from backend.db.models import REFUND_TRANSITIONS, IllegalTransition, assert_transition
from mcp_servers.common import open_db
from mcp_servers.write_schema import ensure_schema
from settings import get_settings

ROLES = ("reviewer", "senior")
DECISIONS = ("approved", "rejected")


class ApprovalError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def record_approval(refund_id: str, reviewer: str, role: str, decision: str, run_id: str | None = None, db_path=None) -> dict:
    """Human decision on one refund. Returns the approval row. Raises ApprovalError on any rule break."""
    if role not in ROLES:
        raise ApprovalError("BAD_ROLE", f"role must be one of {list(ROLES)}")
    if decision not in DECISIONS:
        raise ApprovalError("BAD_DECISION", f"decision must be one of {list(DECISIONS)}")
    if not reviewer or not reviewer.strip():
        raise ApprovalError("BAD_REVIEWER", "reviewer name is required (it goes into the audit trail)")
    s = get_settings()
    limit = s.thresholds()["values"]["auto_approve_limit_inr"]
    now = s.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = open_db(read_only=False, path=db_path)
    try:
        ensure_schema(conn)
        conn.execute("BEGIN IMMEDIATE")                         # lock first: two reviewers cannot decide the same refund at once
        refund = conn.execute("SELECT * FROM refunds WHERE refund_id = ?", [refund_id]).fetchone()
        if refund is None:
            raise ApprovalError("NOT_FOUND", f"no refund {refund_id}")
        new_status = "approved" if decision == "approved" else "rejected"
        try:
            assert_transition("refund", refund["status"], new_status)
        except IllegalTransition as exc:
            raise ApprovalError("ILLEGAL_STATE", str(exc)) from exc
        if decision == "approved" and refund["amount"] > limit and role != "senior":
            raise ApprovalError("SENIOR_REQUIRED", f"Rs {refund['amount']} is above the Rs {limit} limit: only a senior reviewer can approve")
        # the approvals table needs a run_id; a manual approval gets a tiny stand-in run so the foreign key is satisfied
        run_id = run_id or f"manual-{refund_id}"
        conn.execute("INSERT OR IGNORE INTO agent_runs (run_id, ticket_id, customer_id, started_at, final_decision) VALUES (?,?,?,?,?)",
                     [run_id, refund["ticket_id"], refund["customer_id"], now, "refund"])
        approval_id = "A" + uuid.uuid4().hex[:8].upper()
        proposed = json.dumps({"refund_id": refund_id, "amount_inr": refund["amount"], "role": role})
        conn.execute("INSERT INTO approvals (approval_id, run_id, proposed_action, status, reviewer, decided_at) VALUES (?,?,?,?,?,?)",
                     [approval_id, run_id, proposed, "approved" if decision == "approved" else "rejected", reviewer.strip(), now])
        conn.execute("UPDATE refunds SET status = ?, approved_by = ? WHERE refund_id = ?", [new_status, reviewer.strip(), refund_id])
        conn.commit()
        return {"approval_id": approval_id, "refund_id": refund_id, "decision": decision, "reviewer": reviewer.strip(), "role": role,
                "refund_status": new_status}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


__all__ = ["record_approval", "ApprovalError", "REFUND_TRANSITIONS"]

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


# ---------------------------------------------------------------------------------------------------------------------
# Step 22: the graph PAUSES at the approval step. The pause is stored as a row in `approvals` with status "pending".
# A human (dashboard / API / demo script) later calls decide_approval(). Still plain Python, still NOT an MCP tool.
# ---------------------------------------------------------------------------------------------------------------------
def request_approval(run_id: str, proposed: dict, db_path=None) -> str:
    """Create a pending approval row for a run. `proposed` = {"kind","amount_inr","refund_id"?, "senior_required", "customer_id", ...}."""
    now = get_settings().now().strftime("%Y-%m-%d %H:%M:%S")
    conn = open_db(read_only=False, path=db_path)
    try:
        ensure_schema(conn)
        existing = conn.execute("SELECT approval_id FROM approvals WHERE run_id = ? AND status = 'pending'", [run_id]).fetchone()
        if existing:                                              # asking twice for the same run must not create two rows
            return existing["approval_id"]
        approval_id = "A" + uuid.uuid4().hex[:8].upper()
        conn.execute("INSERT INTO approvals (approval_id, run_id, proposed_action, status) VALUES (?,?,?,?)",
                     [approval_id, run_id, json.dumps(proposed), "pending"])
        conn.commit()
        return approval_id
    finally:
        conn.close()


def list_approvals(status: str | None = "pending", db_path=None) -> list[dict]:
    conn = open_db(read_only=True, path=db_path)
    try:
        sql, args = "SELECT * FROM approvals", []
        if status:
            sql, args = sql + " WHERE status = ?", [status]
        rows = conn.execute(sql + " ORDER BY approval_id", args).fetchall()
        return [{**dict(r), "proposed_action": json.loads(r["proposed_action"])} for r in rows]
    finally:
        conn.close()


def decide_approval(approval_id: str, reviewer: str, role: str, decision: str, db_path=None) -> dict:
    """Human decision on a pending approval. Refund approvals also move the refund (pending_approval -> approved/rejected)."""
    if role not in ROLES:
        raise ApprovalError("BAD_ROLE", f"role must be one of {list(ROLES)}")
    if decision not in DECISIONS:
        raise ApprovalError("BAD_DECISION", f"decision must be one of {list(DECISIONS)}")
    if not reviewer or not reviewer.strip():
        raise ApprovalError("BAD_REVIEWER", "reviewer name is required (it goes into the audit trail)")
    s = get_settings()
    now = s.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = open_db(read_only=False, path=db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM approvals WHERE approval_id = ?", [approval_id]).fetchone()
        if row is None:
            raise ApprovalError("NOT_FOUND", f"no approval {approval_id}")
        if row["status"] != "pending":
            raise ApprovalError("ALREADY_DECIDED", f"approval {approval_id} is already {row['status']}")
        proposed = json.loads(row["proposed_action"])
        if decision == "approved" and proposed.get("senior_required") and role != "senior":
            raise ApprovalError("SENIOR_REQUIRED", "this case needs a senior reviewer (amount above the limit or a cancelled subscription)")
        rid = proposed.get("refund_id")
        if rid:
            refund = conn.execute("SELECT * FROM refunds WHERE refund_id = ?", [rid]).fetchone()
            new_status = "approved" if decision == "approved" else "rejected"
            try:
                assert_transition("refund", refund["status"], new_status)
            except IllegalTransition as exc:
                raise ApprovalError("ILLEGAL_STATE", str(exc)) from exc
            conn.execute("UPDATE refunds SET status = ?, approved_by = ? WHERE refund_id = ?", [new_status, reviewer.strip(), rid])
        conn.execute("UPDATE approvals SET status = ?, reviewer = ?, decided_at = ? WHERE approval_id = ?",
                     [decision, reviewer.strip(), now, approval_id])
        conn.commit()
        return {"approval_id": approval_id, "decision": decision, "reviewer": reviewer.strip(), "role": role, "run_id": row["run_id"], "proposed": proposed}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


__all__ = ["record_approval", "request_approval", "list_approvals", "decide_approval", "ApprovalError", "REFUND_TRANSITIONS"]

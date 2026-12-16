"""Step 7 - Shared constants and state machines (plain Python, no ORM).

Why no SQLAlchemy: the standard-library sqlite3 module is enough for this project,
needs nothing extra to install, and parameterised SQL is exactly what the MCP servers need.
The table layout itself lives in backend/db/schema.sql.
"""
from __future__ import annotations

# The 10 table names, in the order they must be loaded (parents before children).
SEED_TABLES = ["service_plans", "customers", "subscriptions", "invoices", "outages", "tickets", "refunds"]
RUNTIME_TABLES = ["agent_runs", "approvals", "memory_facts", "mcp_audit_log"]

TICKET_STATUSES = ("open", "in_progress", "resolved", "closed")
REFUND_STATUSES = ("draft", "pending_approval", "approved", "executed", "rejected")
APPROVAL_STATUSES = ("pending", "approved", "rejected")
INVOICE_STATUSES = ("paid", "unpaid", "overdue", "refunded")

# The decisions the Resolution agent may produce (6 from the plan + refund_blocked for the overdue-dues case).
ACTIONS = ("refund", "refund_blocked", "troubleshoot", "escalate", "merge_duplicate", "faq", "billing_adjust")

# State machines as "allowed next states" dictionaries. Anything not listed is illegal.
TICKET_TRANSITIONS = {
    "open": {"in_progress"},
    "in_progress": {"resolved"},
    "resolved": {"closed"},
    "closed": set(),
}
REFUND_TRANSITIONS = {
    "draft": {"pending_approval"},
    "pending_approval": {"approved", "rejected"},
    "approved": {"executed"},
    "executed": set(),
    "rejected": set(),
}
MACHINES = {"ticket": TICKET_TRANSITIONS, "refund": REFUND_TRANSITIONS}


class IllegalTransition(ValueError):
    """Raised when someone tries to jump to a state the state machine does not allow."""


def can_transition(machine: str, current: str, new: str) -> bool:
    """O(1): dictionary lookup + set membership."""
    return new in MACHINES[machine].get(current, set())


def assert_transition(machine: str, current: str, new: str) -> None:
    if not can_transition(machine, current, new):
        allowed = sorted(MACHINES[machine].get(current, set())) or "none (final state)"
        raise IllegalTransition(f"{machine}: cannot go {current!r} -> {new!r}. Allowed from {current!r}: {allowed}")

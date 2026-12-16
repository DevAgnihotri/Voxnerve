"""Step 7 - Small demo of the database safety features. It changes nothing in your data.

Run:  python scripts/demo_db.py
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from backend.db.models import IllegalTransition, assert_transition, can_transition   # noqa: E402
from backend.db.session import get_connection                                        # noqa: E402

console = Console()
rows = []


def attempt(label: str, fn) -> None:
    try:
        fn()
        rows.append((label, "[green]ALLOWED[/green]", ""))
    except (IllegalTransition, sqlite3.Error) as exc:
        rows.append((label, "[red]BLOCKED[/red]", f"{type(exc).__name__}: {str(exc)[:70]}"))


attempt("refund: pending_approval -> approved", lambda: assert_transition("refund", "pending_approval", "approved"))
attempt("refund: pending_approval -> executed (skips approval)", lambda: assert_transition("refund", "pending_approval", "executed"))
attempt("refund: executed -> pending_approval (going back)", lambda: assert_transition("refund", "executed", "pending_approval"))
attempt("ticket: open -> closed (skips steps)", lambda: assert_transition("ticket", "open", "closed"))

ro = get_connection(read_only=True)
attempt("read-only connection: DELETE FROM customers", lambda: ro.execute("DELETE FROM customers"))

rw = get_connection()


def bad_insert():
    rw.execute("INSERT INTO tickets (ticket_id, customer_id, category, description, status, created_at) "
               "VALUES ('T99999', 'C9999', 'network_outage', 'x', 'open', '2026-12-01 10:00:00')")


attempt("insert a ticket for a customer that does not exist", bad_insert)
rw.rollback()


def bad_status():
    rw.execute("UPDATE refunds SET status = 'banana' WHERE refund_id = 'R0001'")


attempt("set a refund status to 'banana'", bad_status)
rw.rollback()

t = Table(title="Database safety checks (BLOCKED is the good result for everything that should not work)")
for col in ("Attempt", "Result", "Reason"):
    t.add_column(col, overflow="fold")
for r in rows:
    t.add_row(*r)
console.print(t)

"""Step 7 - Reusable read queries (used by the seed check now, by the MCP server in Step 15).

Every function takes an open connection and uses ONLY parameterised SQL (the ? placeholders):
values are never pasted into the SQL string, which is what stops SQL injection.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

FMT = "%Y-%m-%d %H:%M:%S"


def _dt(text: str) -> datetime:
    return datetime.strptime(text, FMT)


def densest_window(rows: list[sqlite3.Row], window_days: int) -> list[sqlite3.Row]:
    """Sliding window / two pointers over rows sorted by start_time.
    Returns the rows of the window that contains the MOST outages. O(n)."""
    items = sorted(rows, key=lambda r: r["start_time"])
    span, best, best_left, left = timedelta(days=window_days), 0, 0, 0
    for right in range(len(items)):
        while _dt(items[right]["start_time"]) - _dt(items[left]["start_time"]) > span:
            left += 1
        if right - left + 1 > best:
            best, best_left = right - left + 1, left
    return items[best_left:best_left + best]


def qualifying_outages(conn, customer_id: str, now: datetime, claim_window_days: int,
                       excluded_causes: list[str]) -> list[sqlite3.Row]:
    """Outages in the customer's city that started while the subscription was active,
    inside the claim window, excluding planned maintenance. Uses idx_outages_city_start."""
    marks = ",".join("?" for _ in excluded_causes) or "''"
    sql = f"""
        SELECT o.outage_id, o.city, o.start_time, o.end_time, o.cause, o.severity
        FROM customers c
        JOIN subscriptions s ON s.customer_id = c.customer_id
        JOIN outages o       ON o.city = c.city
        WHERE c.customer_id = ?
          AND o.start_time >= s.start_date
          AND (s.end_date IS NULL OR o.start_time < date(s.end_date, '+1 day'))
          AND o.start_time >= ? AND o.start_time <= ?
          AND o.cause NOT IN ({marks})
        ORDER BY o.start_time"""
    claim_from = (now - timedelta(days=claim_window_days)).strftime(FMT)
    return conn.execute(sql, [customer_id, claim_from, now.strftime(FMT), *excluded_causes]).fetchall()


def compute_facts(conn, customer_id: str, now: datetime, thresholds: dict) -> dict:
    """Everything the Resolution agent needs to know about one customer, in one dict.
    The keys are identical to the 'facts' block that generate_mock_data.py wrote into scenarios.json,
    so the two can be compared directly."""
    v, lists = thresholds["values"], thresholds["lists"]
    cust = conn.execute(
        """SELECT c.city, c.segment, s.plan_id, s.status AS sub_status, s.end_date,
                  p.monthly_price, p.sla_hours
           FROM customers c JOIN subscriptions s ON s.customer_id = c.customer_id
           JOIN service_plans p ON p.plan_id = s.plan_id WHERE c.customer_id = ?""", [customer_id]).fetchone()
    outs = qualifying_outages(conn, customer_id, now, v["claim_window_days"], lists["excluded_outage_causes"])
    dense = densest_window(outs, v["window_days"])
    breach = any((_dt(o["end_time"]) - _dt(o["start_time"])).total_seconds() / 3600 > cust["sla_hours"] for o in dense)
    overdue = conn.execute("SELECT COUNT(*) FROM invoices WHERE customer_id = ? AND status = 'overdue'",
                           [customer_id]).fetchone()[0]
    tk30 = conn.execute("SELECT COUNT(*) FROM tickets WHERE customer_id = ? AND created_at >= ?",
                        [customer_id, (now - timedelta(days=v["escalation_window_days"])).strftime(FMT)]).fetchone()[0]
    total_tk = conn.execute("SELECT COUNT(*) FROM tickets WHERE customer_id = ?", [customer_id]).fetchone()[0]
    dup = [r[0] for r in conn.execute(
        """SELECT ticket_id FROM tickets WHERE customer_id = ? AND category = 'network_outage'
           AND status IN ('open', 'in_progress') AND created_at >= ? ORDER BY created_at""",
        [customer_id, (now - timedelta(days=v["duplicate_window_days"])).strftime(FMT)])]
    latest = conn.execute("SELECT amount FROM invoices WHERE customer_id = ? ORDER BY issue_date DESC LIMIT 1",
                          [customer_id]).fetchone()[0]
    return dict(
        city=cust["city"], plan_id=cust["plan_id"], plan_price=cust["monthly_price"], plan_sla_hours=cust["sla_hours"],
        segment=cust["segment"], subscription_status=cust["sub_status"], subscription_end_date=cust["end_date"],
        max_outages_in_7d_window_last_30d=len(dense),
        outages_started_last_7d=sum(1 for o in outs if _dt(o["start_time"]) >= now - timedelta(days=7)),
        sla_breach=breach, overdue_invoices=overdue, tickets_last_30d=tk30, total_tickets=total_tk,
        open_duplicate_ticket_ids=dup, latest_invoice_amount=latest,
        latest_invoice_excess_over_plan=latest - cust["monthly_price"],
    )

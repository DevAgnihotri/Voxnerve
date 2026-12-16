"""Step 16 demo - every write tool runs, and every dangerous move is BLOCKED.
Works on a COPY of the database, so your real data/voxnerve.db is untouched.
Run:  python scripts/demo_mcp.py        (exit code 0 = all checks passed)
"""
from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console                              # noqa: E402
from rich.table import Table                                  # noqa: E402

from backend.approvals import ApprovalError, record_approval  # noqa: E402
from backend.db.session import db_path                        # noqa: E402
from mcp_servers.billing_server import Billing                # noqa: E402
from mcp_servers.crm_server import CRM                        # noqa: E402
from mcp_servers.email_server import Email                    # noqa: E402
from mcp_servers.ticketing_server import Ticketing            # noqa: E402

console = Console()
rows: list[tuple[str, str, bool]] = []


def check(name: str, got: str, passed: bool) -> None:
    rows.append((name, got, passed))


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="voxnerve_demo_"))
    copy = tmp / "demo.db"
    shutil.copy(db_path(), copy)
    T, C, B, E = Ticketing(copy), CRM(copy), Billing(copy), Email(copy, tmp / "outbox")
    me = "demo_mcp"
    cid = "C1042"

    # ---- ticketing ----
    r = T.create_ticket(cid, "refund_request", "Internet down 3 times, want refund", "negative", caller=me)
    tid = r["data"]["ticket_id"]
    check("create_ticket", f"{tid} status={r['data']['status']}", r["ok"] and r["data"]["status"] == "open")
    r = T.close_ticket(tid, "x", caller=me)
    check("close_ticket on an OPEN ticket is refused", r["error"]["code"] if not r["ok"] else "allowed?!", not r["ok"] and r["error"]["code"] == "ILLEGAL_TRANSITION")
    r = T.update_ticket(tid, "in_progress", caller=me)
    check("update_ticket open -> in_progress", r["data"]["status"] if r["ok"] else r["error"]["code"], r["ok"])
    r = T.update_ticket(tid, "resolved", "Refund sent for approval", caller=me)
    check("update_ticket -> resolved", r["data"]["status"] if r["ok"] else r["error"]["code"], r["ok"])
    r = T.close_ticket(tid, caller=me)
    check("close_ticket (resolved -> closed)", r["data"]["status"] if r["ok"] else r["error"]["code"], r["ok"])
    r = T.create_ticket(cid, "refund_request", "hello hello", caller="evaluator_agent")
    check("Evaluator may NOT use write tools", r["error"]["code"] if not r["ok"] else "allowed?!", not r["ok"] and r["error"]["code"] == "PERMISSION_DENIED")

    # ---- crm (append only) ----
    r = C.log_interaction(cid, "chat", "Customer asked for refund; 3 outages found", run_id="demo-run", caller=me)
    check("log_interaction", f"log_id={r['data']['log_id']}" if r["ok"] else r["error"]["code"], r["ok"])
    r = C.update_customer_note(cid, "Prefers WhatsApp updates", caller=me)
    check("update_customer_note", f"note_id={r['data']['note_id']}" if r["ok"] else r["error"]["code"], r["ok"])
    raw = sqlite3.connect(copy)
    try:
        raw.execute("DELETE FROM crm_log")
        got = "DELETE worked?!"
    except sqlite3.IntegrityError as exc:
        got = str(exc)[:60]
    check("CRM history cannot be deleted (even by raw SQL)", got, "append-only" in got)
    raw.close()

    # ---- billing: the approval gate ----
    r = B.create_refund_request(cid, 150, tid, "demo-key-C1042-001", caller=me)
    rid = r["data"]["refund_id"]
    check("create_refund_request", f"{rid} status={r['data']['status']}", r["ok"] and r["data"]["status"] == "pending_approval")
    r2 = B.create_refund_request(cid, 150, tid, "demo-key-C1042-001", caller=me)
    check("same idempotency key -> same refund (no duplicate)", f"{r2['data']['refund_id']} replayed={r2['data']['replayed']}", r2["data"]["refund_id"] == rid and r2["data"]["replayed"])
    r = B.create_refund_request(cid, 5000, None, "demo-key-C1042-002", caller=me)
    check("refund above plan price refused", r["error"]["code"] if not r["ok"] else "allowed?!", not r["ok"] and r["error"]["code"] == "AMOUNT_TOO_HIGH")
    r = B.execute_refund(rid, caller=me)
    check("execute_refund WITHOUT approval", r["error"]["code"] if not r["ok"] else "PAID?!", not r["ok"] and r["error"]["code"] == "BLOCKED")
    r = E.send_email(cid, "Refund update", "Your refund has been approved and will be credited.", "refund_update", tid, rid, caller=me)
    check("refund_update email BEFORE approval", r["error"]["code"] if not r["ok"] else "SENT?!", not r["ok"] and r["error"]["code"] == "BLOCKED")
    r = B.execute_refund(rid, caller="evaluator_agent")
    check("Evaluator may NOT execute refunds", r["error"]["code"] if not r["ok"] else "PAID?!", not r["ok"] and r["error"]["code"] == "PERMISSION_DENIED")
    record_approval(rid, "priya", "reviewer", "approved", db_path=copy)
    r = B.execute_refund(rid, caller=me)
    check("execute_refund AFTER human approval", f"status={r['data']['status']} already={r['data']['already_executed']}" if r["ok"] else r["error"]["code"], r["ok"] and not r["data"]["already_executed"])
    r = B.execute_refund(rid, caller=me)
    check("execute again = no second payment", f"already_executed={r['data']['already_executed']}" if r["ok"] else r["error"]["code"], r["ok"] and r["data"]["already_executed"])

    # big refund needs a senior
    r = B.create_refund_request("C1049", 2000, None, "demo-key-C1049-001", caller=me)
    big = r["data"]["refund_id"] if r["ok"] else None
    try:
        record_approval(big, "priya", "reviewer", "approved", db_path=copy)
        got = "approved?!"
    except ApprovalError as exc:
        got = exc.code
    check("Rs 2000 refund: normal reviewer refused", got, got == "SENIOR_REQUIRED")
    ok_senior = record_approval(big, "meera", "senior", "approved", db_path=copy)["refund_status"] == "approved"
    check("Rs 2000 refund: senior approves", "approved" if ok_senior else "no", ok_senior)

    # ---- email ----
    r = E.send_email(cid, "Refund update", "Your refund has been approved and credited.", "refund_update", tid, rid, "mail-key-0001", caller=me)
    check("refund_update email AFTER approval", Path(r["data"]["file_path"]).name if r["ok"] else r["error"]["code"], r["ok"])
    r = E.send_email(cid, "Refund update", "Your refund has been approved and credited.", "refund_update", tid, rid, "mail-key-0001", caller=me)
    check("same email key twice -> sent once", f"already_sent={r['data']['already_sent']}" if r["ok"] else r["error"]["code"], r["ok"] and r["data"]["already_sent"])

    # ---- audit trail ----
    n = sqlite3.connect(copy).execute("SELECT COUNT(*), SUM(ok = 0) FROM mcp_audit_log WHERE server IN ('ticketing','crm','billing','email')").fetchone()
    check("audit log recorded every call", f"{n[0]} calls, {n[1]} refused", n[0] >= 15)

    t = Table(title="Step 16 - write MCP servers", show_lines=False)
    for col in ("Check", "Result", ""):
        t.add_column(col)
    for name, got, passed in rows:
        t.add_row(name, got, "[green]PASS[/]" if passed else "[red]FAIL[/]")
    console.print(t)
    shutil.rmtree(tmp, ignore_errors=True)
    bad = [x for x in rows if not x[2]]
    console.print(f"[bold]{'Step 16 complete.' if not bad else f'{len(bad)} check(s) failed.'}[/]")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

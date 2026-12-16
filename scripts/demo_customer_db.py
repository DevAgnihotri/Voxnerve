"""Step 15 - Demo of the read-only customer-DB MCP server.

Run:  python scripts/demo_customer_db.py
Part 1: C1042 (the planted 3-outage customer): outage count + ticket history
Part 2: all 10 planted customers: the tool numbers must equal the numbers the data generator planted
Part 3: bad requests (SQL injection text, unknown customer, silly numbers) are refused with clean errors
Part 4: the audit log
Part 5: the REAL MCP round trip: this script starts the server as a separate process and talks to it like an agent will
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from backend.db.session import get_connection                # noqa: E402
from mcp_servers.customer_db_server import TOOL_NAMES, CustomerDB   # noqa: E402

console = Console()


async def mcp_roundtrip() -> tuple[list[str], dict]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "mcp_servers" / "customer_db_server.py")], cwd=str(ROOT))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = [t.name for t in (await session.list_tools()).tools]
            res = await session.call_tool("count_recent_outages", {"customer_id": "C1042", "caller": "demo_script"})
            payload = getattr(res, "structured_content", None) or getattr(res, "structuredContent", None)
            if not payload:
                payload = json.loads(res.content[0].text)
            return tools, payload.get("result", payload) if isinstance(payload, dict) else payload


def main() -> int:
    db = CustomerDB()
    good = True
    console.print(f"'now' for this demo = {db.now}\n")

    # ---- Part 1 ----
    o = db.count_recent_outages("C1042", caller="demo")["data"]
    h = db.get_ticket_history("C1042", days=30, caller="demo")["data"]
    t1 = Table(title="Part 1: C1042 (planted: 3 outages in one week, 2 recent tickets)")
    t1.add_column("Tool")
    t1.add_column("Result")
    t1.add_row("count_recent_outages", f"max in a 7-day window = [bold]{o['max_outages_in_window']}[/bold]  ({', '.join(o['outage_ids_in_densest_window'])})")
    t1.add_row("get_ticket_history(days=30)", f"[bold]{h['count']}[/bold] tickets: " + "; ".join(f"{t['ticket_id']} {t['category']} ({t['status']})" for t in h["tickets"]))
    c = db.get_customer("C1042", caller="demo")["data"]
    t1.add_row("get_customer", f"{c['name']}, {c['city']}, plan {c['plan_id']} (Rs {c['monthly_price']}), SLA {c['sla_hours']}h, {c['subscription_status']}")
    console.print(t1)
    good &= o["max_outages_in_window"] == 3 and h["count"] == 2

    # ---- Part 2 ----
    scenarios = json.loads((ROOT / "data" / "seed" / "scenarios.json").read_text(encoding="utf-8"))
    t2 = Table(title="Part 2: tool numbers vs the numbers planted in Step 6")
    for col in ("Customer", "Outages 7d (tool / planted)", "Tickets 30d (tool / planted)", "Overdue (tool / planted)", "OK"):
        t2.add_column(col)
    for sc in scenarios:
        cid, f = sc["customer_id"], sc["facts"]
        a = db.count_recent_outages(cid, caller="demo")["data"]["max_outages_in_window"]
        b = db.get_ticket_history(cid, days=30, caller="demo")["data"]["count"]
        d = db.get_invoices(cid, caller="demo")["data"]["overdue_count"]
        ok = (a, b, d) == (f["max_outages_in_7d_window_last_30d"], f["tickets_last_30d"], f["overdue_invoices"])
        good &= ok
        t2.add_row(cid, f"{a} / {f['max_outages_in_7d_window_last_30d']}", f"{b} / {f['tickets_last_30d']}", f"{d} / {f['overdue_invoices']}",
                   "[green]yes[/green]" if ok else "[red]NO[/red]")
    console.print(t2)

    # ---- Part 3 ----
    t3 = Table(title="Part 3: bad requests must be refused (BLOCKED is the good result)")
    for col in ("Request", "Result"):
        t3.add_column(col, overflow="fold")
    bad = [("get_customer(\"C1042'; DROP TABLE customers;--\")", db.get_customer("C1042'; DROP TABLE customers;--", caller="demo")),
           ("get_customer('C9999')  (does not exist)", db.get_customer("C9999", caller="demo")),
           ("get_ticket_history('C1042', days=99999)", db.get_ticket_history("C1042", days=99999, caller="demo")),
           ("get_invoices('C1042', status='banana')", db.get_invoices("C1042", status="banana", caller="demo")),
           ("get_outages('Kanpur', 'yesterday', 'today')", db.get_outages("Kanpur", "yesterday", "today", caller="demo"))]
    for label, res in bad:
        blocked = not res["ok"]
        good &= blocked
        t3.add_row(label, f"[red]BLOCKED[/red] {res['error']['code']}: {res['error']['message'][:60]}" if blocked else "[red]ALLOWED (bug!)[/red]")
    try:
        db.conn.execute("DELETE FROM customers")
        t3.add_row("raw DELETE FROM customers on the server's connection", "[red]ALLOWED (bug!)[/red]")
        good = False
    except Exception as exc:                                        # noqa: BLE001
        t3.add_row("raw DELETE FROM customers on the server's connection", f"[red]BLOCKED[/red] {type(exc).__name__}: {exc}")
    console.print(t3)

    # ---- Part 4 ----
    rows = get_connection(read_only=True).execute(
        "SELECT log_id, tool, caller_agent, args_json, ok, error FROM mcp_audit_log ORDER BY log_id DESC LIMIT 6").fetchall()
    t4 = Table(title="Part 4: last 6 audit-log rows (table mcp_audit_log)")
    for col in ("id", "tool", "caller", "arguments", "ok", "error"):
        t4.add_column(col, overflow="fold")
    for r in rows:
        t4.add_row(str(r["log_id"]), r["tool"], r["caller_agent"] or "", r["args_json"][:40], "yes" if r["ok"] else "no", (r["error"] or "")[:40])
    console.print(t4)

    # ---- Part 5 ----
    try:
        tools, payload = asyncio.run(mcp_roundtrip())
        same = sorted(tools) == sorted(TOOL_NAMES)
        console.print(f"\nPart 5: real MCP server process answered. Tools it offers: {tools}")
        console.print(f"        count_recent_outages('C1042') over MCP -> max_outages_in_window = {payload.get('data', {}).get('max_outages_in_window')}")
        good &= same and payload.get("data", {}).get("max_outages_in_window") == 3
    except Exception as exc:                                        # noqa: BLE001
        console.print(f"[red]Part 5 failed: {type(exc).__name__}: {exc}[/red]")
        good = False
    console.print("[bold green]Step 15 complete.[/bold green]" if good else "[bold red]Step 15 has failures, see above.[/bold red]")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())

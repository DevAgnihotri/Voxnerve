"""Step 7 - Create data/voxnerve.db from schema.sql + the CSVs from Step 6, then check everything.

Run:   python scripts/seed_database.py            (first time)
       python scripts/seed_database.py --reset    (delete the old DB and rebuild)
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))            # so "from backend.db..." works when running a file inside scripts/

from rich.console import Console          # noqa: E402
from rich.table import Table              # noqa: E402

from backend.db.models import RUNTIME_TABLES, SEED_TABLES   # noqa: E402
from backend.db.queries import FMT, compute_facts           # noqa: E402
from backend.db.session import db_path, get_connection, transaction   # noqa: E402

console = Console()
SEED_DIR = ROOT / "data" / "seed"
SCHEMA = ROOT / "backend" / "db" / "schema.sql"
CSV_FOR_TABLE = {"service_plans": "service_plans", "customers": "customers", "subscriptions": "subscriptions",
                 "invoices": "invoices", "outages": "outages", "tickets": "tickets", "refunds": "refunds"}
BATCH = 1000
EXPECTED_INDEXES = {"idx_tickets_customer_created", "idx_tickets_status", "idx_invoices_customer_status",
                    "idx_outages_city_start", "idx_refunds_customer", "idx_subscriptions_customer",
                    "idx_memory_customer", "idx_audit_ts"}


def load_csv(conn, table: str, csv_path: Path) -> int:
    """Bulk insert: executemany in batches of 1000 inside ONE transaction (much faster than row by row)."""
    with csv_path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames
        sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})"
        batch, total = [], 0
        for row in reader:
            batch.append([None if row[c] == "" else row[c] for c in cols])   # empty CSV cell -> SQL NULL
            if len(batch) == BATCH:
                conn.executemany(sql, batch)
                total += len(batch)
                batch = []
        if batch:
            conn.executemany(sql, batch)
            total += len(batch)
    return total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="delete the existing database first")
    args = ap.parse_args()

    for needed in [SCHEMA, SEED_DIR / "meta.json", SEED_DIR / "scenarios.json", SEED_DIR / "thresholds.json"]:
        if not needed.exists():
            console.print(f"[red]Missing {needed.relative_to(ROOT)}. Finish Step 6 first.[/red]")
            return 1

    path = db_path()
    if path.exists():
        if not args.reset:
            console.print(f"[red]{path.name} already exists. Re-run with --reset to rebuild it.[/red]")
            return 1
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)

    meta = json.loads((SEED_DIR / "meta.json").read_text(encoding="utf-8"))
    scenarios = json.loads((SEED_DIR / "scenarios.json").read_text(encoding="utf-8"))
    thresholds = json.loads((SEED_DIR / "thresholds.json").read_text(encoding="utf-8"))
    now = datetime.strptime(meta["reference_now"], FMT)

    conn = get_connection()
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))         # create tables + indexes
    with transaction(conn):                                         # all tables load, or none do
        for table in SEED_TABLES:
            load_csv(conn, table, SEED_DIR / f"{CSV_FOR_TABLE[table]}.csv")
    console.print(f"Database created: [bold]{path.relative_to(ROOT)}[/bold]")

    ok = True

    # ---- 1) row counts ----
    t = Table(title="Row counts")
    for col in ("Table", "Rows", "Expected", "OK"):
        t.add_column(col, justify="right" if col in ("Rows", "Expected") else "left")
    for table in SEED_TABLES:
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        exp = meta["counts"][CSV_FOR_TABLE[table]]
        good = n == exp
        ok &= good
        t.add_row(table, f"{n:,}", f"{exp:,}", "[green]yes[/green]" if good else "[red]NO[/red]")
    for table in RUNTIME_TABLES:
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        t.add_row(table, str(n), "0", "[green]yes[/green]" if n == 0 else "[red]NO[/red]")
    console.print(t)

    # ---- 2) integrity ----
    orphans = conn.execute("PRAGMA foreign_key_check").fetchall()
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_%'")}
    plan = " ".join(str(tuple(r)) for r in conn.execute(
        "EXPLAIN QUERY PLAN SELECT * FROM tickets WHERE customer_id = ? AND created_at >= ?", ["C1042", "2026-01-01"]))
    checks = [
        ("Orphan foreign keys", f"{len(orphans)}", len(orphans) == 0),
        ("SQLite integrity_check", integrity, integrity == "ok"),
        ("Indexes created", f"{len(indexes & EXPECTED_INDEXES)}/{len(EXPECTED_INDEXES)}", EXPECTED_INDEXES <= indexes),
        ("Ticket lookup uses an index", "yes" if "idx_tickets_customer_created" in plan else "NO",
         "idx_tickets_customer_created" in plan),
    ]
    c = Table(title="Integrity checks")
    for col in ("Check", "Result", "OK"):
        c.add_column(col)
    for name, result, good in checks:
        ok &= good
        c.add_row(name, result, "[green]yes[/green]" if good else "[red]NO[/red]")
    console.print(c)

    # ---- 3) planted scenarios: measure again from the DATABASE and compare with scenarios.json ----
    s_table = Table(title="Planted scenarios, re-measured from the database")
    for col in ("Customer", "Facts match", "Expected action"):
        s_table.add_column(col)
    verified = 0
    for s in scenarios:
        facts = compute_facts(conn, s["customer_id"], now, thresholds)
        diffs = {k: (s["facts"][k], facts.get(k)) for k in s["facts"] if s["facts"][k] != facts.get(k)}
        good = not diffs
        verified += good
        s_table.add_row(s["customer_id"], "[green]yes[/green]" if good else f"[red]NO {diffs}[/red]",
                        s["expected"]["action"])
    console.print(s_table)
    console.print(f"Planted scenarios verified: [bold]{verified}/{len(scenarios)}[/bold] "
                  + ("[green]OK[/green]" if verified == len(scenarios) else "[red]FAILED[/red]"))
    ok &= verified == len(scenarios)

    conn.close()
    console.print("[bold green]Step 7 complete.[/bold green]" if ok else "[bold red]Step 7 has failures, see above.[/bold red]")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

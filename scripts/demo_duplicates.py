"""Step 13 - Demo: catch the planted duplicate (C1047), show a clean control, show clusters, show the summariser.

Run:  python scripts/demo_duplicates.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from backend.db.session import get_connection           # noqa: E402
from nlp.similarity import DuplicateIndex                 # noqa: E402
from nlp.summarizer import summarize                      # noqa: E402
from rag.embedder import get_embedder                     # noqa: E402
from settings import get_settings                         # noqa: E402

console = Console()


def main() -> int:
    s = get_settings()
    now, window = s.now(), s.thresholds()["values"]["duplicate_window_days"]
    conn = get_connection(read_only=True)
    rows = conn.execute("""SELECT t.ticket_id, t.customer_id, t.category, t.description, t.status, t.created_at, c.city
                           FROM tickets t JOIN customers c ON c.customer_id = t.customer_id""").fetchall()
    tickets = [dict(r) for r in rows]
    emb = get_embedder()
    console.print(f"Embedding backend: [bold]{emb.backend}[/bold] | tickets: {len(tickets)} | 'now' = {now} | window = {window} days")
    t0 = time.perf_counter()
    index = DuplicateIndex(tickets, emb, s.duplicate_threshold_same_customer, s.duplicate_threshold)
    emb.flush()
    console.print(f"Built the index in {time.perf_counter() - t0:.1f}s (embeddings are cached on disk, the next run is instant).\n")

    # 1) the planted duplicate (C1047) and a control (C1051 has no open ticket)
    msgs = json.loads((ROOT / "data" / "seed" / "scenarios.json").read_text(encoding="utf-8"))
    sample = {m["customer_id"]: m["sample_message"] for m in msgs}
    cases = [("C1047", "network_outage", sample["C1047"], "T01973"),
             ("C1047", "network_outage", "Kal se internet band hai abhi tak, jaldi fix karo.", "T01973"),
             ("C1043", "network_outage", "My internet is not working since yesterday", None),      # 1 outage, no open ticket
             ("C1051", "plan_change", sample["C1051"], None)]
    t = Table(title="New message -> is there already an open ticket for it?")
    for col in ("Customer", "New message", "duplicate_of", "cosine", "Confidence", "Expected", "OK"):
        t.add_column(col, overflow="fold")
    good = True
    for cust, cat, msg, expected in cases:
        hits = index.find_duplicates(msg, cust, cat, now, window)
        got = hits[0]["ticket_id"] if hits else None
        ok = got == expected
        good &= ok
        t.add_row(cust, msg[:60], str(got), f"{hits[0]['cosine']:.2f}" if hits else "-", hits[0]["confidence"] if hits else "-", str(expected), "[green]yes[/green]" if ok else "[red]NO[/red]")
    console.print(t)

    # 2) clusters (Union-Find)
    cl = index.clusters("network_outage", now, window)
    ct = Table(title=f"Clusters of open network_outage tickets in the last {window} days (same city, 2+ tickets)")
    for col in ("City", "Size", "Tickets", "Customers", "Sample"):
        ct.add_column(col, overflow="fold")
    for c in cl[:6]:
        ct.add_row(c["city"], str(c["size"]), ", ".join(c["tickets"][:5]), ", ".join(c["customers"][:5]), c["sample"][:45])
    console.print(ct if cl else "No clusters found (that is fine: few open tickets in the window).")

    # 3) summariser (no LLM needed for this demo: extractive mode)
    all_msgs = [json.loads(l)["message"] for l in (ROOT / "evaluation" / "test_tickets.jsonl").read_text(encoding="utf-8").splitlines()]
    long_msg = max(all_msgs, key=len)                              # the longest test message
    r = summarize(long_msg, max_sentences=2, use_llm=False)
    console.print(f"\n[bold]Summariser[/bold] ({r['method']}): {r['chars_in']} chars -> {r['chars_out']} chars\n  {r['summary']}")
    console.print("[bold green]Step 13 complete.[/bold green]" if good else "[bold red]A duplicate case failed. See troubleshooting.[/bold red]")
    if good and emb.backend == "bge":
        console.print("Tip: if the C1047 cosine is under DUPLICATE_THRESHOLD_SAME_CUSTOMER, it is shown as 'possible'. Lower the value in .env to make it 'high'.")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())

"""Step 12 - Demo: run the NLP pipeline on 5 sample messages, then score it on all 60 test tickets.

Run:  python scripts/demo_nlp.py
"""
from __future__ import annotations

import collections
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from nlp.inference import ModelsMissing, get_engine   # noqa: E402

console = Console()


def short_entities(e: dict) -> str:
    parts = []
    if e["customer_id"]: parts.append(e["customer_id"])
    parts += e["cities"] + e["plans"] + [f"Rs {int(a)}" for a in e["amounts_inr"]] + e["dates"][:2]
    parts += [d["text"] for d in e["durations"][:1]]
    return ", ".join(parts) or "-"


def main() -> int:
    try:
        engine = get_engine()
    except ModelsMissing as exc:
        console.print(f"[red]{exc}[/red]")
        return 1
    tickets = [json.loads(l) for l in (ROOT / "evaluation" / "test_tickets.jsonl").read_text(encoding="utf-8").splitlines()]
    samples = [next(t for t in tickets if t["customer_id"] == c and t["variant"] == v) for c, v in
               [("C1042", "hinglish"), ("C1045", "angry"), ("C1047", "typos"), ("C1048", "english_polite"), ("C1051", "short")]]

    engine.analyze_many(["warm up"])                       # first call is slower (loading), do not count it
    results = engine.analyze_many([t["message"] for t in samples])
    table = Table(title="Step 12: analyze() on 5 sample messages", show_lines=True)
    for col in ("Message", "Intent", "Sentiment", "Urgency", "Entities", "ms"):
        table.add_column(col, overflow="fold")
    for t, r in zip(samples, results):
        flag = " [yellow](low confidence)[/yellow]" if r["low_confidence"] else ""
        table.add_row(t["message"][:80], f"{r['intent']} ({r['intent_confidence']:.2f}){flag}",
                      f"{r['sentiment']} ({r['sentiment_confidence']:.2f})", f"{r['urgency']} ({r['urgency_score']:.2f})",
                      short_entities(r["entities"]), f"{r['ms']:.0f}")
    console.print(table)
    console.print("Why 'urgency' for the first message:", *results[0]["urgency_signals"], sep="\n  - ")

    # all 60 tickets in ONE batch, compared with the expected answers from Step 9
    t0 = time.perf_counter()
    allr = engine.analyze_many([t["message"] for t in tickets])
    batch_ms = (time.perf_counter() - t0) * 1000 / len(tickets)
    n = len(tickets)
    ok_i = sum(r["intent"] == t["expected_intent"] for r, t in zip(allr, tickets))
    ok_s = sum(r["sentiment"] == t["expected_sentiment"] for r, t in zip(allr, tickets))
    ok_u = sum(r["urgency"] == t["expected_urgency"] for r, t in zip(allr, tickets))
    ok_c = sum(r["entities"]["customer_id"] == t["customer_id"] for r, t in zip(allr, tickets))
    low = sum(r["low_confidence"] for r in allr)
    score = Table(title=f"Scored on {n} test tickets (evaluation/test_tickets.jsonl), batch speed {batch_ms:.0f} ms per message")
    for col in ("What", "Correct", "Percent", "Note"):
        score.add_column(col)
    score.add_row("Intent", f"{ok_i}/{n}", f"{100 * ok_i / n:.0f}%", "from the DistilBERT model")
    score.add_row("Sentiment", f"{ok_s}/{n}", f"{100 * ok_s / n:.0f}%", "from the DistilBERT model")
    score.add_row("Urgency", f"{ok_u}/{n}", f"{100 * ok_u / n:.0f}%", "text rules only; later steps add DB facts, so this rises")
    score.add_row("Customer ID found", f"{ok_c}/{n}", f"{100 * ok_c / n:.0f}%", "regex")
    score.add_row("Low-confidence flags", str(low), "", "intent model unsure")
    console.print(score)
    wrong = collections.Counter((t["expected_intent"], r["intent"]) for r, t in zip(allr, tickets) if r["intent"] != t["expected_intent"])
    if wrong:
        console.print("Intent mistakes (expected -> got):", dict(wrong))
    good = ok_c == n and ok_i / n >= 0.7
    console.print("[bold green]Step 12 complete.[/bold green]" if good else
                  "[bold yellow]Step 12 code runs, but intent accuracy is under 70% or a customer ID was missed. See troubleshooting.[/bold yellow]")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())

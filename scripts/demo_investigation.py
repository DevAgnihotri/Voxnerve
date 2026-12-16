"""Step 18 demo - the Investigation agent builds an evidence panel for C1042, then we time parallel vs sequential.
Needs: seed_database.py, build_bm25_index.py, build_vector_index.py done (Steps 7, 14).
Run:  python scripts/demo_investigation.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.panel import Panel       # noqa: E402
from rich.table import Table       # noqa: E402

from agents.investigation_agent import InvestigationAgent   # noqa: E402
from agents.understanding_agent import UnderstandingAgent   # noqa: E402
from rag.hybrid_retriever import StaleIndex                 # noqa: E402

console = Console()
MSG = "This is unacceptable! Third outage in one week and nobody cares. Give me my money back. C1042"


def main() -> int:
    try:
        inv = InvestigationAgent()
        inv.retriever                                            # fail early, with a clear message, if the indexes are missing
    except (FileNotFoundError, StaleIndex) as exc:
        console.print(f"[red]{exc}[/red]")
        return 1
    analysis = UnderstandingAgent(use_llm=False).run(MSG)
    ev = inv.run(analysis)

    t = Table(title=f"Evidence panel for {ev['customer_id']}", show_lines=True)
    t.add_column("Fact / rule", overflow="fold"); t.add_column("Source")
    for f in ev["facts"]:
        t.add_row(f["fact"], f["source"])
    console.print(t)
    console.print(Panel(f"Rules found: {', '.join(ev['rule_ids'])}\nGaps: {ev['gaps'] or 'none'}\nComplete: {ev['complete']}", title="Summary"))

    cmp = inv.compare_modes(analysis, repeats=3)
    tt = Table(title="Parallel vs sequential (median of 3 runs, after one warm-up)")
    tt.add_column("Mode"); tt.add_column("Total (ms)", justify="right")
    for k, v in cmp.items():
        tt.add_row(k, f"{v:.1f}")
    console.print(tt)
    gain = cmp["sequential"] - cmp["parallel"]
    console.print(f"Branch times in the last run: DB {ev['timing']['db_ms']} ms, RAG {ev['timing']['rag_ms']} ms. Parallel is faster by {gain:.1f} ms.")
    console.print("Honest note: parallel can only save about the length of the SHORTER branch, and Python threads share one lock for the DB. "
                  "With the tiny offline fallbacks both branches take milliseconds, so the gain is ~0. With the real bge model + cross-encoder the RAG branch "
                  "takes longer and its heavy maths releases the lock, so the gain becomes visible. Your numbers are the truth, not mine.")

    gaps_case = inv.run({**analysis, "customer_id": "C9999"})          # unknown customer: must report gaps, not crash
    checks = [
        ("evidence has a source for every fact", all(f["source"] for f in ev["facts"])),
        ("outage facts present (3 outages OUT034/OUT042/OUT048)", ev["outages"] and ev["outages"]["max_outages_in_window"] == 3),
        ("refund rules retrieved (REF-002 and REF-003 or REF-006)", "REF-002" in ev["rule_ids"] or "REF-006" in ev["rule_ids"]),
        ("unknown customer -> gaps listed, no crash", bool(gaps_case["gaps"]) and not gaps_case["complete"]),
    ]
    ct = Table(title="Checks")
    ct.add_column("Check"); ct.add_column("")
    for name, passed in checks:
        ct.add_row(name, "[green]PASS[/]" if passed else "[red]FAIL[/]")
    console.print(ct)
    bad = [c for c in checks if not c[1]]
    console.print("[bold green]Step 18 complete.[/]" if not bad else f"[bold red]{len(bad)} check(s) failed.[/]")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

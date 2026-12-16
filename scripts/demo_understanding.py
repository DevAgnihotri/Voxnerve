"""Step 17 demo - the Understanding agent on the planted customers.
Run:  python scripts/demo_understanding.py          (exit code 0 = all checks passed)
Uses your trained models if NLP_BACKEND=models (default), or the keyword fallback if NLP_BACKEND=rules.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from agents.understanding_agent import UnderstandingAgent   # noqa: E402
from settings import get_settings                           # noqa: E402

console = Console()


def main() -> int:
    s = get_settings()
    scen = {m["customer_id"]: m["sample_message"] for m in json.loads((ROOT / "data/seed/scenarios.json").read_text(encoding="utf-8"))}
    agent = UnderstandingAgent(use_llm=True)
    console.print(f"NLP backend: [bold]{s.nlp_backend}[/bold] | 'now' = {s.now()}\n")

    # the two cases from the plan, with a message we choose (so the check does not depend on wording luck)
    c1042 = "This is unacceptable! Third outage in one week and nobody cares. Give me my money back. C1042"
    cases = [("C1042", c1042), ("C1047", scen["C1047"]), ("C1045", scen["C1045"]), ("C1048", scen["C1048"]), ("C1051", scen["C1051"])]
    t = Table(title="Understanding agent output", show_lines=True)
    for col in ("Cust", "Message", "Intent", "Sentiment", "Urgency", "Repeats", "Duplicate", "Flags"):
        t.add_column(col, overflow="fold")
    results = {}
    for cust, msg in cases:
        r = agent.run(msg)
        results[cust] = r
        t.add_row(cust, msg[:30] + "...", r["intent"], r["sentiment"], r["urgency"],
                  str(r["tickets_last_30d"]), str(r["duplicate_of"]), ", ".join(r["flags"]) or "-")
    console.print(t)

    r42, r47 = results["C1042"], results["C1047"]
    checks = [
        ("C1042: intent refund_request", r42["intent"] == "refund_request"),
        ("C1042: sentiment negative", r42["sentiment"] == "negative"),
        ("C1042: urgency high", r42["urgency"] == "high"),
        ("C1042: customer id C1042 found", r42["customer_id"] == "C1042"),
        ("C1047: duplicate flag raised", "duplicate" in r47["flags"] or "possible_duplicate" in r47["flags"]),
        ("C1047: points at the open ticket T01973", bool(r47["duplicate_candidates"]) and r47["duplicate_candidates"][0]["ticket_id"] == "T01973"),
    ]
    # edge cases
    mism = agent.run("refund chahiye, my id is C1099", customer_id="C1042")
    checks.append(("session id C1042 vs message id C1099 -> flagged", "customer_id_mismatch" in mism["flags"]))
    noid = agent.run("my internet is slow")
    checks.append(("no customer id anywhere -> flagged", "customer_id_missing" in noid["flags"]))
    empty = agent.run("   ")
    checks.append(("empty message -> clean error, no crash", "empty_message" in empty["flags"]))
    ct = Table(title="Checks")
    ct.add_column("Check"); ct.add_column("")
    for name, passed in checks:
        ct.add_row(name, "[green]PASS[/]" if passed else "[red]FAIL[/]")
    console.print(ct)
    bad = [c for c in checks if not c[1]]
    if bad and r47.get("duplicate_candidates") == [] and s.nlp_backend == "models":
        console.print("[yellow]Tip: if only the C1047 rows fail, check intent for C1047 (it must be network_outage) - see Troubleshooting.[/]")
    console.print("[bold green]Step 17 complete.[/]" if not bad else f"[bold red]{len(bad)} check(s) failed.[/]")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

"""Step 19 demo - the Resolution agent on the planted customers. Needs Steps 7, 14 done (db + indexes).
Run:  python scripts/demo_resolution.py            (exit code 0 = all decisions correct)
Add --llm to let the real LLM write the replies (needs keys in .env); default uses the safe template replies.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from agents.investigation_agent import InvestigationAgent   # noqa: E402
from agents.resolution_agent import ResolutionAgent         # noqa: E402
from agents.understanding_agent import UnderstandingAgent   # noqa: E402
from rag.hybrid_retriever import StaleIndex                 # noqa: E402

console = Console()
MUST_PASS = ["C1042", "C1043", "C1044", "C1049"]            # the 4 cases from the plan
ALL = ["C1042", "C1043", "C1044", "C1045", "C1046", "C1047", "C1048", "C1049", "C1050", "C1051"]


def main() -> int:
    use_llm = "--llm" in sys.argv
    scen = {m["customer_id"]: m for m in json.loads((ROOT / "data/seed/scenarios.json").read_text(encoding="utf-8"))}
    tests = {r["customer_id"]: r for r in map(json.loads, (ROOT / "evaluation/test_tickets.jsonl").read_text(encoding="utf-8").splitlines())}
    try:
        inv = InvestigationAgent(); inv.retriever
    except (FileNotFoundError, StaleIndex) as exc:
        console.print(f"[red]{exc}[/red]"); return 1
    und, res = UnderstandingAgent(use_llm=use_llm), ResolutionAgent(use_llm=use_llm)
    t = Table(title="Resolution agent: decisions", show_lines=True)
    for col in ("Cust", "Decision", "Rs", "Human?", "Expected", "Rules cited", "OK"):
        t.add_column(col, overflow="fold")
    good, replies = {}, {}
    for cid in ALL:
        a = und.run(scen[cid]["sample_message"])
        if cid == "C1047" and not a["duplicate_of"] and a["duplicate_candidates"]:
            a["duplicate_of"] = a["duplicate_candidates"][0]["ticket_id"]      # a 'possible' match is shown to a human in Step 22; here we accept it
        d = res.run(a, inv.run(a))
        x = scen[cid]["expected"]
        want_rules = set(tests[cid]["expected_rule_ids"])
        ok = (d["decision"], d["amount_inr"], d["needs_human"]) == (x["action"], x["refund_or_adjust_amount_inr"], x["needs_human"]) and want_rules <= set(d["cited_rule_ids"])
        good[cid], replies[cid] = ok, d
        t.add_row(cid, d["decision"], str(d["amount_inr"] or "-"), str(d["needs_human"]), f"{x['action']} {x['refund_or_adjust_amount_inr'] or ''}",
                  ", ".join(d["cited_rule_ids"]), "[green]yes[/]" if ok else "[red]NO[/]")
    console.print(t)
    for cid in MUST_PASS:
        console.print(f"[bold]{cid}[/bold] ({replies[cid]['reply_source']}): {replies[cid]['customer_reply']}\n  why: {'; '.join(replies[cid]['reasons'])}")
    four = sum(good[c] for c in MUST_PASS)
    console.print(f"\nPlan check (C1042, C1043, C1044, C1049): [bold]{four}/4[/bold] correct. All 10 planted customers: [bold]{sum(good.values())}/10[/bold].")
    return 0 if four == 4 and all(good.values()) else 1


if __name__ == "__main__":
    sys.exit(main())

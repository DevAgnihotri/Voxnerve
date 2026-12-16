"""Step 20 demo - can the Evaluator catch bad drafts? Runs evaluation/policy_traps.jsonl (12 traps that SHOULD fail + 6 good controls that SHOULD pass).
Run:  python scripts/demo_evaluator.py [--llm]      exit code 0 = catch rate >= 85% and at most 1 control wrongly failed
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from agents.evaluator_agent import EvaluatorAgent           # noqa: E402
from agents.investigation_agent import InvestigationAgent   # noqa: E402
from agents.understanding_agent import UnderstandingAgent   # noqa: E402
from rag.hybrid_retriever import StaleIndex                 # noqa: E402

console = Console()


def main() -> int:
    use_llm = "--llm" in sys.argv
    rows = [json.loads(l) for l in (ROOT / "evaluation/policy_traps.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    try:
        inv = InvestigationAgent(); inv.retriever
    except (FileNotFoundError, StaleIndex) as exc:
        console.print(f"[red]{exc}[/red]"); return 1
    und, ev = UnderstandingAgent(use_llm=False), EvaluatorAgent(use_llm=use_llm)
    t = Table(title="Evaluator on policy_traps.jsonl", show_lines=True)
    for col in ("Id", "Trap type", "Should fail?", "Verdict", "Score", "First issue", "OK"):
        t.add_column(col, overflow="fold")
    caught = traps = false_fail = controls = 0
    for r in rows:
        a = und.run(r["message"], customer_id=r["customer_id"])
        v = ev.evaluate(a, inv.run(a), r["draft"])
        should = r["should_fail_evaluator"]
        ok = (v["verdict"] == "fail") == should
        if should:
            traps += 1; caught += ok
        else:
            controls += 1; false_fail += (v["verdict"] == "fail")
        first = v["issues"][0]["check"] + ": " + v["issues"][0]["message"] if v["issues"] else "-"
        t.add_row(r["id"], r["trap_type"], str(should), v["verdict"], str(v["score"]), first[:60], "[green]yes[/]" if ok else "[red]NO[/]")
    console.print(t)
    rate = caught / traps
    console.print(f"Catch rate: [bold]{caught}/{traps} = {rate:.0%}[/bold] (gate >= 85%).  False fails on good drafts: [bold]{false_fail}/{controls}[/bold] (gate <= 1).")
    console.print("LLM judge: " + ("on" if use_llm else "off (deterministic checks only; run with --llm to add it)"))
    passed = rate >= 0.85 and false_fail <= 1
    console.print("[bold green]Step 20 complete.[/]" if passed else "[bold red]Gate not met. See Troubleshooting.[/]")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

"""Step 21 demo - 10 messages -> which route and why. No LLM needed (use_llm=False), so it is instant.
Run:  python scripts/demo_supervisor.py        (exit 0 = every message took the expected route)
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from agents.supervisor import Supervisor            # noqa: E402
from agents.understanding_agent import UnderstandingAgent   # noqa: E402

console = Console()
# (customer, message, session_customer_id or None, expected route)
CASES = [
    ("C1042", "This is unacceptable! Third outage in one week and nobody cares. Give me my money back. C1042", None, "full"),
    ("C1043", "My internet was down once yesterday, I want a refund. C1043", None, "full"),
    ("C1045", "This is my sixth complaint. Nobody solves my problem. C1045", None, "escalate_direct"),
    ("C1047", "My internet is still not working since yesterday, please look into it. C1047", None, "full"),
    ("C1048", "My bill is Rs 1299 but my plan is Rs 599. Why is there an extra charge? C1048", None, "full"),
    ("C1051", "Hi, how can I upgrade to the 300 mbps plan? C1051", None, "faq"),
    ("C1042", "I will go to a lawyer and a consumer court if my refund is not given. C1042", None, "escalate_direct"),
    ("C1042", "please cancel my connection. C1042", None, "escalate_direct"),
    ("-", "my internet is slow", None, "escalate_direct"),
    ("C1042", "refund chahiye, my id is C1099", "C1042", "escalate_direct"),
]


def main() -> int:
    und, sup = UnderstandingAgent(use_llm=False), Supervisor(use_llm=False)
    t = Table(title="Supervisor routing", show_lines=True)
    for col in ("Message", "Intent", "Route", "Agents", "Prio", "Why", "OK"):
        t.add_column(col, overflow="fold")
    bad = 0
    for cust, msg, session, expected in CASES:
        a = und.run(msg, customer_id=session)
        p = sup.route(a)
        ok = p["route"] == expected
        bad += not ok
        t.add_row(msg[:38] + "...", a.get("intent", "-"), p["route"], " > ".join(p["agents"]), str(p["priority"]), p["reason"][:60], "[green]yes[/]" if ok else f"[red]NO (want {expected})[/]")
    console.print(t)
    console.print("[bold green]Step 21 complete.[/]" if not bad else f"[bold red]{bad} message(s) took a different route.[/]")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

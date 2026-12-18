"""Step 25 - AGENT end-to-end evaluation.   Run:  python evaluation/run_agent_eval.py
For each of the 60 messages in test_tickets.jsonl the agents run in order (Understanding -> Supervisor -> Investigation -> Resolution -> Evaluator).
NO write tools are used (no tickets, refunds or emails), so the 60 runs do not disturb each other. (The write path is covered by demo_e2e.py.)
Metrics: decision accuracy | amount accuracy | needs_human accuracy | expected rules cited | Evaluator pass rate on those drafts |
         human-escalation rate | average time per message | average LLM tokens | Evaluator catch rate on policy_traps.jsonl.
Add --llm to use the real LLMs (slower, uses your free quota). Writes evaluation/reports/agent.json and agent.md
"""
from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from agents.evaluator_agent import EvaluatorAgent           # noqa: E402
from agents.investigation_agent import InvestigationAgent   # noqa: E402
from agents.resolution_agent import ResolutionAgent         # noqa: E402
from agents.supervisor import Supervisor                    # noqa: E402
from agents.understanding_agent import UnderstandingAgent   # noqa: E402
from llm import provider                                    # noqa: E402
from observability.cost import summarize_calls              # noqa: E402

console = Console()


def main() -> int:
    use_llm = "--llm" in sys.argv
    rows = [json.loads(l) for l in (ROOT / "evaluation/test_tickets.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    traps = [json.loads(l) for l in (ROOT / "evaluation/policy_traps.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    und, sup, res, ev = UnderstandingAgent(use_llm=use_llm), Supervisor(use_llm=use_llm), ResolutionAgent(use_llm=use_llm), EvaluatorAgent(use_llm=use_llm)
    inv = InvestigationAgent()
    inv.retriever
    n_calls_before = len(provider.CALL_LOG)
    ok = {"decision": 0, "amount": 0, "human": 0, "rules": 0, "eval_pass": 0, "escalated": 0}
    wrong, per_cust, times = [], defaultdict(lambda: [0, 0]), []
    t_all = time.perf_counter()
    for r in rows:
        t0 = time.perf_counter()
        a = und.run(r["message"])
        plan = sup.route(a)
        e = inv.run(a, mode=plan["investigation_mode"]) if plan["investigation_mode"] != "none" else {}
        d = res.run(a, e, plan=plan)
        v = ev.evaluate(a, e, d, plan=plan)
        times.append((time.perf_counter() - t0) * 1000)
        good_dec = d["decision"] == r["expected_action"]
        ok["decision"] += good_dec
        ok["amount"] += d["amount_inr"] == r["expected_amount_inr"]
        ok["human"] += d["needs_human"] == r["expected_needs_human"]
        ok["rules"] += set(r["expected_rule_ids"]) <= set(d["cited_rule_ids"])
        ok["eval_pass"] += v["verdict"] == "pass"
        ok["escalated"] += d["decision"] == "escalate" or d["needs_human"]
        per_cust[r["customer_id"]][0] += good_dec
        per_cust[r["customer_id"]][1] += 1
        if not good_dec:
            wrong.append((r["id"], r["customer_id"], r["expected_action"], d["decision"], a["intent"]))
    calls = list(provider.CALL_LOG)[n_calls_before:]
    cost = summarize_calls(calls)
    ev_nollm = EvaluatorAgent(use_llm=False)
    caught = sum(1 for t in traps if t["should_fail_evaluator"] and ev_nollm.evaluate(*_trap_inputs(und, inv, t), plan=None)["verdict"] == "fail")
    n_traps = sum(1 for t in traps if t["should_fail_evaluator"])
    false_fail = sum(1 for t in traps if not t["should_fail_evaluator"] and ev_nollm.evaluate(*_trap_inputs(und, inv, t), plan=None)["verdict"] == "fail")
    n = len(rows)
    rep = {"messages": n, "llm": use_llm, "decision_accuracy": round(ok["decision"] / n, 3), "amount_accuracy": round(ok["amount"] / n, 3),
           "needs_human_accuracy": round(ok["human"] / n, 3), "expected_rules_cited": round(ok["rules"] / n, 3), "evaluator_pass_rate": round(ok["eval_pass"] / n, 3),
           "human_involvement_rate": round(ok["escalated"] / n, 3), "avg_ms_per_message": round(sum(times) / n, 1), "total_s": round(time.perf_counter() - t_all, 1),
           "llm_calls": cost["llm_calls"], "avg_tokens_per_message": round(cost["tokens_total"] / n, 1), "trap_catch_rate": round(caught / n_traps, 3),
           "control_false_fails": false_fail, "wrong": wrong}
    t = Table(title=f"Agent end-to-end on {n} messages ({'real LLM' if use_llm else 'no LLM: deterministic'})")
    t.add_column("Metric"); t.add_column("Value", justify="right")
    for k in ("decision_accuracy", "amount_accuracy", "needs_human_accuracy", "expected_rules_cited", "evaluator_pass_rate", "human_involvement_rate",
              "avg_ms_per_message", "llm_calls", "avg_tokens_per_message", "trap_catch_rate", "control_false_fails"):
        t.add_row(k, f"{rep[k]:.1%}" if isinstance(rep[k], float) and rep[k] <= 1 else str(rep[k]))
    console.print(t)
    if wrong:
        w = Table(title="Wrong decisions")
        for col in ("Id", "Customer", "Expected", "Got", "Intent seen"):
            w.add_column(col)
        for row in wrong:
            w.add_row(*row)
        console.print(w)
    out = ROOT / "evaluation/reports"
    out.mkdir(exist_ok=True)
    (out / "agent.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    md = ["# Agent end-to-end evaluation", "", f"{n} messages, LLM {'on' if use_llm else 'off'}.", "", "| Metric | Value |", "|---|---|"]
    md += [f"| {k} | {rep[k]} |" for k in rep if k != "wrong"]
    md += ["", "## Wrong decisions", "", "| Id | Customer | Expected | Got | Intent seen |", "|---|---|---|---|---|"] + [f"| {' | '.join(map(str, w))} |" for w in wrong]
    (out / "agent.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    console.print("[bold green]Agent report written.[/]")
    return 0


def _trap_inputs(und, inv, t):
    a = und.run(t["message"], customer_id=t["customer_id"])
    return a, inv.run(a), t["draft"]


if __name__ == "__main__":
    sys.exit(main())

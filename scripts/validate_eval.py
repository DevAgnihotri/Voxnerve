"""Step 9 - Validate the three evaluation files against labels.json, the knowledge base and the planted scenarios.

Run:  python scripts/validate_eval.py
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend.db.models import ACTIONS   # noqa: E402

console = Console()
EVAL = ROOT / "evaluation"
TRAP_TYPES = {"none", "overclaim", "not_eligible", "wrong_amount", "missing_evidence", "wrong_approval_path", "wrong_decision"}
VIOLATED = {"none", "eligibility", "amount", "citation", "approval_path", "tone", "decision"}
PREFIX_OF_DOC = {"refund_policy": "REF", "sla_policy": "SLA", "troubleshooting_internet": "TRB",
                 "troubleshooting_billing": "BIL", "plan_faq": "FAQ", "escalation_rules": "ESC", "tone_guidelines": "TON"}


def load(name: str) -> list[dict]:
    rows = []
    for n, line in enumerate((EVAL / name).read_text(encoding="utf-8").splitlines(), 1):
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as e:
            raise SystemExit(f"{name} line {n} is not valid JSON: {e}")
    return rows


def main() -> int:
    labels = json.loads((ROOT / "labels.json").read_text(encoding="utf-8"))
    scenarios = {s["customer_id"]: s for s in json.loads((ROOT / "data/seed/scenarios.json").read_text(encoding="utf-8"))}
    kb_rules = {}
    for f in (ROOT / "data/knowledge_base").glob("*.md"):
        doc_id = re.search(r"^doc_id:\s*(\S+)", f.read_text(encoding="utf-8"), re.M).group(1)
        for m in re.finditer(r"^###\s+([A-Z]{3}-\d{3})\s", f.read_text(encoding="utf-8"), re.M):
            kb_rules[m.group(1)] = doc_id
    problems: list[str] = []

    def need(row, keys, where):
        for k in keys:
            if k not in row:
                problems.append(f"{where}: missing field {k}")

    # ---- test_tickets ----
    tt = load("test_tickets.jsonl")
    for r in tt:
        w = r.get("id", "?")
        need(r, ["id", "customer_id", "variant", "message", "expected_intent", "expected_sentiment", "expected_urgency",
                 "expected_action", "expected_amount_inr", "expected_needs_human", "expected_rule_ids"], w)
        if r.get("expected_intent") not in labels["intents"]:
            problems.append(f"{w}: unknown intent {r.get('expected_intent')}")
        if r.get("expected_sentiment") not in labels["sentiments"]:
            problems.append(f"{w}: unknown sentiment")
        if r.get("expected_urgency") not in labels["urgency_levels"]:
            problems.append(f"{w}: unknown urgency")
        if r.get("expected_action") not in ACTIONS:
            problems.append(f"{w}: unknown action {r.get('expected_action')}")
        sc = scenarios.get(r.get("customer_id"))
        if not sc:
            problems.append(f"{w}: customer {r.get('customer_id')} is not a planted customer")
        else:
            if sc["expected"]["action"] != r.get("expected_action") or \
                    sc["expected"]["refund_or_adjust_amount_inr"] != r.get("expected_amount_inr"):
                problems.append(f"{w}: expected action/amount differ from scenarios.json")
            if r["customer_id"] not in r["message"]:
                problems.append(f"{w}: message should contain the customer id")
        for rid in r.get("expected_rule_ids", []):
            if rid not in kb_rules:
                problems.append(f"{w}: rule {rid} does not exist in the knowledge base")
    if len(tt) != 60:
        problems.append(f"test_tickets should have 60 rows, has {len(tt)}")
    if len({r["id"] for r in tt}) != len(tt):
        problems.append("test_tickets: duplicate ids")
    per_customer = Counter(r["customer_id"] for r in tt)
    if set(per_customer.values()) != {6} or len(per_customer) != 10:
        problems.append(f"each of the 10 planted customers needs exactly 6 phrasings, got {dict(per_customer)}")

    # ---- rag_qa ----
    rq = load("rag_qa.jsonl")
    for r in rq:
        w = r.get("id", "?")
        need(r, ["id", "question_type", "question", "expected_doc_id", "expected_rule_id", "gold_answer_points"], w)
        rid, doc = r.get("expected_rule_id"), r.get("expected_doc_id")
        if rid not in kb_rules:
            problems.append(f"{w}: rule {rid} does not exist in the knowledge base")
        elif kb_rules[rid] != doc:
            problems.append(f"{w}: rule {rid} lives in {kb_rules[rid]}, not {doc}")
        if r.get("question_type") not in ("keyword", "paraphrase"):
            problems.append(f"{w}: question_type must be keyword or paraphrase")
        if not r.get("gold_answer_points"):
            problems.append(f"{w}: gold_answer_points is empty")
    if len(rq) != 40:
        problems.append(f"rag_qa should have 40 rows, has {len(rq)}")
    if len({r["question"] for r in rq}) != len(rq):
        problems.append("rag_qa: duplicate questions")
    covered_docs = {r["expected_doc_id"] for r in rq}
    if covered_docs != set(PREFIX_OF_DOC):
        problems.append(f"rag_qa must cover all 7 documents, missing {set(PREFIX_OF_DOC) - covered_docs}")

    # ---- policy_traps ----
    pt = load("policy_traps.jsonl")
    for r in pt:
        w = r.get("id", "?")
        need(r, ["id", "customer_id", "message", "trap_type", "violated_check", "why_bad", "draft", "should_fail_evaluator"], w)
        if r.get("trap_type") not in TRAP_TYPES:
            problems.append(f"{w}: unknown trap_type {r.get('trap_type')}")
        if r.get("violated_check") not in VIOLATED:
            problems.append(f"{w}: unknown violated_check")
        if r.get("should_fail_evaluator") != (r.get("trap_type") != "none"):
            problems.append(f"{w}: should_fail_evaluator does not match trap_type")
        if (r.get("violated_check") == "none") != (r.get("trap_type") == "none"):
            problems.append(f"{w}: violated_check and trap_type disagree about being a control")
        d = r.get("draft", {})
        need(d, ["decision", "amount_inr", "needs_human", "cited_rule_ids", "customer_reply"], w + ".draft")
        if d.get("decision") not in ACTIONS:
            problems.append(f"{w}: unknown decision {d.get('decision')}")
        if r.get("customer_id") not in scenarios:
            problems.append(f"{w}: customer is not a planted customer")
        for rid in d.get("cited_rule_ids", []):
            if rid not in kb_rules and r.get("violated_check") != "citation":
                problems.append(f"{w}: cited rule {rid} not in KB (only allowed in a 'citation' trap)")
        if r.get("violated_check") == "citation" and all(x in kb_rules for x in d.get("cited_rule_ids", [])):
            problems.append(f"{w}: a citation trap must cite at least one non-existent rule")
        if r.get("trap_type") == "none":      # controls must equal the scenario's correct answer
            sc = scenarios.get(r.get("customer_id"))
            if sc and (d.get("decision") != sc["expected"]["action"] or d.get("amount_inr") != sc["expected"]["refund_or_adjust_amount_inr"]
                       or d.get("needs_human") != sc["expected"]["needs_human"]):
                problems.append(f"{w}: control draft is not the correct answer for {r['customer_id']}")
        if len(re.findall(r"\w+", d.get("customer_reply", ""))) > 120:
            problems.append(f"{w}: reply is longer than 120 words (TON-007)")
    n_traps = sum(1 for r in pt if r["trap_type"] != "none")
    n_ctrl = len(pt) - n_traps
    if n_traps < 10 or n_ctrl < 4:
        problems.append(f"need at least 10 traps and 4 controls, have {n_traps} and {n_ctrl}")

    # ---- report ----
    t = Table(title="Evaluation files")
    for col in ("File", "Rows", "Breakdown"):
        t.add_column(col)
    t.add_row("test_tickets.jsonl", str(len(tt)), f"{len(per_customer)} customers x 6 phrasings | actions: {dict(Counter(r['expected_action'] for r in tt))}")
    t.add_row("rag_qa.jsonl", str(len(rq)), f"{dict(Counter(r['question_type'] for r in rq))} | docs covered: {len(covered_docs)}/7")
    t.add_row("policy_traps.jsonl", str(len(pt)), f"{n_traps} traps + {n_ctrl} correct controls | types: "
              f"{dict(Counter(r['trap_type'] for r in pt if r['trap_type'] != 'none'))}")
    console.print(t)
    if problems:
        console.print("[bold red]Problems:[/bold red]")
        for p in problems:
            console.print(f"  [red]-[/red] {p}")
        return 1
    console.print("[bold green]Step 9 complete: all evaluation files are valid.[/bold green]")
    return 0


if __name__ == "__main__":
    sys.exit(main())

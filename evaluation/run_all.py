"""Step 25 - Run all three evaluations and write evaluation/reports/summary.md (the table you paste into the README).
Run:  python evaluation/run_all.py            (add --llm to the agent evaluation with real LLMs)
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REP = ROOT / "evaluation/reports"


def run(script: str, *extra: str) -> int:
    print(f"\n=== {script} ===", flush=True)
    return subprocess.call([sys.executable, str(ROOT / "evaluation" / script), *extra])


def main() -> int:
    rc = 0
    rc |= run("run_nlp_eval.py")
    rc |= run("run_rag_eval.py")
    rc |= run("run_agent_eval.py", *[a for a in sys.argv[1:] if a == "--llm"])
    REP.mkdir(exist_ok=True)
    nlp = json.loads((REP / "nlp.json").read_text(encoding="utf-8"))
    agent = json.loads((REP / "agent.json").read_text(encoding="utf-8"))
    rag = json.loads((ROOT / "evaluation/rag_eval_results.json").read_text(encoding="utf-8"))
    rag_rows = []
    for name, ranks in rag.items():
        hit = sum(1 for r in ranks if r and r <= 3) / len(ranks)
        mrr = sum(1 / r for r in ranks if r) / len(ranks)
        rag_rows.append(f"| {name} | {hit:.0%} | {mrr:.3f} |")
    md = ["# VoxNerve results", "",
          f"## NLP ({nlp['backend']} backend, {nlp['n']} messages)", "", "| Metric | Value |", "|---|---|",
          f"| Intent accuracy / macro-F1 | {nlp['intent']['accuracy']:.1%} / {nlp['intent']['macro_f1']} |",
          f"| Sentiment accuracy / macro-F1 | {nlp['sentiment']['accuracy']:.1%} / {nlp['sentiment']['macro_f1']} |",
          f"| Urgency accuracy | {nlp['urgency_accuracy']:.1%} |", "",
          "## RAG (40 questions)", "", "| System | hit@3 | MRR |", "|---|---|---|", *rag_rows, "",
          f"## Agents end-to-end ({agent['messages']} messages, LLM {'on' if agent['llm'] else 'off'})", "", "| Metric | Value |", "|---|---|",
          f"| Decision accuracy | {agent['decision_accuracy']:.1%} |", f"| Amount accuracy | {agent['amount_accuracy']:.1%} |",
          f"| needs_human accuracy | {agent['needs_human_accuracy']:.1%} |", f"| Expected rule IDs cited | {agent['expected_rules_cited']:.1%} |",
          f"| Human involvement rate | {agent['human_involvement_rate']:.1%} |", f"| Avg time per message | {agent['avg_ms_per_message']} ms |",
          f"| Avg tokens per message | {agent['avg_tokens_per_message']} |", f"| Evaluator trap catch rate | {agent['trap_catch_rate']:.0%} |",
          f"| Evaluator false fails on good drafts | {agent['control_false_fails']} |", ""]
    (REP / "summary.md").write_text("\n".join(md), encoding="utf-8")
    print(f"\nWrote {REP / 'summary.md'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())

"""Step 25 - NLP evaluation: intent and sentiment precision / recall / F1 per class, plus urgency accuracy.
Run:  python evaluation/run_nlp_eval.py
Data: evaluation/test_tickets.jsonl (60 messages with the expected labels).
HONEST NOTE: 60 messages is a SMALL set (some classes have 6 rows). The big held-out test numbers are the ones from Colab (metrics.json in Step 5).
Writes evaluation/reports/nlp.json and nlp.md
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

console = Console()


def prf(gold: list[str], pred: list[str]) -> tuple[dict, float]:
    """Per-class precision/recall/F1 from scratch. macro-F1 = plain average of the class F1s."""
    tp, fp, fn = defaultdict(int), defaultdict(int), defaultdict(int)
    for g, p in zip(gold, pred):
        if g == p:
            tp[g] += 1
        else:
            fp[p] += 1
            fn[g] += 1
    out = {}
    for c in sorted(set(gold) | set(pred)):
        p = tp[c] / (tp[c] + fp[c]) if tp[c] + fp[c] else 0.0
        r = tp[c] / (tp[c] + fn[c]) if tp[c] + fn[c] else 0.0
        out[c] = {"precision": round(p, 3), "recall": round(r, 3), "f1": round(2 * p * r / (p + r), 3) if p + r else 0.0, "support": sum(1 for g in gold if g == c)}
    return out, round(sum(v["f1"] for v in out.values()) / len(out), 3)


def main() -> int:
    from nlp.inference import ModelsMissing, get_engine
    from settings import get_settings
    rows = [json.loads(l) for l in (ROOT / "evaluation/test_tickets.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    try:
        res = get_engine().analyze_many([r["message"] for r in rows])
    except ModelsMissing as exc:
        console.print(f"[red]{exc}[/red]"); return 1
    report = {"backend": get_settings().nlp_backend, "n": len(rows)}
    for key, field in (("intent", "expected_intent"), ("sentiment", "expected_sentiment")):
        gold, pred = [r[field] for r in rows], [a[key] for a in res]
        per, macro = prf(gold, pred)
        acc = round(sum(g == p for g, p in zip(gold, pred)) / len(gold), 3)
        report[key] = {"accuracy": acc, "macro_f1": macro, "per_class": per}
        t = Table(title=f"{key}: accuracy {acc:.1%} | macro-F1 {macro}")
        for col in ("Class", "Precision", "Recall", "F1", "Support"):
            t.add_column(col)
        for c, v in per.items():
            t.add_row(c, str(v["precision"]), str(v["recall"]), str(v["f1"]), str(v["support"]))
        console.print(t)
    urg = round(sum(a["urgency"] == r["expected_urgency"] for a, r in zip(res, rows)) / len(rows), 3)
    report["urgency_accuracy"] = urg
    console.print(f"Urgency accuracy: {urg:.1%} (expected_urgency also depends on database facts, so a text-only rule engine cannot reach 100%)")
    out = ROOT / "evaluation/reports"
    out.mkdir(exist_ok=True)
    (out / "nlp.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    md = [f"# NLP evaluation ({report['backend']} backend, {report['n']} messages)", "",
          f"- Intent accuracy **{report['intent']['accuracy']:.1%}**, macro-F1 **{report['intent']['macro_f1']}**",
          f"- Sentiment accuracy **{report['sentiment']['accuracy']:.1%}**, macro-F1 **{report['sentiment']['macro_f1']}**",
          f"- Urgency accuracy **{urg:.1%}**", "", "| Intent class | P | R | F1 | n |", "|---|---|---|---|---|"]
    md += [f"| {c} | {v['precision']} | {v['recall']} | {v['f1']} | {v['support']} |" for c, v in report["intent"]["per_class"].items()]
    (out / "nlp.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    console.print("[bold green]NLP report written.[/]")
    return 0


if __name__ == "__main__":
    sys.exit(main())

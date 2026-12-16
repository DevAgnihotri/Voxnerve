"""Step 14 - RAG evaluation: does the right rule appear in the top 3?   Run:  python evaluation/run_rag_eval.py

For each of the 40 questions in rag_qa.jsonl we know the correct rule id. Metrics:
  hit@3 = fraction of questions where the correct rule is in the top 3 results
  MRR   = mean of 1/rank of the correct rule (1st place = 1.0, 2nd = 0.5, 3rd = 0.33, not found = 0)
Compared systems:  BM25 only | vector only | hybrid (RRF) | hybrid + rerank | full (query rewriting + hybrid + rerank)
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from rag.hybrid_retriever import HybridRetriever   # noqa: E402
from rag.query_rewriter import QueryRewriter       # noqa: E402

console = Console()


def rank_of(hits, rule_id: str) -> int | None:
    for i, h in enumerate(hits, start=1):
        if rule_id in h.rule_ids:
            return i
    return None


def main() -> int:
    rows = [json.loads(l) for l in (ROOT / "evaluation" / "rag_qa.jsonl").read_text(encoding="utf-8").splitlines()]
    r = HybridRetriever(rewriter=QueryRewriter(use_llm="--llm-rewrite" in sys.argv))
    k, n = r.s.rag_top_k, r.s.rag_candidates
    systems = {
        "BM25 only": lambda q: r.bm25_search(q, k),
        "Vector only": lambda q: r.vector_search(q, k),
        "Hybrid (RRF)": lambda q: r.search(q, rewrite=False, rerank=False)["final"],
        "Hybrid + rerank": lambda q: r.search(q, rewrite=False, rerank=True)["final"],
        "Full (rewrite + hybrid + rerank)": lambda q: r.search(q, rewrite=True, rerank=True)["final"],
    }
    results: dict[str, list] = {}
    table = Table(title=f"RAG comparison on {len(rows)} questions (hit@{k} and MRR)")
    for col in ("System", f"hit@{k} all", f"hit@{k} keyword", f"hit@{k} paraphrase", "MRR", "ms/query"):
        table.add_column(col)
    for name, fn in systems.items():
        t0 = time.perf_counter()
        ranks = [rank_of(fn(q["question"]), q["expected_rule_id"]) for q in rows]
        ms = (time.perf_counter() - t0) * 1000 / len(rows)
        results[name] = ranks

        def hit(sel):
            xs = [rk for rk, q in zip(ranks, rows) if sel(q)]
            return f"{sum(1 for x in xs if x is not None and x <= k)}/{len(xs)}"
        mrr = sum(1 / rk for rk in ranks if rk and rk <= k) / len(rows)
        table.add_row(name, hit(lambda q: True), hit(lambda q: q["question_type"] == "keyword"),
                      hit(lambda q: q["question_type"] == "paraphrase"), f"{mrr:.3f}", f"{ms:.0f}")
    console.print(table)
    console.print(f"Embedder: [bold]{r.embedder.ident}[/bold] | reranker: [bold]{r.reranker.backend}[/bold]")
    misses = [(q["id"], q["expected_rule_id"], q["question"]) for q, rk in zip(rows, results["Full (rewrite + hybrid + rerank)"]) if not rk or rk > k]
    if misses:
        console.print(f"Questions the full pipeline missed ({len(misses)}):")
        for m in misses[:8]:
            console.print(f"  {m[0]} expected {m[1]}: {m[2]}")
    json.dump({name: ranks for name, ranks in results.items()}, open(ROOT / "evaluation" / "rag_eval_results.json", "w"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Step 14 - Demo: watch one question travel through the whole RAG pipeline.

Run:  python scripts/demo_rag.py                      (3 built-in questions)
      python scripts/demo_rag.py "your own question"  (your question)
      add  --llm-rewrite  to let the LLM rewrite the query (needs working keys from Step 11)
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from rag.hybrid_retriever import HybridRetriever, StaleIndex   # noqa: E402
from rag.query_rewriter import QueryRewriter                    # noqa: E402

console = Console()
DEFAULT_QUESTIONS = [
    ("Mera internet is hafte teesri baar band hua. Refund chahiye.", None),
    ("customer has an unpaid overdue invoice but wants a refund for outages", None),
    ("extra charge on my bill", "billing"),          # second value = category filter (shows the metadata filter at work)
]


def column(hits, ranks_key=None) -> str:
    return "\n".join(f"{i}. {h.short()}" for i, h in enumerate(hits, start=1)) or "-"


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    try:
        r = HybridRetriever(rewriter=QueryRewriter(use_llm="--llm-rewrite" in sys.argv))
    except (FileNotFoundError, StaleIndex) as exc:
        console.print(f"[red]{exc}[/red]")
        return 1
    console.print("(bm25#2 means: ranked 2nd in the BM25 list)")
    console.print(f"Embedder: [bold]{r.embedder.ident}[/bold] | reranker: [bold]{r.reranker.backend}[/bold] | {len(r.chunks)} chunks\n")
    for question, category in ([(" ".join(args), None)] if args else DEFAULT_QUESTIONS):
        res = r.search(question, category=category, rewrite=True, rerank=True)
        console.rule(f"[bold]{question}[/bold]" + (f"   (filter: category = {category})" if category else ""))
        console.print("Rewritten queries:", *[f"  - {q}" for q in res["queries"]], sep="\n")
        t = Table(show_lines=True)
        for col in ("BM25 top 3", "Vector top 3", "Fused (RRF) top 5", "FINAL after rerank (top 3)"):
            t.add_column(col)
        fused5 = "\n".join(f"{i}. {h.short()}  [dim]({', '.join(f'{k}#{v}' for k, v in h.ranks.items())})[/dim]"
                           for i, h in enumerate(res["fused"][:5], start=1))
        t.add_row(column(res["bm25"]), column(res["vector"]), fused5, column(res["final"]))
        console.print(t)
        final = res["final"]
        alone = {h.chunk_id for h in res["bm25"]} | {h.chunk_id for h in res["vector"]}
        added = [h.short() for h in final if h.chunk_id not in alone]
        console.print(f"Best answer: [bold green]{final[0].short()}[/bold green] {final[0].title}" if final else "No result")
        if added:
            console.print(f"[cyan]Fusion + rewriting + rerank brought in {', '.join(added)}, which neither plain top-3 list had.[/cyan]")
        if category:
            cats = sorted({r.chunks[h.chunk_id].category for h in final})
            console.print(f"Filter check: every final result has category {cats} (asked for '{category}')")
        console.print()
    console.print("[bold green]Step 14 demo done.[/bold green] Now run:  python evaluation/run_rag_eval.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())

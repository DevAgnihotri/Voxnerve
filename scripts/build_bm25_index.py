"""Step 14 - Build the keyword index (BM25) from the knowledge-base files.  Run:  python scripts/build_bm25_index.py"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from rag.bm25_store import BM25Index   # noqa: E402
from rag.chunker import build_chunks, kb_fingerprint   # noqa: E402
from settings import get_settings   # noqa: E402

console = Console()


def main() -> int:
    s = get_settings()
    kb = s.abs_path(s.kb_dir)
    chunks = build_chunks(kb, s.rag_min_chunk_words)
    if not chunks:
        console.print(f"[red]No knowledge-base files found in {kb}. Finish Step 8.[/red]")
        return 1
    t0 = time.perf_counter()
    idx = BM25Index().build([c.text for c in chunks], [c.category for c in chunks])
    out = s.abs_path(s.bm25_index_path)
    idx.save(out, {"chunks": chunks, "kb_fingerprint": kb_fingerprint(kb)})
    t = Table(title="Chunks per document")
    for col in ("doc_id", "category", "chunks", "rule ids"):
        t.add_column(col, overflow="fold")
    by_doc: dict = {}
    for c in chunks:
        by_doc.setdefault((c.doc_id, c.category), []).append(c)
    for (doc, cat), cs in by_doc.items():
        t.add_row(doc, cat, str(len(cs)), ", ".join("+".join(c.rule_ids) for c in cs)[:70] + " ...")
    console.print(t)
    console.print(f"{len(chunks)} chunks | {len(idx.postings)} distinct terms | built in {(time.perf_counter() - t0) * 1000:.0f} ms | "
                  f"saved to {out.relative_to(ROOT)} ({out.stat().st_size / 1024:.0f} KB)")
    console.print("[bold green]BM25 index ready.[/bold green]")
    return 0


if __name__ == "__main__":
    sys.exit(main())

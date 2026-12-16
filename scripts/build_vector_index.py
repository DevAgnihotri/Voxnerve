"""Step 14 - Build the vector index in Qdrant (embedded). Run:  python scripts/build_vector_index.py [--with-tickets]

The first run downloads the embedding model (~130 MB, once). Needs the BM25 index first (it reads the same chunks).
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402

from rag import qdrant_store   # noqa: E402
from rag.bm25_store import BM25Index   # noqa: E402
from rag.chunker import kb_fingerprint   # noqa: E402
from rag.embedder import get_embedder   # noqa: E402
from settings import get_settings   # noqa: E402

console = Console()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-tickets", action="store_true", help="also index the 2000 past tickets (collection past_tickets)")
    args = ap.parse_args()
    s = get_settings()
    path = s.abs_path(s.bm25_index_path)
    if not path.exists():
        console.print("[red]Run  python scripts/build_bm25_index.py  first.[/red]")
        return 1
    _, extra = BM25Index.load(path)
    if extra["kb_fingerprint"] != kb_fingerprint(s.abs_path(s.kb_dir)):
        console.print("[red]The KB changed after the BM25 index was built. Run build_bm25_index.py again first.[/red]")
        return 1
    chunks = extra["chunks"]
    emb = get_embedder()
    console.print(f"Embedding backend: [bold]{emb.backend}[/bold] ({s.embedding_model if emb.backend == 'bge' else 'offline hashing'}). "
                  f"The first run with 'bge' downloads the model, please wait ...")
    t0 = time.perf_counter()
    vecs = emb.encode([c.text for c in chunks])
    n = qdrant_store.rebuild_collection(qdrant_store.KB, vecs, [c.payload() for c in chunks])
    console.print(f"kb_chunks: {n} vectors of size {vecs.shape[1]} in {time.perf_counter() - t0:.1f}s")
    if args.with_tickets:
        from backend.db.session import get_connection
        rows = [dict(r) for r in get_connection(read_only=True).execute(
            "SELECT ticket_id, customer_id, category, description, status, created_at FROM tickets ORDER BY ticket_id")]
        t1 = time.perf_counter()
        tv = emb.encode([r["description"] for r in rows])
        m = qdrant_store.rebuild_collection(qdrant_store.TICKETS, tv, rows)
        console.print(f"past_tickets: {m} vectors in {time.perf_counter() - t1:.1f}s")
    emb.flush()
    qdrant_store.close_client()
    import json
    (s.abs_path("data") / "vector_index_meta.json").write_text(json.dumps({"embedder": emb.ident}), encoding="utf-8")
    console.print("[bold green]Vector index ready.[/bold green]")
    return 0


if __name__ == "__main__":
    sys.exit(main())

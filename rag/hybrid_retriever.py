"""Step 14 - The main RAG entry point:  retriever.search("question")  ->  top rules with their rule ids.

    rewrite (2-3 query versions)  ->  BM25 + vector search for EACH version  ->  RRF merge  ->  cross-encoder rerank  ->  top-k

RRF (Reciprocal Rank Fusion): every result list gives a chunk  1 / (RRF_K + rank)  points; points from all lists are added in a
dictionary. A chunk that is high in BOTH keyword and meaning search wins, and no score scaling is needed (BM25 scores and cosine
scores are not comparable, ranks are). The best N of the merged dictionary are picked with heapq.nlargest.
"""
from __future__ import annotations

import heapq
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from rag import qdrant_store
from rag.bm25_store import BM25Index
from rag.chunker import Chunk, build_chunks, kb_fingerprint
from rag.embedder import Embedder, get_embedder
from rag.query_rewriter import QueryRewriter
from rag.reranker import Reranker
from settings import Settings, get_settings


@dataclass
class Hit:
    chunk_id: int
    doc_id: str
    rule_ids: list[str]
    title: str
    text: str
    score: float
    stage: str                                            # which stage produced this ranking
    ranks: dict = field(default_factory=dict)             # e.g. {"bm25": 2, "vector": 1} (1 = best), shows what hybrid added

    def short(self) -> str:
        return "+".join(self.rule_ids)


class StaleIndex(RuntimeError):
    pass


class HybridRetriever:
    def __init__(self, settings: Settings | None = None, embedder: Embedder | None = None, reranker: Reranker | None = None,
                 rewriter: QueryRewriter | None = None, check_fresh: bool = True) -> None:
        self.s = settings or get_settings()
        path = self.s.abs_path(self.s.bm25_index_path)
        if not path.exists():
            raise FileNotFoundError(f"{path} not found. Run: python scripts/build_bm25_index.py")
        self.bm25, extra = BM25Index.load(path)
        self.chunks: list[Chunk] = extra["chunks"]
        self.embedder = embedder or get_embedder()
        self.reranker = reranker or Reranker(self.s)
        self.rewriter = rewriter or QueryRewriter(use_llm=False)
        if check_fresh and extra.get("kb_fingerprint") != kb_fingerprint(self.s.abs_path(self.s.kb_dir)):
            raise StaleIndex("The knowledge-base files changed after the index was built. Run build_bm25_index.py and build_vector_index.py again.")
        if not qdrant_store.get_client(self.s).collection_exists(qdrant_store.KB):
            raise FileNotFoundError("Qdrant collection 'kb_chunks' not found. Run: python scripts/build_vector_index.py")
        meta = self.s.abs_path("data") / "vector_index_meta.json"
        built_with = json.loads(meta.read_text(encoding="utf-8")).get("embedder") if meta.exists() else None
        if built_with != self.embedder.ident:
            raise StaleIndex(f"The vector index was built with {built_with!r} but .env now says {self.embedder.ident!r}. "
                             f"Run build_vector_index.py again (or put EMBEDDER_BACKEND back).")

    # ---------- the individual retrievers (also used alone by the evaluation) ----------
    def _hit(self, cid: int, score: float, stage: str, ranks: dict | None = None) -> Hit:
        c = self.chunks[cid]
        return Hit(cid, c.doc_id, c.rule_ids, c.title, c.text, score, stage, ranks or {})

    def bm25_search(self, query: str, k: int, category: str | None = None) -> list[Hit]:
        return [self._hit(cid, sc, "bm25") for cid, sc in self.bm25.search(query, k, category)]

    def vector_search(self, query: str, k: int, category: str | None = None) -> list[Hit]:
        vec = self.embedder.encode([query], query=True)[0]
        res = qdrant_store.search(qdrant_store.KB, vec, k, {"category": category} if category else None)
        return [self._hit(pid, sc, "vector") for pid, sc, _ in res]

    # ---------- fusion ----------
    def fuse(self, ranked_lists: dict[str, list[Hit]], top_n: int) -> list[Hit]:
        """ranked_lists: {"bm25#0": [...], "vector#0": [...], ...}. Returns the best top_n by RRF score."""
        score: dict[int, float] = defaultdict(float)
        ranks: dict[int, dict] = defaultdict(dict)
        for name, hits in ranked_lists.items():
            kind = name.split("#")[0]
            for rank, h in enumerate(hits, start=1):
                score[h.chunk_id] += 1.0 / (self.s.rrf_k + rank)
                ranks[h.chunk_id][kind] = min(rank, ranks[h.chunk_id].get(kind, 10 ** 9))
        best = heapq.nlargest(top_n, score.items(), key=lambda kv: kv[1])
        return [self._hit(cid, sc, "fused", ranks[cid]) for cid, sc in best]

    # ---------- the full pipeline ----------
    def search(self, question: str, category: str | None = None, k: int | None = None, rewrite: bool = True,
               rerank: bool = True) -> dict:
        k = k or self.s.rag_top_k
        queries = self.rewriter.rewrite(question) if rewrite else [question]
        lists: dict[str, list[Hit]] = {}
        for i, q in enumerate(queries):
            lists[f"bm25#{i}"] = self.bm25_search(q, self.s.rag_candidates, category)
            lists[f"vector#{i}"] = self.vector_search(q, self.s.rag_candidates, category)
        fused = self.fuse(lists, self.s.rag_rerank_top_n)
        if rerank and fused:
            scores = self.reranker.score(question, [h.text for h in fused])        # ONE batch for all candidates
            order = sorted(range(len(fused)), key=lambda i: -scores[i])
            final = [Hit(fused[i].chunk_id, fused[i].doc_id, fused[i].rule_ids, fused[i].title, fused[i].text, scores[i],
                         "reranked", fused[i].ranks) for i in order[:k]]
        else:
            final = fused[:k]
        return {"question": question, "queries": queries, "bm25": lists["bm25#0"][:k], "vector": lists["vector#0"][:k],
                "fused": fused, "final": final}

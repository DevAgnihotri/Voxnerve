"""Step 14 - Re-order the best candidates with a cross-encoder.

Retrieval (BM25 / vectors) compares the question and each chunk SEPARATELY, which is fast but rough. A cross-encoder reads the
question and the chunk TOGETHER and says how well the chunk answers the question: much more accurate, but slow. So we run it only
on the top ~20 fused candidates (in one batch), never on the whole knowledge base.

Backends (RERANKER_BACKEND in .env):  cross_encoder = cross-encoder/ms-marco-MiniLM-L-6-v2 (real)  |  lexical = tiny offline fallback.
"""
from __future__ import annotations

import re

from rag.bm25_store import tokenize
from settings import Settings, get_settings


class Reranker:
    def __init__(self, settings: Settings | None = None, backend: str | None = None) -> None:
        self.s = settings or get_settings()
        self.backend = backend or self.s.reranker_backend
        self._model = None

    def _load(self):
        if self._model is None:
            try:
                from sentence_transformers import CrossEncoder
            except ImportError as exc:
                raise RuntimeError("sentence-transformers is not installed. Run: pip install sentence-transformers") from exc
            self._model = CrossEncoder(self.s.reranker_model, device="cpu")
        return self._model

    @staticmethod
    def _lexical(query: str, text: str) -> float:
        q, t = tokenize(query), set(tokenize(text))
        if not q:
            return 0.0
        uni = sum(w in t for w in q) / len(q)
        qb = {f"{a} {b}" for a, b in zip(q, q[1:])}
        tb_list = tokenize(text)
        tb = {f"{a} {b}" for a, b in zip(tb_list, tb_list[1:])}
        return uni + (0.5 * len(qb & tb) / len(qb) if qb else 0.0)

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        if self.backend == "lexical":
            return [self._lexical(query, t) for t in texts]
        return [float(x) for x in self._load().predict([(query, t) for t in texts], batch_size=16, show_progress_bar=False)]

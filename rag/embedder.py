"""Step 13 - Turn text into vectors (embeddings). Used by duplicate detection now, and by the RAG pipeline in Step 14.

Two backends, chosen by EMBEDDER_BACKEND in .env:
  bge  : BAAI/bge-small-en-v1.5 via sentence-transformers. Real meaning-aware vectors (384 numbers per text). Needs a one-time
         download (~130 MB) and then works offline on CPU.
  hash : "feature hashing" fallback. Words are hashed into 384 buckets. No download, no model, same shape of output.
         It matches WORDS (not meaning), so it is only good for offline tests and as a safety net.

Both return L2-normalised float32 vectors, so  cosine similarity = plain dot product  (one matrix multiplication for many pairs).

Speed tricks: (1) an in-memory LRU, (2) a disk cache file per model so a text is embedded only once, ever.
"""
from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from pathlib import Path

import numpy as np

from settings import Settings, get_settings

BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "   # recommended for bge SEARCH queries only
DIM = 384


class Embedder:
    def __init__(self, settings: Settings | None = None, backend: str | None = None) -> None:
        self.s = settings or get_settings()
        self.backend = backend or self.s.embedder_backend
        self.dim = DIM
        self._model = None
        self.mem: OrderedDict[str, np.ndarray] = OrderedDict()      # level 1: LRU in memory
        self.max_mem = 5000
        slug = re.sub(r"[^a-z0-9]+", "_", (self.s.embedding_model if self.backend == "bge" else "hash").lower())
        cache_dir = self.s.abs_path(self.s.embedding_cache_dir)
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.disk_path = cache_dir / f"{slug}.npz"                   # level 2: one file with every vector computed so far
        self.disk: dict[str, np.ndarray] = {}
        if self.disk_path.exists():
            with np.load(self.disk_path) as z:
                self.disk = {k: z[k] for k in z.files}
        self._dirty = False
        self.hits = self.misses = 0

    # ---------- the two backends ----------
    def _load_bge(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError("sentence-transformers is not installed. Run: pip install sentence-transformers") from exc
            self._model = SentenceTransformer(self.s.embedding_model, device="cpu")
        return self._model

    @staticmethod
    def _hash_vec(text: str) -> np.ndarray:
        words = re.findall(r"[a-z0-9]+", text.lower())
        feats = words + [f"{a}_{b}" for a, b in zip(words, words[1:])]          # words + word pairs
        v = np.zeros(DIM, dtype=np.float32)
        for f in feats:
            h = int(hashlib.md5(f.encode()).hexdigest()[:8], 16)
            v[h % DIM] += 1.0 if (h >> 31) & 1 else -1.0                          # the +/- sign trick keeps collisions fair
        v = np.sign(v) * np.sqrt(np.abs(v))                                      # dampen very repeated words
        n = np.linalg.norm(v)
        return v / n if n else v

    def _compute(self, texts: list[str]) -> np.ndarray:
        if self.backend == "hash":
            return np.stack([self._hash_vec(t) for t in texts]) if texts else np.zeros((0, DIM), np.float32)
        vecs = self._load_bge().encode(texts, batch_size=32, normalize_embeddings=True, show_progress_bar=len(texts) > 200)
        return np.asarray(vecs, dtype=np.float32)

    @property
    def ident(self) -> str:
        """Name of this embedding space. Vectors from different models must never be mixed in one index."""
        return f"{self.backend}:{self.s.embedding_model if self.backend == 'bge' else 'hash'}"

    # ---------- public API ----------
    def encode(self, texts: list[str], query: bool = False) -> np.ndarray:
        """texts -> matrix (len(texts) x 384). query=True adds the bge search-query prefix (only for RAG questions)."""
        if isinstance(texts, str):
            texts = [texts]
        prefix = BGE_QUERY_PREFIX if (query and self.backend == "bge") else ""
        keys = [hashlib.sha256((prefix + t).encode("utf-8")).hexdigest()[:24] for t in texts]
        missing = {}
        for k, t in zip(keys, texts):
            if k in self.mem:
                self.mem.move_to_end(k)
                self.hits += 1
            elif k in self.disk:
                self._remember(k, self.disk[k])
                self.hits += 1
            elif k not in missing:
                missing[k] = prefix + t
        if missing:
            self.misses += len(missing)
            new = self._compute(list(missing.values()))
            for k, vec in zip(missing, new):
                self._remember(k, vec)
                self.disk[k] = vec
            self._dirty = True
        return np.stack([self.mem[k] if k in self.mem else self.disk[k] for k in keys]) if keys else np.zeros((0, DIM), np.float32)

    def _remember(self, key: str, vec: np.ndarray) -> None:
        self.mem[key] = vec
        self.mem.move_to_end(key)
        while len(self.mem) > self.max_mem:
            self.mem.popitem(last=False)                   # drop the least recently used

    def flush(self) -> None:
        """Write new vectors to the disk cache (call once after a big job)."""
        if self._dirty:
            np.savez(self.disk_path, **self.disk)
            self._dirty = False


_EMBEDDER: Embedder | None = None


def get_embedder() -> Embedder:
    global _EMBEDDER
    if _EMBEDDER is None:
        _EMBEDDER = Embedder()
    return _EMBEDDER

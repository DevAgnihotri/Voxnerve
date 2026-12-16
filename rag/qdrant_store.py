"""Step 14 - Meaning-based (vector) search with Qdrant in EMBEDDED local mode (just a folder on disk, no server, no Docker).

Qdrant stores each vector in an HNSW graph ("Hierarchical Navigable Small World"): a layered map of neighbours, so a search
walks a few hops instead of comparing against every vector (sub-linear). We also store metadata (payload) next to each vector and can
FILTER on it, e.g. category == "billing", so a billing question never returns troubleshooting rules.

Two collections: kb_chunks (policy rules) and past_tickets (old tickets, used later for "similar past cases").
Local mode allows ONE open client per folder, so everything shares one client through get_client().
"""
from __future__ import annotations

import atexit

import numpy as np
from qdrant_client import QdrantClient, models

from settings import Settings, get_settings

KB = "kb_chunks"
TICKETS = "past_tickets"
_CLIENT: QdrantClient | None = None


def get_client(settings: Settings | None = None) -> QdrantClient:
    global _CLIENT
    if _CLIENT is None:
        s = settings or get_settings()
        path = s.abs_path(s.qdrant_path)
        path.mkdir(parents=True, exist_ok=True)
        _CLIENT = QdrantClient(path=str(path))
        atexit.register(close_client)          # close cleanly when the program ends (avoids a noisy shutdown error)
    return _CLIENT


def close_client() -> None:
    global _CLIENT
    if _CLIENT is not None:
        _CLIENT.close()
        _CLIENT = None


def rebuild_collection(name: str, vectors: np.ndarray, payloads: list[dict], client: QdrantClient | None = None) -> int:
    """Delete the collection if it exists, create it again and insert everything. Returns the number of points."""
    client = client or get_client()
    if client.collection_exists(name):
        client.delete_collection(name)
    client.create_collection(name, vectors_config=models.VectorParams(size=int(vectors.shape[1]), distance=models.Distance.COSINE))
    for start in range(0, len(payloads), 256):               # insert in batches
        sl = slice(start, start + 256)
        client.upsert(name, points=[models.PointStruct(id=start + i, vector=v.tolist(), payload=p)
                                    for i, (v, p) in enumerate(zip(vectors[sl], payloads[sl]))])
    return client.count(name).count


def search(name: str, vector: np.ndarray, k: int = 10, filters: dict | None = None,
           client: QdrantClient | None = None) -> list[tuple[int, float, dict]]:
    """-> [(point id, cosine score, payload)] best first. filters = {"category": "billing"} keeps only matching points."""
    client = client or get_client()
    flt = models.Filter(must=[models.FieldCondition(key=k_, match=models.MatchValue(value=v))
                              for k_, v in (filters or {}).items()]) if filters else None
    res = client.query_points(name, query=vector.tolist(), limit=k, query_filter=flt, with_payload=True)
    return [(int(p.id), float(p.score), p.payload or {}) for p in res.points]

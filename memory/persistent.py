"""Step 23 - PERSISTENT memory: facts about a customer that outlive one chat (table memory_facts).
  remember(customer, fact, run_id): if a very similar fact already exists (cosine >= 0.90) we UPDATE it (new date + run id)
                                    instead of adding a duplicate. This is the "dedup" rule.
  recall(customer, query, k)      : the k most similar facts. Facts per customer are few, so we embed them on the fly
                                    (the embedder caches vectors on disk) and take cosine with one matrix product.
Deviation from the blueprint: no separate Qdrant collection for facts. A customer has a handful of facts, a matrix
product over them is instant, and one less thing can go out of sync with the table.
"""
from __future__ import annotations

import numpy as np

from mcp_servers.common import open_db
from settings import get_settings


class PersistentMemory:
    def __init__(self, embedder=None, db_path=None, threshold: float | None = None) -> None:
        s = get_settings()
        self.s, self.db_path = s, db_path
        self._embedder = embedder
        self.threshold = threshold if threshold is not None else s.memory_dedup_threshold
        self.conn = open_db(read_only=False, path=db_path)

    @property
    def embedder(self):
        if self._embedder is None:
            from rag.embedder import get_embedder
            self._embedder = get_embedder()
        return self._embedder

    def _facts(self, customer_id: str) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT fact_id, fact, source_run_id, created_at FROM memory_facts WHERE customer_id = ? ORDER BY fact_id", [customer_id])]

    def remember(self, customer_id: str, fact: str, run_id: str | None = None) -> dict:
        now = self.s.now().strftime("%Y-%m-%d %H:%M:%S")
        old = self._facts(customer_id)
        if old:
            vecs = self.embedder.encode([f["fact"] for f in old] + [fact])
            sims = vecs[:-1] @ vecs[-1]
            best = int(np.argmax(sims))
            if sims[best] >= self.threshold:                      # near-duplicate: update, do not insert
                self.conn.execute("UPDATE memory_facts SET fact = ?, source_run_id = ?, created_at = ? WHERE fact_id = ?", [fact, run_id, now, old[best]["fact_id"]])
                self.conn.commit()
                return {"action": "updated", "fact_id": old[best]["fact_id"], "similarity": round(float(sims[best]), 3)}
        cur = self.conn.execute("INSERT INTO memory_facts (customer_id, fact, source_run_id, created_at) VALUES (?,?,?,?)", [customer_id, fact, run_id, now])
        self.conn.commit()
        return {"action": "inserted", "fact_id": cur.lastrowid}

    def recall(self, customer_id: str, query: str, k: int = 3) -> list[dict]:
        facts = self._facts(customer_id)
        if not facts:
            return []
        vecs = self.embedder.encode([f["fact"] for f in facts] + [query])
        sims = vecs[:-1] @ vecs[-1]
        order = np.argsort(-sims)[:k]
        return [{**facts[i], "similarity": round(float(sims[i]), 3)} for i in order]

"""Step 23 - ONE Memory object that the graph uses (agents/graph.py calls recall() before the Supervisor and remember() at the end).
Write rule: remember() is called only from a run whose draft the Evaluator PASSED. A failed or rejected-by-evaluator draft never becomes a memory.
"""
from __future__ import annotations

import re

from memory.conversation import ConversationMemory
from memory.customer_cache import LRUCache
from memory.persistent import PersistentMemory
from settings import get_settings

HINGLISH = re.compile(r"\b(mera|meri|hai|nahi|kal|baar|chahiye|karo|kya|mein|band|hafte|paisa|rupaye|jaldi)\b", re.I)


class Memory:
    def __init__(self, customer_db, embedder=None, db_path=None) -> None:
        s = get_settings()
        self.db = customer_db
        self.conversation = ConversationMemory(s.memory_turns)
        self.customers = LRUCache(s.customer_cache_size)
        self.persistent = PersistentMemory(embedder, db_path)

    def customer(self, customer_id: str) -> dict | None:
        hit = self.customers.get(customer_id)
        if hit is not None:
            return hit
        res = self.db.get_customer(customer_id, caller="memory")
        if res["ok"]:
            self.customers.put(customer_id, res["data"])
            return res["data"]
        return None

    def recall(self, customer_id: str | None, message: str) -> dict:
        if not customer_id:
            return {}
        c = self.customer(customer_id) or {}
        return {"segment": c.get("segment", "standard"), "facts": self.persistent.recall(customer_id, message, 3),
                "language": "hinglish" if HINGLISH.search(message) else "english"}

    def remember(self, state: dict) -> list[dict]:
        cid, d, an = state.get("customer_id"), state.get("draft") or {}, state.get("analysis") or {}
        if not cid:
            return []
        facts = []
        if d.get("decision") in ("refund", "billing_adjust"):
            facts.append(f"{d['decision']} of Rs {d.get('amount_inr')} requested ({state.get('status')}); reasons: {'; '.join(d.get('reasons', []))[:150]}")
        elif d.get("decision") == "escalate":
            facts.append(f"case handed to a human: {'; '.join(d.get('reasons', []))[:150]}")
        if HINGLISH.search(state.get("raw_message", "")):
            facts.append("customer writes in Hinglish: reply in Hinglish")
        return [self.persistent.remember(cid, f, state.get("run_id")) for f in facts]

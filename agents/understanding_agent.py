"""Step 17 - UNDERSTANDING AGENT.   "What does this customer want, how upset are they, how urgent, is it a repeat?"

Pipeline (each part is small and testable):
  1. customer id        : from the session if known, else found in the message (regex). If both exist and differ -> flag.
  2. repeat history     : tickets of this customer in the last 30 days (CustomerDB) -> feeds the urgency score.
  3. NLP                : intent + sentiment + urgency + entities   (Step 12: nlp.inference.NLPEngine)
  4. LLM second opinion : ONLY when the classifier was unsure (low_confidence). If the LLM is down we keep the safe answer.
  5. duplicate check    : only this customer's open tickets (Step 13), so it stays fast and private.
  6. summary            : only for long messages (Step 13).
The agent never decides refunds. It only describes the message. Facts about the customer come from the database, not the LLM.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from mcp_servers.customer_db_server import CustomerDB
from nlp.ner import EntityExtractor
from nlp.similarity import DuplicateIndex
from nlp.summarizer import summarize
from settings import get_settings

PROMPT = (Path(__file__).resolve().parent / "prompts" / "understanding.md").read_text(encoding="utf-8")
INTENTS = json.loads((Path(__file__).resolve().parent.parent / "labels.json").read_text(encoding="utf-8"))["intents"]


class UnderstandingAgent:
    def __init__(self, db: CustomerDB | None = None, engine=None, embedder=None, complete_json_fn=None, use_llm: bool = True) -> None:
        """engine / embedder / complete_json_fn can be injected (tests do). Normally they are created on first use."""
        self.s = get_settings()
        self.db = db or CustomerDB()
        self._engine, self._embedder, self._cj, self.use_llm = engine, embedder, complete_json_fn, use_llm
        self.extractor = EntityExtractor(ner_model=self.s.ner_model)

    @property
    def engine(self):
        if self._engine is None:
            from nlp.inference import get_engine
            self._engine = get_engine()
        return self._engine

    @property
    def embedder(self):
        if self._embedder is None:
            from rag.embedder import get_embedder
            self._embedder = get_embedder()
        return self._embedder

    def _second_opinion(self, text: str) -> dict | None:
        """Ask the LLM only for an intent label. Returns None on any problem (the safe answer stays)."""
        if not self.use_llm:
            return None
        try:
            cj = self._cj
            if cj is None:
                from llm.provider import complete_json as cj
            out = cj("understanding", [{"role": "system", "content": PROMPT}, {"role": "user", "content": text}])
            return out if out.get("intent") in INTENTS else None
        except Exception:                                      # noqa: BLE001 - LLM trouble must not stop the pipeline
            return None

    def run(self, raw_message: str, customer_id: str | None = None) -> dict:
        t0 = time.perf_counter()
        text = (raw_message or "").strip()
        if not text:
            return {"error": "empty message", "flags": ["empty_message"]}
        flags: list[str] = []
        found = self.extractor.extract(text).get("customer_id")
        cid = (customer_id or found or "").upper() or None
        if customer_id and found and customer_id.upper() != found.upper():
            flags.append("customer_id_mismatch")               # session says C1042, message says C1099: a human should look
        if not cid:
            flags.append("customer_id_missing")

        history: list[dict] = []
        if cid:
            res = self.db.get_ticket_history(cid, days=self.s.thresholds()["values"]["escalation_window_days"], limit=100, caller="understanding_agent")
            if res["ok"]:
                history = res["data"]["tickets"]
            else:
                flags.append("customer_not_found" if res["error"]["code"] == "NOT_FOUND" else "history_unavailable")

        a = self.engine.analyze_many([text], [len(history)])[0]
        a["customer_id"], a["tickets_last_30d"] = cid, len(history)

        if a["low_confidence"]:
            flags.append("low_confidence")
            second = self._second_opinion(text)
            if second:
                a["intent"], a["intent_source"] = second["intent"], "llm_second_opinion"
                flags.append("intent_from_llm")
        a.setdefault("intent_source", "classifier")

        # duplicate check on THIS customer's tickets only
        a["duplicate_of"], a["duplicate_candidates"] = None, []
        if cid and history:
            idx = DuplicateIndex([{**t, "customer_id": cid} for t in history], self.embedder,
                                 self.s.duplicate_threshold_same_customer, self.s.duplicate_threshold)
            hits = idx.find_duplicates(text, cid, a["intent"], self.s.now(), self.s.thresholds()["values"]["duplicate_window_days"])
            a["duplicate_candidates"] = hits
            if hits and hits[0]["confidence"] == "high":
                a["duplicate_of"] = hits[0]["ticket_id"]
                flags.append("duplicate")
            elif hits:
                flags.append("possible_duplicate")
        if a["intent"] == "escalation":
            flags.append("wants_human")
        a["summary"] = summarize(text, use_llm=self.use_llm)
        a["flags"], a["agent_ms"] = flags, round((time.perf_counter() - t0) * 1000, 1)
        return a

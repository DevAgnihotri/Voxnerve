"""Step 23 - CONVERSATION memory: a bounded buffer (deque) of the last N turns per session.
When a new turn pushes the oldest one out, the old turn is folded into a short running summary, so memory never grows.
deque(maxlen=N) drops the oldest item automatically; we grab it first and compress it.
"""
from __future__ import annotations

from collections import deque

from nlp.summarizer import extractive_summary

SUMMARY_LIMIT = 400


class ConversationMemory:
    def __init__(self, max_turns: int = 6) -> None:
        self.max_turns = max_turns
        self._turns: dict[str, deque] = {}
        self._summary: dict[str, str] = {}

    def add(self, session_id: str, role: str, text: str) -> None:
        buf = self._turns.setdefault(session_id, deque(maxlen=self.max_turns))
        if len(buf) == buf.maxlen:                                   # full: the oldest turn is about to fall off
            old = buf[0]
            folded = (self._summary.get(session_id, "") + f" {old['role']}: {extractive_summary(old['text'], 1)}").strip()
            self._summary[session_id] = folded[-SUMMARY_LIMIT:]       # keep only the newest part of the summary
        buf.append({"role": role, "text": text})

    def get(self, session_id: str) -> dict:
        return {"summary": self._summary.get(session_id, ""), "turns": list(self._turns.get(session_id, []))}

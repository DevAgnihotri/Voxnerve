"""Step 21 - SUPERVISOR.   Reads the Understanding result and decides WHICH agents run (the "plan").

Rules first (fast, free, predictable, explainable). The LLM is asked only when the rules cannot decide:
the classifier was unsure (low_confidence) AND the intent fell into the catch-all bucket.
If the LLM is down or answers nonsense, we choose escalate_direct (a human looks), the safe side.

Routes live in data/agents/routing_table.json:
    escalate_direct : Resolution -> Evaluator          (no evidence collection; a human will handle it)
    faq             : Investigation(RAG only) -> Resolution -> Evaluator
    full            : Investigation(DB + RAG) -> Resolution -> Evaluator
The plan also carries a priority (0-100) that Step 23 uses to order the inbox (urgency + segment + wait).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TABLE = json.loads((ROOT / "data/agents/routing_table.json").read_text(encoding="utf-8"))
PROMPT = (ROOT / "agents/prompts/supervisor.md").read_text(encoding="utf-8")
LEGAL = re.compile(r"\b(lawyer|legal|consumer court|court|advocate|regulator|trai|notice)\b", re.I)
ABUSE = re.compile(r"\b(idiot|stupid|bastard|kill|bomb|scam artists?)\b", re.I)
URGENCY_POINTS = {"high": 60, "medium": 35, "low": 10}
SEGMENT_POINTS = {"business": 25, "premium": 15, "standard": 0}


class Supervisor:
    def __init__(self, complete_json_fn=None, use_llm: bool = True, threshold_ticket_count: int | None = None) -> None:
        from settings import get_settings
        self.s = get_settings()
        self._cj, self.use_llm = complete_json_fn, use_llm
        self.ticket_limit = threshold_ticket_count or self.s.thresholds()["values"]["escalation_ticket_count"]

    def _plan(self, route: str, reason: str, source: str, analysis: dict, memory: dict | None) -> dict:
        r = TABLE["routes"][route]
        prio = URGENCY_POINTS.get(analysis.get("urgency", "low"), 10)
        prio += SEGMENT_POINTS.get((memory or {}).get("segment", "standard"), 0)
        prio += min(analysis.get("tickets_last_30d", 0) * 3, 15)
        if analysis.get("sentiment") == "negative":
            prio += 5
        return {"route": route, "agents": list(r["agents"]), "investigation_mode": r["investigation_mode"], "reason": reason,
                "source": source, "priority": min(prio, 100)}

    def _ask_llm(self, text: str) -> tuple[str, str] | None:
        if not self.use_llm:
            return None
        try:
            cj = self._cj
            if cj is None:
                from llm.provider import complete_json as cj
            out = cj("supervisor", [{"role": "system", "content": PROMPT}, {"role": "user", "content": text}])
            return (out["route"], str(out.get("reason", ""))[:100]) if out.get("route") in TABLE["routes"] else None
        except Exception:                                        # noqa: BLE001
            return None

    def route(self, analysis: dict, memory: dict | None = None) -> dict:
        flags, text, intent = analysis.get("flags", []), analysis.get("text", ""), analysis.get("intent", "general_inquiry")
        P = lambda route, reason, source="rules": self._plan(route, reason, source, analysis, memory)      # noqa: E731
        if "empty_message" in flags:
            return P("escalate_direct", "empty message")
        if "customer_id_missing" in flags or "customer_id_mismatch" in flags or "customer_not_found" in flags:
            return P("escalate_direct", "customer identity is missing, wrong or unknown: a human must verify it first")
        if LEGAL.search(text):
            return P("escalate_direct", "legal or regulator threat (ESC-001)")
        if ABUSE.search(text):
            return P("escalate_direct", "abusive or threatening language (ESC-004)")
        if analysis.get("tickets_last_30d", 0) >= self.ticket_limit:
            return P("escalate_direct", f"{analysis['tickets_last_30d']} tickets in 30 days (ESC-002)")
        if intent in TABLE["direct_human_intents"]:
            return P("escalate_direct", f"intent {intent} goes to a human")
        if analysis.get("low_confidence") and intent == "general_inquiry":
            ans = self._ask_llm(text)                            # the ONLY place the Supervisor uses the LLM
            if ans:
                return P(ans[0], "unclear message, LLM chose: " + ans[1], "llm")
            return P("escalate_direct", "unclear message and no LLM answer: a human looks (safe default)")
        if analysis.get("duplicate_of"):
            return P("full", f"duplicate of {analysis['duplicate_of']}: Resolution will link it (evidence needed to confirm)")
        if intent in TABLE["faq_intents"]:
            return P("faq", f"{intent}: information only")
        return P("full", f"{intent}: needs the customer's facts and the policy")

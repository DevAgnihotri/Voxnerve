"""Step 14 - Rewrite the customer's question into 2-3 search-friendly versions.

"internet band hai" is a bad search for a policy written in English. Variants like "connectivity outage troubleshooting steps" or
"refund eligibility outage" find the right rules. Two ways to make them:
  LLM         : the "rag" role model returns JSON {"queries": [...]}.   (cached, so the same question never costs quota twice)
  rule-based  : a small dictionary of Hinglish / slang -> policy words. Free, instant, used when the LLM is off or fails.
"""
from __future__ import annotations

import json
import re
from collections import OrderedDict

HINGLISH = {   # words customers use  ->  words the policy documents use
    "band": "down outage", "nahi chal": "not working outage", "net": "internet", "slow": "slow speed", "paisa wapas": "refund",
    "paise wapas": "refund", "paisa": "money refund", "wapas": "refund", "refund": "refund eligibility compensation",
    "bill": "invoice billing charge", "charge": "charge invoice billing", "extra": "excess charge billing tolerance",
    "plan badal": "plan change upgrade downgrade", "upgrade": "plan upgrade", "cancel": "cancel disconnect subscription",
    "manager": "escalation senior review", "legal": "escalation legal threat", "complaint": "escalation repeated complaint",
    "router": "router troubleshooting restart", "light": "led light router", "payment": "payment failed reflect",
    "late fee": "late fee overdue invoice", "engineer": "technician visit installation", "kab": "when timeline",
}


def rule_based_rewrite(question: str, n: int = 3) -> list[str]:
    low = question.lower()
    extra = []
    for key, expansion in HINGLISH.items():
        if key in low:
            extra.append(expansion)
    out = [question]
    if extra:
        out.append(" ".join(dict.fromkeys(" ".join(extra).split())))          # all expansions, duplicates removed
        out.append(re.sub(r"[^a-z0-9 ]+", " ", low) + " " + extra[0])
    return list(dict.fromkeys(q.strip() for q in out if q.strip()))[:n]


class QueryRewriter:
    def __init__(self, use_llm: bool = False, complete_fn=None, max_cache: int = 500) -> None:
        self.use_llm, self.complete_fn = use_llm, complete_fn
        self.cache: OrderedDict[str, list[str]] = OrderedDict()               # LRU: newest at the end
        self.max_cache, self.llm_calls = max_cache, 0

    def rewrite(self, question: str, n: int = 3) -> list[str]:
        key = f"{n}|{question.strip().lower()}"
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        variants = None
        if self.use_llm:
            try:
                if self.complete_fn is None:
                    from llm.provider import complete_json as self_fn
                    data = self_fn("rag", [
                        {"role": "system", "content": "You rewrite telecom customer-care questions into short search queries for a policy "
                                                      "knowledge base. Answer as JSON only."},
                        {"role": "user", "content": f'Question: "{question}"\nGive {n - 1} alternative search queries in English, using '
                                                    f'policy words (refund, eligibility, outage, invoice, escalation, SLA ...). '
                                                    f'JSON: {{"queries": ["...", "..."]}}'}])
                else:
                    data = self.complete_fn(question, n)
                self.llm_calls += 1
                alts = [q for q in data.get("queries", []) if isinstance(q, str) and q.strip()]
                variants = list(dict.fromkeys([question] + alts))[:n]
            except Exception:                                                 # noqa: BLE001 - never let rewriting break search
                variants = None
        if not variants:
            variants = rule_based_rewrite(question, n)
        self.cache[key] = variants
        while len(self.cache) > self.max_cache:
            self.cache.popitem(last=False)
        return variants

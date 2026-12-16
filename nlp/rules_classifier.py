"""Step 17 - A tiny keyword-based "model" that behaves like the DistilBERT pipelines.

Why it exists: so Steps 17-22 (agents) can be built and tested even if your trained models are not ready, or are broken.
It is a FALLBACK, not a replacement. Set NLP_BACKEND=models (default) to use your real DistilBERT models,
NLP_BACKEND=rules to use this one. It handles English, Hinglish and small typos (difflib fuzzy match).

It has the same call shape as a HuggingFace pipeline:  clf(list_of_texts, **ignored) -> [{"label": ..., "score": ...}, ...]
so NLPEngine can use it without any other change.
"""
from __future__ import annotations

import re
from difflib import get_close_matches

# intent -> {keyword: weight}. A keyword with a space is matched as a phrase, a single word is matched fuzzily (typos).
INTENT_WORDS: dict[str, dict[str, float]] = {
    "escalation": {"manager": 3, "senior": 3, "lawyer": 3, "legal": 3, "consumer court": 3, "court": 2, "sixth complaint": 3, "complaint kar chuka": 3,
                   "complained": 1.5, "complaint": 1, "escalate": 3, "supervisor": 3, "chhe baar": 3, "complaned": 1.5},
    "billing_dispute": {"overcharged": 3, "overcharge": 3, "bill": 1.5, "invoice": 1.5, "extra charge": 3, "extra": 1.5, "wrong bill": 3, "rupaye extra": 3, "bil": 1.5, "chrge": 1.5},
    "refund_request": {"refund": 4, "refnd": 4, "money back": 4, "compensation": 3, "paisa wapas": 4, "paise wapas": 4, "credit": 1.5, "mony back": 4, "my mony": 3, "reimburse": 3},
    "plan_change": {"upgrade": 3, "upgrde": 3, "downgrade": 3, "new plan": 3, "change my plan": 3, "plan mein": 1.5, "plan": 1, "mbps plan": 1.5},
    "cancel_service": {"cancel": 4, "disconnect": 2, "terminate": 3, "band karna": 3, "close my connection": 4},
    "payment_issue": {"payment failed": 4, "autopay": 3, "payment": 2, "upi": 2, "late fee": 3, "paid": 1},
    "slow_speed": {"slow": 4, "speed": 2, "buffering": 3, "lag": 2, "latency": 2},
    "technical_setup": {"setup": 3, "install": 3, "configure": 3, "wifi password": 3, "new router": 2, "router settings": 3},
    "network_outage": {"not working": 2.5, "no internet": 3, "internet down": 3, "band": 2.5, "down": 2, "dead": 2, "no signal": 3, "outage": 3,
                       "stopped working": 3, "workng": 2.5, "intenret": 1, "internet": 1, "connection": 1, "router light": 2},
}
PRIORITY = ["escalation", "billing_dispute", "refund_request", "plan_change", "cancel_service", "payment_issue",
            "network_outage", "slow_speed", "technical_setup", "general_inquiry"]
NEGATIVE = {"unacceptable", "garbage", "nobody", "angry", "worst", "terrible", "useless", "fed up", "demand", "lawyer", "legal", "overcharged",
            "cheated", "ridiculous", "sixth", "fix it now", "immediately", "!", "again and again", "complained", "complaint", "complaned",
            "baar", "nahi", "unacceptable!", "stil", "still", "wrong", "extra", "kal se", "band"}
POSITIVE = {"thanks", "thank you", "great", "love", "happy", "awesome", "good service", "shukriya"}


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def _hits(text: str, words: dict[str, float]) -> float:
    low, toks = text.lower(), _tokens(text)
    score = 0.0
    for kw, w in words.items():
        if " " in kw:
            if kw in low:
                score += w
        elif kw in toks or (len(kw) >= 5 and get_close_matches(kw, toks, n=1, cutoff=0.8)):
            score += w
    return score


def classify_intent(text: str) -> tuple[str, float]:
    scores = {i: _hits(text, w) for i, w in INTENT_WORDS.items()}
    best = max(scores.values())
    if best < 1.0:
        return "general_inquiry", 0.60
    winner = next(i for i in PRIORITY if scores.get(i, 0) == best)          # ties are decided by PRIORITY order
    second = sorted(scores.values())[-2]
    return winner, round(min(0.95, 0.6 + 0.1 * (best - second)), 2)


def classify_sentiment(text: str) -> tuple[str, float]:
    low = text.lower()
    neg = sum(1 for w in NEGATIVE if w in low) + low.count("!")
    pos = sum(1 for w in POSITIVE if w in low)
    if pos > neg:
        return "positive", 0.7
    if neg >= 2:
        return "negative", 0.7
    return "neutral", 0.6


class RulesPipeline:
    def __init__(self, kind: str) -> None:
        self.fn = classify_intent if kind == "intent" else classify_sentiment

    def __call__(self, texts, **_ignored):
        return [{"label": lab, "score": sc} for lab, sc in (self.fn(t) for t in texts)]

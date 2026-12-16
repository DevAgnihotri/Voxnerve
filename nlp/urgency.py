"""Step 12 - Urgency rule engine. Pure rules, no model, fully explainable.

urgency score = sum of the signals that fire (each has a weight in data/nlp/urgency_rules.json), capped at 1.0.
Then two cut-offs from .env decide the level:   score >= URGENCY_HIGH_SCORE -> high,  >= URGENCY_MEDIUM_SCORE -> medium,  else low.
Every signal that fired is returned, so an agent (or you) can always see WHY a ticket was called urgent.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = ROOT / "data" / "nlp" / "urgency_rules.json"
WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "do": 2, "teen": 3, "char": 4, "paanch": 5, "chhe": 6, "saat": 7}
RE_TIMES = re.compile(r"\b(\d+|one|two|three|four|five|six|seven|do|teen|char|paanch|chhe|saat)\s*(?:times|time|baar|bar|separate times)\b", re.I)


def _contains(low: str, words: list[str]) -> list[str]:
    # whole-word match, longest phrases first so 'legal action' is reported instead of just 'legal'
    hits = []
    for w in sorted(words, key=len, reverse=True):
        if re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", low) and not any(w in h for h in hits):
            hits.append(w)
    return hits


def repeat_count(text: str, rules: dict) -> int:
    """How many times does the customer say this problem happened? ('third time', '5 baar', 'sixth complaint') -> 3, 5, 6."""
    low, best = text.lower(), 1
    for m in RE_TIMES.finditer(low):
        raw = m.group(1)
        best = max(best, int(raw) if raw.isdigit() else WORD_NUM[raw])
    for word, n in rules["repeat_words"].items():
        if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", low):
            best = max(best, n)
    return best


class UrgencyEngine:
    def __init__(self, high: float, medium: float, rules_path: Path | None = None) -> None:
        self.rules = json.loads((rules_path or RULES_PATH).read_text(encoding="utf-8"))
        self.high, self.medium = high, medium

    def score(self, text: str, intent: str, sentiment: str, extra_repeats: int = 0) -> dict:
        """extra_repeats: tickets the customer already filed (from the DB, added in later steps)."""
        w, low, signals, total = self.rules["weights"], text.lower(), [], 0.0

        def add(name: str, value: float, why: str) -> None:
            nonlocal total
            total += value
            signals.append(f"{name} ({value:+.2f}): {why}")

        add_sent = {"negative": "negative_sentiment", "neutral": "neutral_sentiment", "positive": "positive_sentiment"}[sentiment]
        add(add_sent, w[add_sent], f"sentiment is {sentiment}")
        if f"intent_{intent}" in w:
            add(f"intent_{intent}", w[f"intent_{intent}"], f"intent is {intent}")
        for key, label in (("escalation_keywords", "escalation_keyword"), ("outage_keywords", "outage_keyword"),
                           ("money_or_legal_keywords", "money_or_legal_keyword"),
                           ("business_context_keywords", "business_context")):
            hits = _contains(low, self.rules[key])
            if hits:
                add(label, w[label], "found " + ", ".join(repr(h) for h in hits[:3]))
        reps = max(repeat_count(text, self.rules), 1 + extra_repeats)
        if reps > 1:
            value = min(w["repeat_count_each"] * (reps - 1), w["repeat_count_max"])
            add("repeat_count", value, f"problem repeated about {reps} times")
        letters = [c for c in text if c.isalpha()]
        if text.count("!") >= 2 or (len(letters) > 12 and sum(c.isupper() for c in letters) / len(letters) > 0.6):
            add("shouting", w["shouting"], "many '!' or ALL CAPS")
        total = max(0.0, min(1.0, total))
        level = "high" if total >= self.high else "medium" if total >= self.medium else "low"
        return {"level": level, "score": round(total, 3), "signals": signals, "repeat_count": reps}

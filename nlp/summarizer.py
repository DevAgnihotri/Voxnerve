"""Step 13 - Summarise a long complaint or chat in 1-3 sentences.

Two methods:
  llm        : ask the small, cheap "understanding" model (through llm/provider.py, so rate limit + cache + fallback apply).
  extractive : no LLM at all. Score every sentence, keep the best few, put them back in the original order.
               Always available (no key, no internet), and used automatically if the LLM fails.

Extractive scoring (a small DSA exercise):  score(sentence) = average word frequency of its useful words
                                                            + bonus for numbers / ids (facts) + bonus for being first or last.
heapq.nlargest picks the best k sentences in O(n log k).
"""
from __future__ import annotations

import heapq
import re
from collections import Counter

STOP = set("a an the is are was were be been i me my we our you your it its this that and or but so to of in on at for with from "
           "as by have has had do does did not no can could would should will please kindly hi hello sir team dear thanks thank "
           "hai hain ka ki ke ko se me mein par aur hoon hu tha thi the toh to bhi".split())
SHORT_LIMIT = 160          # shorter than this: nothing to summarise


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [p.strip() for p in parts if len(p.strip()) > 2]


def extractive_summary(text: str, max_sentences: int = 2) -> str:
    sents = split_sentences(text)
    if len(sents) <= max_sentences:
        return " ".join(sents)
    words = [w for s in sents for w in re.findall(r"[a-zA-Z]+", s.lower()) if w not in STOP and len(w) > 2]
    freq = Counter(words)
    top = max(freq.values()) if freq else 1
    scored = []
    for i, s in enumerate(sents):
        ws = [w for w in re.findall(r"[a-zA-Z]+", s.lower()) if w not in STOP and len(w) > 2]
        score = sum(freq[w] / top for w in ws) / (len(ws) ** 0.5 or 1)
        if re.search(r"\d", s):
            score += 0.3                                           # numbers and ids = facts
        if i in (0, len(sents) - 1):
            score += 0.2                                           # first sentence states the problem, last states the ask
        scored.append((score, -i, s))
    best = heapq.nlargest(max_sentences, scored)                   # best k sentences, O(n log k)
    return " ".join(s for _, _, s in sorted(best, key=lambda t: -t[1]))   # back in the original order


def summarize(text: str, max_sentences: int = 2, use_llm: bool = True, complete_fn=None) -> dict:
    """Returns {"summary", "method", "chars_in", "chars_out"}. complete_fn is only for tests (a fake LLM)."""
    text = text.strip()
    base = {"chars_in": len(text)}
    if len(text) <= SHORT_LIMIT:
        return {**base, "summary": text, "method": "as_is", "chars_out": len(text)}
    if use_llm:
        try:
            if complete_fn is None:
                from llm.provider import complete as complete_fn
            res = complete_fn("understanding", [
                {"role": "system", "content": "You summarise telecom customer complaints. Reply with plain text only."},
                {"role": "user", "content": f"Summarise this complaint in at most {max_sentences} short sentences. Keep numbers, "
                                            f"dates and ids exactly. Do not add anything.\n\n{text}"}])
            out = res.text.strip()
            if out:
                return {**base, "summary": out, "method": "llm", "chars_out": len(out)}
        except Exception:                                          # noqa: BLE001 - any LLM problem -> fall back quietly
            pass
    out = extractive_summary(text, max_sentences)
    return {**base, "summary": out, "method": "extractive", "chars_out": len(out)}


def summarize_conversation(turns: list[dict], **kw) -> dict:
    """turns = [{"role": "customer", "text": "..."}, ...]. Only the customer's words are summarised."""
    return summarize(" ".join(t["text"] for t in turns if t.get("role") in ("customer", "user")), **kw)

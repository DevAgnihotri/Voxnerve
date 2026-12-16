"""Step 14 - Keyword search (BM25) with our own INVERTED INDEX.

Inverted index = a dictionary  word -> list of (chunk number, how many times the word appears there).
To answer a query we only touch the lists of the query's words, never all chunks. That is why search engines are fast.

BM25 score of a chunk for a query = sum over query words of
      IDF(word) * tf * (k1 + 1) / (tf + k1 * (1 - b + b * chunk_length / average_length))
IDF = rare words count more ("BASIC-30" is worth more than "the"); the length part stops long chunks winning just by size.
Top-k is picked with heapq.nlargest. The finished index is pickled to disk and loaded at startup.
"""
from __future__ import annotations

import heapq
import math
import pickle
import re
from collections import Counter, defaultdict
from pathlib import Path

STOP = set("a an the is are was were be been am i me my we our you your it its this that these those and or but so to of in on at "
           "for with from as by if then than do does did can could should would will shall may what when where which who whom how why "
           "there here not no yes any all some very also into out up down over under about after before between per".split())


def stem(word: str) -> str:
    """Very light stemmer: refunds/refunded/refunding -> refund. Good enough, and it is only a few lines."""
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def tokenize(text: str) -> list[str]:
    """Lowercase words and numbers. A hyphenated token such as BASIC-30 or REF-004 is kept whole AND split into parts,
    and snake_case keys (claim_window_days) are kept whole AND split, so both ways of asking find them."""
    out = []
    for tok in re.findall(r"[a-z0-9]+(?:[-_][a-z0-9]+)*", text.lower()):
        parts = re.split(r"[-_]", tok)
        if len(parts) > 1:
            out.append(tok)
        out.extend(stem(p) for p in parts if p and p not in STOP)
    return out


class BM25Index:
    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self.doc_len: list[int] = []
        self.idf: dict[str, float] = {}
        self.avgdl = 0.0
        self.categories: list[str] = []

    def build(self, texts: list[str], categories: list[str] | None = None) -> "BM25Index":
        self.categories = categories or [""] * len(texts)
        for doc_id, text in enumerate(texts):
            toks = tokenize(text)
            self.doc_len.append(len(toks))
            for term, tf in Counter(toks).items():
                self.postings[term].append((doc_id, tf))
        n = len(texts)
        self.avgdl = sum(self.doc_len) / max(n, 1)
        self.idf = {t: math.log(1 + (n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self.postings.items()}
        return self

    def search(self, query: str, k: int = 10, category: str | None = None) -> list[tuple[int, float]]:
        """-> [(chunk_id, score)] best first. Only chunks that contain at least one query word are ever looked at."""
        scores: dict[int, float] = defaultdict(float)
        for term in set(tokenize(query)):
            idf = self.idf.get(term)
            if idf is None:
                continue
            for doc_id, tf in self.postings[term]:
                if category and self.categories[doc_id] != category:
                    continue
                norm = tf + self.k1 * (1 - self.b + self.b * self.doc_len[doc_id] / self.avgdl)
                scores[doc_id] += idf * tf * (self.k1 + 1) / norm
        return heapq.nlargest(k, scores.items(), key=lambda kv: kv[1])

    def save(self, path: Path, extra: dict | None = None) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as f:
            pickle.dump({"index": self, "extra": extra or {}}, f)

    @staticmethod
    def load(path: Path) -> tuple["BM25Index", dict]:
        with Path(path).open("rb") as f:
            blob = pickle.load(f)               # our own file, written by build_bm25_index.py (never load pickles from strangers)
        return blob["index"], blob["extra"]

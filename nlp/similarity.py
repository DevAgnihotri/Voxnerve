"""Step 13 - Duplicate complaint detection.

The problem: C1047 complains "internet still not working since yesterday", but a ticket for the same problem is already open.
We should MERGE, not open a second ticket.

How it works (fast, because the search space shrinks before any maths happens):
  1. PREFILTER with dictionaries:  same customer + same category + still open + inside the time window. Usually 0-3 tickets.
  2. COSINE:  all ticket vectors are stored as one normalised matrix E. Vectors are unit length, so cosine = dot product, and
     E[candidates] @ q gives every similarity in ONE matrix multiplication.
  3. TWO THRESHOLDS: a small bar (same customer, same category, open ticket: already very likely a duplicate) and a high bar
     (different customers; only used for "many people report the same thing" clusters).
     A ticket that passes the prefilter but scores under the small bar is still reported, as confidence="possible".
     (Same person, same kind of problem, still open: a human or agent should look, even if the wording is very different.)
  4. UNION-FIND (Disjoint Set) groups tickets into clusters: if A~B and B~C then A, B, C are one group.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np

FMT = "%Y-%m-%d %H:%M:%S"
OPEN_STATES = {"open", "in_progress"}


def clean_for_embedding(text: str) -> str:
    """Remove ids so 'Customer ID C1047' does not make two different messages look alike (or alike by accident)."""
    text = re.sub(r"\b(?:customer\s*id|cust\s*id|ticket\s*id)\b\s*:?", " ", text, flags=re.I)
    text = re.sub(r"\b[CT]\d{4,7}\b", " ", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


class UnionFind:
    """Disjoint Set. find() uses path compression, union() joins the smaller tree under the bigger one: almost O(1) each."""

    def __init__(self, n: int) -> None:
        self.parent, self.size = list(range(n)), [1] * n

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]       # path compression (skip a level on the way up)
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.size[ra] < self.size[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        self.size[ra] += self.size[rb]


class DuplicateIndex:
    def __init__(self, tickets: list[dict], embedder, same_customer_threshold: float, cross_customer_threshold: float) -> None:
        """tickets: dicts with ticket_id, customer_id, category, description, status, created_at (and optionally city)."""
        self.tickets = tickets
        self.t_same, self.t_cross = same_customer_threshold, cross_customer_threshold
        self.embedder = embedder
        self.E = embedder.encode([clean_for_embedding(t["description"]) for t in tickets])     # (n x 384) unit vectors
        self.created = [datetime.strptime(t["created_at"], FMT) for t in tickets]
        # dictionary indexes = the cheap prefilter
        self.by_customer: dict[str, list[int]] = defaultdict(list)
        self.by_category: dict[str, list[int]] = defaultdict(list)
        for i, t in enumerate(tickets):
            self.by_customer[t["customer_id"]].append(i)
            self.by_category[t["category"]].append(i)

    def _in_window(self, i: int, now: datetime, days: int) -> bool:
        return now - timedelta(days=days) <= self.created[i] <= now

    def find_duplicates(self, text: str, customer_id: str, category: str, now: datetime, window_days: int) -> list[dict]:
        """Open tickets of the SAME customer and category inside the window. Best match first. Each has confidence high/possible."""
        cand = [i for i in self.by_customer.get(customer_id, [])
                if self.tickets[i]["category"] == category and self.tickets[i]["status"] in OPEN_STATES
                and self._in_window(i, now, window_days)]
        if not cand:
            return []
        q = self.embedder.encode([clean_for_embedding(text)])[0]
        sims = self.E[cand] @ q                                  # ONE matrix-vector product = all cosines
        hits = [{"ticket_id": self.tickets[i]["ticket_id"], "cosine": round(float(s), 3),
                 "confidence": "high" if s >= self.t_same else "possible",
                 "created_at": self.tickets[i]["created_at"], "status": self.tickets[i]["status"],
                 "description": self.tickets[i]["description"]} for i, s in zip(cand, sims)]
        return sorted(hits, key=lambda h: -h["cosine"])

    def clusters(self, category: str, now: datetime, window_days: int, group_key: str = "city", min_size: int = 2) -> list[dict]:
        """Groups of tickets reporting the same thing. Tickets are only compared inside the same group_key (e.g. same city),
        because the same complaint from one city is a likely AREA problem, while the same words from far away are just coincidence."""
        idx = [i for i in self.by_category.get(category, [])
               if self.tickets[i]["status"] in OPEN_STATES and self._in_window(i, now, window_days)]
        groups: dict[str, list[int]] = defaultdict(list)
        for i in idx:
            groups[str(self.tickets[i].get(group_key, ""))].append(i)
        out = []
        for key, members in groups.items():
            if len(members) < min_size:
                continue
            S = self.E[members] @ self.E[members].T                  # all pairs at once
            uf = UnionFind(len(members))
            for a in range(len(members)):
                for b in range(a + 1, len(members)):
                    same = self.tickets[members[a]]["customer_id"] == self.tickets[members[b]]["customer_id"]
                    if S[a, b] >= (self.t_same if same else self.t_cross):
                        uf.union(a, b)
            roots = defaultdict(list)
            for a in range(len(members)):
                roots[uf.find(a)].append(members[a])
            for r in roots.values():
                if len(r) >= min_size:
                    out.append({group_key: key, "size": len(r), "tickets": [self.tickets[i]["ticket_id"] for i in r],
                                "customers": sorted({self.tickets[i]["customer_id"] for i in r}),
                                "sample": self.tickets[r[0]]["description"]})
        return sorted(out, key=lambda c: -c["size"])

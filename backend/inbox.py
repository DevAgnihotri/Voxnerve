"""Step 23 - INBOX ordering with a PRIORITY QUEUE (heap).
Each open item has a base priority (urgency + segment + repeats, from the Supervisor) and AGES: +1 point per 10 minutes of waiting,
so an old low-priority ticket slowly climbs and is never starved. heapq is a min-heap, so we store the NEGATIVE priority.
Building the heap is O(n), taking the top k is O(k log n): the dashboard only needs the top of the list.
"""
from __future__ import annotations

import heapq
from datetime import datetime

FMT = "%Y-%m-%d %H:%M:%S"
FINAL = {"auto_resolved", "executed", "rejected"}


def effective_priority(item: dict, now: datetime) -> float:
    waited_min = max((now - datetime.strptime(item["created_at"], FMT)).total_seconds() / 60, 0)
    return item["priority"] + waited_min / 10


def top_k(items: list[dict], now: datetime, k: int = 50, include_final: bool = True) -> list[dict]:
    heap = []
    for i, it in enumerate(items):
        if not include_final and it["status"] in FINAL:
            continue
        # tuple = (-priority, tie-breaker, item). Items still waiting for a human come before finished ones.
        pending_first = 0 if it["status"] not in FINAL else 1
        heap.append((pending_first, -effective_priority(it, now), i, it))
    heapq.heapify(heap)
    return [{**heapq.heappop(heap)[3]} for _ in range(min(k, len(heap)))]

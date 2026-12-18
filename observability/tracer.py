"""Step 23 - TRACING.  Every run already records one event per agent (agents/graph.py: t0, t1, summary).
Here we turn them into a SPAN TREE and attach the LLM calls that happened inside each agent's time window:

    run
     |- understanding        16 ms
     |- supervisor            0 ms
     |- investigation        29 ms
     |- resolution          812 ms
     |    `- llm  resolution  gemini-3.8-flash  420 in / 60 out tokens
     |- evaluator           640 ms
     |    `- llm  evaluator   llama-3.3-70b-versatile ...
     `- approval ...

A RingBuffer keeps only the last N run traces in memory (fixed size, oldest dropped automatically).
Limit (honest): LLM calls are matched to a run by TIME WINDOW (llm.provider.CALL_LOG has timestamps and roles). If two runs overlap
in time, their calls could be mixed up. The API runs one graph at a time, so this does not happen in this project.
"""
from __future__ import annotations

from collections import deque

ROLE_FOR_AGENT = {"understanding": "understanding", "supervisor": "supervisor", "investigation": "investigation", "resolution": "resolution", "evaluator": "evaluator"}


def build_span_tree(trace: list[dict], llm_calls: list[dict]) -> dict:
    if not trace:
        return {"name": "run", "ms": 0, "children": []}
    t0, t1 = min(e["t0"] for e in trace), max(e["t1"] for e in trace)
    children = []
    for e in trace:
        kids = [{"name": f"llm {c['role']}", "model": c["model"], "cached": c["cached"], "ms": round(c["latency_s"] * 1000, 1),
                 "tokens_in": c["prompt_tokens"], "tokens_out": c["completion_tokens"]}
                for c in llm_calls if c["role"] == ROLE_FOR_AGENT.get(e["agent"]) and e["t0"] - 0.05 <= c["ts"] <= e["t1"] + 0.05]
        children.append({"name": e["agent"], "summary": e["summary"], "ms": e["ms"], "children": kids})
    return {"name": "run", "ms": round((t1 - t0) * 1000, 1), "children": children}


def calls_in_window(call_log, t0: float, t1: float) -> list[dict]:
    return [c for c in list(call_log) if t0 - 0.05 <= c["ts"] <= t1 + 0.05]


class RingBuffer:
    """Fixed-size buffer: appending when full silently drops the oldest item (deque with maxlen)."""

    def __init__(self, size: int) -> None:
        self._d: deque = deque(maxlen=size)

    def add(self, item: dict) -> None:
        self._d.append(item)

    def latest(self, n: int = 10) -> list[dict]:
        return list(self._d)[-n:][::-1]

    def __len__(self) -> int:
        return len(self._d)

"""Step 23 - COST TRACKER.  Tokens, latency, calls per agent role for one run, from the LLM call log.
Price per million tokens comes from data/agents/pricing.json (0.0 = free tier). Cached calls cost nothing and are counted separately.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

PRICING = json.loads((Path(__file__).resolve().parent.parent / "data/agents/pricing.json").read_text(encoding="utf-8"))


def _price(model: str) -> dict:
    provider = model.split("/")[0] if "/" in model else model
    return PRICING["providers"].get(provider, PRICING["default"])


def summarize_calls(calls: list[dict]) -> dict:
    per = defaultdict(lambda: {"calls": 0, "cached": 0, "tokens_in": 0, "tokens_out": 0, "latency_s": 0.0, "models": set()})
    usd = 0.0
    for c in calls:
        p = per[c["role"]]
        p["calls"] += 1
        p["cached"] += 1 if c["cached"] else 0
        p["tokens_in"] += c["prompt_tokens"]; p["tokens_out"] += c["completion_tokens"]; p["latency_s"] += c["latency_s"]
        p["models"].add(c["model"])
        pr = _price(c["model"])
        usd += (c["prompt_tokens"] * pr["input_per_million"] + c["completion_tokens"] * pr["output_per_million"]) / 1_000_000
    per_role = {r: {**v, "models": sorted(v["models"]), "latency_s": round(v["latency_s"], 2)} for r, v in per.items()}
    tot_in = sum(v["tokens_in"] for v in per_role.values()); tot_out = sum(v["tokens_out"] for v in per_role.values())
    return {"llm_calls": len(calls), "cached_calls": sum(v["cached"] for v in per_role.values()), "tokens_in": tot_in, "tokens_out": tot_out,
            "tokens_total": tot_in + tot_out, "latency_s": round(sum(v["latency_s"] for v in per_role.values()), 2),
            "cost_usd": round(usd, 6), "per_role": per_role}


def one_line(s: dict) -> str:
    return (f"{s['llm_calls']} LLM calls ({s['cached_calls']} from cache), {s['tokens_total']:,} tokens "
            f"({s['tokens_in']:,} in / {s['tokens_out']:,} out), {s['latency_s']} s of model time, cost ${s['cost_usd']:.4f}")

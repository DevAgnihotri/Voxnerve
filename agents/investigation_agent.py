"""Step 18 - INVESTIGATION AGENT.   "What are the FACTS, and which RULES apply?"   No opinions, no decisions here.

It runs two kinds of lookups AT THE SAME TIME (asyncio):
    DB branch : customer + plan, outages in the claim window, ticket history, invoices, city outages   (5 reads, one after another inside the branch)
    RAG branch: knowledge-base rules for this intent (hybrid search + rerank, 1-3 questions)
Why parallel: the slowest branch decides the total time, not the sum. (Real gain depends on how slow the RAG branch is on your PC.)

Output = one EVIDENCE bundle with fixed fields. Every fact carries a `source` id such as db:outages:OUT034 or kb:REF-003,
so the Resolution agent can cite it and the Evaluator can check it. Missing data is listed under `gaps`, never invented.
Implementation note: the agent calls the tool classes in the same process (same code and same audit log as the MCP server).
The stdio MCP server from Step 15 is for outside clients (Claude Desktop, an IDE...), and costs a process hop per call.
"""
from __future__ import annotations

import asyncio
import json
import statistics
import time
from datetime import timedelta
from pathlib import Path

from mcp_servers.customer_db_server import CustomerDB
from settings import get_settings

QUERIES = json.loads((Path(__file__).resolve().parent.parent / "data/agents/investigation_queries.json").read_text(encoding="utf-8"))
CALLER = "investigation_agent"


class InvestigationAgent:
    def __init__(self, db: CustomerDB | None = None, retriever=None) -> None:
        self.s = get_settings()
        self.db = db or CustomerDB()
        self._retriever = retriever
        self.thr = self.s.thresholds()["values"]

    @property
    def retriever(self):
        if self._retriever is None:
            from rag.hybrid_retriever import HybridRetriever
            self._retriever = HybridRetriever()
        return self._retriever

    # ---------------- DB branch ----------------
    def _db_branch(self, cid: str) -> dict:
        t0 = time.perf_counter()
        out, gaps = {}, []
        calls = {
            "customer": lambda: self.db.get_customer(cid, caller=CALLER),
            "outages": lambda: self.db.count_recent_outages(cid, window_days=self.thr["window_days"], caller=CALLER),
            "tickets": lambda: self.db.get_ticket_history(cid, days=90, limit=100, caller=CALLER),
            "invoices": lambda: self.db.get_invoices(cid, limit=12, caller=CALLER),
        }
        for name, fn in calls.items():
            res = fn()
            if res["ok"]:
                out[name] = res["data"]
            else:
                gaps.append(f"{name}: {res['error']['code']}")
        if "customer" in out:                                           # city outages need the customer's city
            now = self.s.now()
            frm = (now.replace(hour=0, minute=0, second=0) - timedelta(days=self.thr["claim_window_days"])).strftime("%Y-%m-%d")
            res = self.db.get_outages(out["customer"]["city"], frm, now.strftime("%Y-%m-%d"), caller=CALLER)
            if res["ok"]:
                out["city_outages"] = res["data"]
            else:
                gaps.append(f"city_outages: {res['error']['code']}")
        return {"data": out, "gaps": gaps, "ms": round((time.perf_counter() - t0) * 1000, 1)}

    # ---------------- RAG branch ----------------
    def _rag_branch(self, intent: str, message: str) -> dict:
        t0 = time.perf_counter()
        rules, seen, gaps = [], set(), []
        for item in QUERIES.get(intent) or QUERIES["general_inquiry"]:
            q = item["q"].replace("{message}", message)
            try:
                res = self.retriever.search(q, category=item["category"], rewrite=True, rerank=True)
            except Exception as exc:                                    # noqa: BLE001 - no rules is bad, but we report it, not crash
                gaps.append(f"rag: {type(exc).__name__}: {exc}")
                continue
            for h in res["final"]:
                if h.chunk_id not in seen:
                    seen.add(h.chunk_id)
                    rules.append({"rule_ids": h.rule_ids, "title": h.title, "text": h.text, "doc_id": h.doc_id,
                                  "score": round(float(h.score), 3), "source": "kb:" + "+".join(h.rule_ids)})
        return {"data": rules, "gaps": gaps, "ms": round((time.perf_counter() - t0) * 1000, 1)}

    # ---------------- put it together ----------------
    async def arun(self, analysis: dict, parallel: bool = True, mode: str = "full") -> dict:
        cid, intent, msg = analysis.get("customer_id"), analysis.get("intent", "general_inquiry"), analysis.get("text", "")
        t0 = time.perf_counter()
        if mode == "rag_only" or not cid:                       # FAQ route: the knowledge base is enough
            db_res = {"data": {}, "gaps": [] if mode == "rag_only" else ["no customer id"], "ms": 0.0}
            rag_res = await asyncio.to_thread(self._rag_branch, intent, msg)
        elif parallel:
            db_res, rag_res = await asyncio.gather(asyncio.to_thread(self._db_branch, cid), asyncio.to_thread(self._rag_branch, intent, msg))
        else:
            db_res = self._db_branch(cid)
            rag_res = self._rag_branch(intent, msg)
        total = round((time.perf_counter() - t0) * 1000, 1)
        return self._bundle(cid, db_res, rag_res, total, parallel)

    def run(self, analysis: dict, parallel: bool = True, mode: str = "full") -> dict:
        return asyncio.run(self.arun(analysis, parallel, mode))

    def _bundle(self, cid, db_res, rag_res, total_ms, parallel) -> dict:
        d = db_res["data"]
        facts: list[dict] = []

        def add(text: str, source: str) -> None:
            facts.append({"fact": text, "source": source})

        cust = d.get("customer")
        if cust:
            add(f"{cust['name']} | {cust['city']} | segment {cust['segment']} | plan {cust['plan_name']} (Rs {cust['monthly_price']}, "
                f"SLA {cust['sla_hours']} h, refund_eligible={cust['refund_eligible']}) | subscription {cust['subscription_status']}", f"db:customers:{cid}")
        out = d.get("outages")
        if out:
            ids = out["outage_ids_in_densest_window"]
            add(f"{out['max_outages_in_window']} qualifying outage(s) in the best {out['window_days']}-day window: {', '.join(ids) or 'none'} "
                f"({out['qualifying_outages_in_claim_window']} in the last {out['claim_window_days']} days)", "db:outages:" + ",".join(ids) if ids else f"db:outages:{cid}")
        tk = d.get("tickets")
        recent = open_t = []
        if tk:
            recent = [t for t in tk["tickets"] if t["created_at"] >= (self.s.now() - timedelta(days=self.thr["escalation_window_days"])).strftime("%Y-%m-%d %H:%M:%S")]
            open_t = [t for t in tk["tickets"] if t["status"] in ("open", "in_progress")]
            add(f"{len(recent)} ticket(s) in the last {self.thr['escalation_window_days']} days, {len(open_t)} still open",
                "db:tickets:" + ",".join(t["ticket_id"] for t in recent[:5]) if recent else f"db:tickets:{cid}")
        inv = d.get("invoices")
        if inv:
            add(f"{inv['overdue_count']} overdue invoice(s); latest invoice {inv['invoices'][0]['invoice_id']} Rs {inv['invoices'][0]['amount']} ({inv['invoices'][0]['status']})"
                if inv["invoices"] else "no invoices", f"db:invoices:{cid}")
        for r in rag_res["data"]:
            add(f"{r['title']}", r["source"])
        gaps = db_res["gaps"] + rag_res["gaps"]
        return {
            "customer_id": cid, "customer": cust, "outages": out,
            "tickets": {"last_30d": len(recent), "open": [t["ticket_id"] for t in open_t], "all_90d": tk["tickets"] if tk else []},
            "invoices": inv, "city_outages": d.get("city_outages"),
            "rules": rag_res["data"], "rule_ids": sorted({rid for r in rag_res["data"] for rid in r["rule_ids"]}),
            "facts": facts, "gaps": gaps, "complete": not gaps and (bool(cust) or not db_res["ms"]) and bool(rag_res["data"]),
            "timing": {"mode": "parallel" if parallel else "sequential", "total_ms": total_ms, "db_ms": db_res["ms"], "rag_ms": rag_res["ms"]},
        }

    def compare_modes(self, analysis: dict, repeats: int = 3) -> dict:
        """Honest timing: warm up once, then take the median of `repeats` runs for each mode."""
        self.run(analysis, True)
        res = {}
        for mode in (True, False):
            res["parallel" if mode else "sequential"] = statistics.median(self.run(analysis, mode)["timing"]["total_ms"] for _ in range(repeats))
        return res

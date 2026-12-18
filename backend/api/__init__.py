"""Step 23 - FastAPI.   Start:  uvicorn backend.api:app --reload --port 8000      Docs (try it in the browser):  http://localhost:8000/docs

 POST /tickets/submit                  start a run (background). Same request_id twice = same run (idempotent).
 GET  /runs/{run_id}                   status + trace + span tree + cost
 GET  /inbox                           runs ordered by priority (heap), pending approvals first
 GET  /approvals?status=pending        approval list
 POST /approvals/{approval_id}/decision   approve / reject (human). Senior rule is enforced here.
 GET  /analytics/summary               numbers for the dashboard
 GET  /health

One graph run at a time (a lock). This is a local single-user app; a real deployment would put a queue and workers here.
"""
from __future__ import annotations

import threading
import time
import uuid
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from agents.graph import VoxGraph, build_agents
from backend import approvals as appr
from backend import inbox
from backend.db.session import db_path as default_db_path
from backend.schemas import DecisionRequest, SubmitRequest
from llm import provider
from memory.memory import Memory
from mcp_servers.common import open_db
from observability.cost import one_line, summarize_calls
from observability.tracer import RingBuffer, build_span_tree, calls_in_window
from settings import get_settings

FINAL_STATES = {"auto_resolved", "executed", "rejected", "handed_to_human"}


class Service:
    """Everything the endpoints share. Created once at start-up."""

    def __init__(self, db_path=None, checkpoint_path=None, outbox_dir=None, use_llm: bool = True, agents=None) -> None:
        self.s = get_settings()
        self.db_path = db_path or default_db_path()
        self.agents = agents or build_agents(use_llm=use_llm, db_path=self.db_path, outbox_dir=outbox_dir)
        self.memory = Memory(self.agents.understanding.db, db_path=self.db_path)
        self.agents.memory = self.memory
        self.vg = VoxGraph(self.agents, checkpoint_path=checkpoint_path, db_path=self.db_path)
        self.lock = threading.Lock()                           # one graph run at a time
        self.inflight: set[str] = set()
        self.ring = RingBuffer(self.s.trace_ring_size)
        self.errors: dict[str, str] = {}

    # ---- run helpers ----
    def summary(self, st: dict) -> dict:
        an, d, v, plan = st.get("analysis") or {}, st.get("draft") or {}, st.get("verdict") or {}, st.get("plan") or {}
        tr = st.get("trace") or []
        return {"run_id": st["run_id"], "customer_id": st.get("customer_id"), "message": st.get("raw_message", ""), "intent": an.get("intent"), "sentiment": an.get("sentiment"),
                "urgency": an.get("urgency"), "route": plan.get("route"), "priority": plan.get("priority", 0), "decision": d.get("decision"), "amount_inr": d.get("amount_inr"),
                "needs_human": d.get("needs_human"), "evaluator": v.get("verdict"), "evaluator_score": v.get("score"), "status": st.get("status", "running"),
                "ticket_id": st.get("ticket_id"), "approval_id": st.get("approval_id"), "refund_id": st.get("refund_id"), "paused": st.get("paused", False),
                "loops": st.get("loop_count", 0), "created_at": self.s.now().strftime("%Y-%m-%d %H:%M:%S") if not tr else self._created(st),
                "ms_total": round(sum(e["ms"] for e in tr), 1)}

    def _created(self, st: dict) -> str:
        conn = open_db(read_only=True, path=self.db_path)
        try:
            r = conn.execute("SELECT started_at FROM agent_runs WHERE run_id = ?", [st["run_id"]]).fetchone()
            return r[0] if r else self.s.now().strftime("%Y-%m-%d %H:%M:%S")
        finally:
            conn.close()

    def detail(self, run_id: str) -> dict:
        st = self.vg.state(run_id)
        if not st.get("run_id"):
            raise KeyError(run_id)
        tr = st.get("trace") or []
        calls = calls_in_window(provider.CALL_LOG, min(e["t0"] for e in tr), max(e["t1"] for e in tr)) if tr else []
        cost = summarize_calls(calls)
        ev = st.get("evidence") or {}
        return {**self.summary(st), "analysis": st.get("analysis"), "plan": st.get("plan"), "draft": st.get("draft"), "verdict": st.get("verdict"),
                "evidence": {"facts": ev.get("facts", []), "rule_ids": ev.get("rule_ids", []), "gaps": ev.get("gaps", []), "timing": ev.get("timing")},
                "execution": st.get("execution"), "trace": tr, "spans": build_span_tree(tr, calls), "cost": cost, "cost_line": one_line(cost)}

    def start(self, req: SubmitRequest, run_id: str) -> None:
        try:
            with self.lock:
                if req.session_id:
                    self.memory.conversation.add(req.session_id, "customer", req.message)
                st = self.vg.run(req.message, req.customer_id, run_id=run_id)
                if req.session_id and st.get("draft"):
                    self.memory.conversation.add(req.session_id, "agent", st["draft"]["customer_reply"])
            self.ring.add({"run_id": run_id, **self.summary(st)})
        except Exception as exc:                                # noqa: BLE001 - a crashed run must be visible, not silent
            self.errors[run_id] = f"{type(exc).__name__}: {exc}"
        finally:
            self.inflight.discard(run_id)

    def all_summaries(self) -> list[dict]:
        conn = open_db(read_only=True, path=self.db_path)
        try:
            ids = [r[0] for r in conn.execute("SELECT run_id FROM agent_runs WHERE run_id NOT LIKE 'manual-%' ORDER BY started_at")]
        finally:
            conn.close()
        out = []
        for rid in ids:
            st = self.vg.state(rid)
            if st.get("run_id"):
                out.append(self.summary(st))
        return out


def create_app(service: Service | None = None) -> FastAPI:
    svc_holder: dict = {"svc": service}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if svc_holder["svc"] is None:
            svc_holder["svc"] = Service()
        yield
        svc_holder["svc"].vg.close()

    app = FastAPI(title="VoxNerve API", version="1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in get_settings().api_cors_origins.split(",") if o.strip()],
                       allow_methods=["*"], allow_headers=["*"])
    S = lambda: svc_holder["svc"]                              # noqa: E731

    @app.get("/health")
    def health():
        return {"ok": True, "now": S().s.now().strftime("%Y-%m-%d %H:%M:%S"), "nlp_backend": S().s.nlp_backend}

    @app.post("/tickets/submit", status_code=202)
    def submit(req: SubmitRequest, background: BackgroundTasks):
        svc = S()
        run_id = req.request_id or "run-" + uuid.uuid4().hex[:10]
        known = svc.vg.state(run_id).get("run_id")
        if run_id in svc.inflight or known:                    # double submit: return the existing run, start nothing
            return {"run_id": run_id, "status": "already_submitted"}
        svc.inflight.add(run_id)
        background.add_task(svc.start, req, run_id)
        return {"run_id": run_id, "status": "running"}

    @app.get("/runs/{run_id}")
    def get_run(run_id: str):
        svc = S()
        if run_id in svc.errors:
            return {"run_id": run_id, "status": "failed", "error": svc.errors[run_id]}
        try:
            return svc.detail(run_id)
        except KeyError:
            if run_id in svc.inflight:
                return {"run_id": run_id, "status": "running"}
            raise HTTPException(404, f"no run {run_id}")

    @app.get("/inbox")
    def get_inbox(k: int = Query(50, ge=1, le=200)):
        svc = S()
        return inbox.top_k(svc.all_summaries(), svc.s.now(), k)

    @app.get("/approvals")
    def get_approvals(status: str | None = Query("pending", pattern="^(pending|approved|rejected)$")):
        return appr.list_approvals(status, S().db_path)

    @app.post("/approvals/{approval_id}/decision")
    def decide(approval_id: str, body: DecisionRequest):
        svc = S()
        row = next((r for r in appr.list_approvals(None, svc.db_path) if r["approval_id"] == approval_id), None)
        if row is None:
            raise HTTPException(404, f"no approval {approval_id}")
        try:
            with svc.lock:
                st = svc.vg.decide(row["run_id"], body.reviewer, body.role, body.decision)
        except appr.ApprovalError as exc:
            raise HTTPException({"NOT_FOUND": 404, "ALREADY_DECIDED": 409, "ILLEGAL_STATE": 409, "NOT_WAITING": 409, "SENIOR_REQUIRED": 403}.get(exc.code, 422), {"code": exc.code, "message": exc.message})
        return svc.summary(st)

    @app.get("/analytics/summary")
    def analytics():
        svc = S()
        runs = svc.all_summaries()
        n = len(runs)
        status = Counter(r["status"] for r in runs)
        auto = status["auto_resolved"] + status["executed"]
        pending = status["awaiting_approval"]
        evals = [r["evaluator_score"] for r in runs if r["evaluator_score"] is not None]
        return {"runs": n, "by_status": dict(status), "by_intent": dict(Counter(r["intent"] for r in runs if r["intent"])),
                "by_decision": dict(Counter(r["decision"] for r in runs if r["decision"])),
                "auto_resolve_rate": round(auto / n, 3) if n else 0.0, "human_handoff_rate": round(status["handed_to_human"] / n, 3) if n else 0.0,
                "pending_approvals": pending, "avg_evaluator_score": round(sum(evals) / len(evals), 3) if evals else None,
                "avg_loops": round(sum(r["loops"] for r in runs) / n, 2) if n else 0.0,
                "avg_agent_ms": round(sum(r["ms_total"] for r in runs) / n, 1) if n else 0.0,
                "llm_calls_in_buffer": len(provider.CALL_LOG), "recent_traces": [{"run_id": t["run_id"], "status": t["status"]} for t in svc.ring.latest(5)]}

    return app


app = create_app()

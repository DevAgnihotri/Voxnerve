"""Step 22 - THE GRAPH.   Wires the 5 agents with LangGraph and adds the human-approval pause.

            +--------------+   +-------------+  escalate_direct  +------------------------------+
  message ->| understanding|-->| supervisor  |------------------>|                              |
            +--------------+   +------+------+                   |                              |
                                      | full / faq               |                              |
                               +------v--------+                 |                              |
                               | investigation |---------------->|  resolution  <---+           |
                               | (DB || RAG)   |                 +------+-----------|-----------+
                               +---------------+                        v           | fail and loops left
                                                                 +------+-----+     | (feedback goes back)
                                                                 |  evaluator |-----+
                                                                 +------+-----+
                       pass --------------------+---------- fail and no loops left
                                                v                      v
                        +-----------------------+---+          +------+------+
                        | gate: what kind of draft? |          |  hand_off   | -> a human takes the case
                        +--+---------+----------+---+          +-------------+
            refund/adjust  |         | escalate |  other
                 +---------v--+      v          v
                 | request_   |  hand_off   auto_finish (ticket, CRM, email)
                 | approval   |
                 +------+-----+
                        v
                 +------+-----+   the graph STOPS here (interrupt) and its state is saved in SQLite.
                 | wait_human |   Hours later a human calls decide(); the graph RESUMES from this exact point.
                 +------+-----+
                        v
                 +------+-----+
                 |  execute   |   approved: pay (idempotent), CRM, close ticket, email.   rejected: tell the customer.
                 +------------+

Rules of the road:
  * A node returns only the parts of the state it changes. `trace` is appended (see agents/state.py).
  * Nodes with side effects (request_approval, execute) are separate from wait_human, because LangGraph re-runs the node
    that called interrupt() from its first line when it resumes. A node that sends an email BEFORE interrupt() would send it twice.
  * The loop guard: Evaluator fail -> back to Resolution at most MAX_EVAL_LOOPS times, then a human takes over.
  * The graph never trusts the resume payload. `execute` re-reads the approval row from the database.
"""
from __future__ import annotations

import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from agents.actions import Actions
from agents.evaluator_agent import EvaluatorAgent
from agents.investigation_agent import InvestigationAgent
from agents.resolution_agent import ResolutionAgent
from agents.state import GraphState
from agents.supervisor import Supervisor
from agents.understanding_agent import UnderstandingAgent
from backend import approvals as appr
from backend.runs import create_run, finish_run
from settings import get_settings

NEEDS_APPROVAL = ("refund", "billing_adjust")


@dataclass
class Agents:
    understanding: UnderstandingAgent
    supervisor: Supervisor
    investigation: InvestigationAgent
    resolution: ResolutionAgent
    evaluator: EvaluatorAgent
    actions: Actions
    memory: Any = None                       # Step 23 plugs a Memory object in here (optional)
    db_path: Any = None
    extra: dict = field(default_factory=dict)


def build_agents(use_llm: bool = True, db_path=None, outbox_dir=None, **overrides) -> Agents:
    from mcp_servers.customer_db_server import CustomerDB
    db = CustomerDB(db_path)
    a = Agents(understanding=UnderstandingAgent(db=db, use_llm=use_llm), supervisor=Supervisor(use_llm=use_llm),
               investigation=InvestigationAgent(db=db), resolution=ResolutionAgent(use_llm=use_llm), evaluator=EvaluatorAgent(use_llm=use_llm),
               actions=Actions(db_path, outbox_dir), db_path=db_path)
    for k, v in overrides.items():           # tests swap in fakes: build_agents(resolution=FlakyResolution())
        setattr(a, k, v)
    return a


def _event(agent: str, summary: str, t0: float, **extra) -> dict:
    return {"agent": agent, "summary": summary, "ms": round((time.time() - t0) * 1000, 1), "t0": t0, "t1": time.time(), **extra}


def build_graph(agents: Agents, checkpointer, max_loops: int | None = None):
    s = get_settings()
    MAX = max_loops or s.max_eval_loops
    A, act = agents, agents.actions

    # ------------------------------------------------------------------ nodes
    def understanding(st: GraphState) -> dict:
        t0 = time.time()
        create_run(st["run_id"], st.get("customer_id"), A.db_path)
        a = A.understanding.run(st["raw_message"], st.get("customer_id"))
        a.setdefault("text", st["raw_message"])
        cid = a.get("customer_id")
        return {"analysis": a, "customer_id": cid, "loop_count": 0, "status": "running",
                "trace": [_event("understanding", f"{a.get('intent')} | {a.get('sentiment')} | {a.get('urgency')} | {cid} | flags={a.get('flags')}", t0)]}

    def supervisor(st: GraphState) -> dict:
        t0 = time.time()
        mem = A.memory.recall(st.get("customer_id"), st["raw_message"]) if A.memory else None
        plan = A.supervisor.route(st["analysis"], mem)
        return {"plan": plan, "trace": [_event("supervisor", f"route={plan['route']} | {' > '.join(plan['agents'])} | {plan['reason']}", t0, source=plan["source"])]}

    def investigation(st: GraphState) -> dict:
        t0 = time.time()
        ev = A.investigation.run(st["analysis"], mode=st["plan"]["investigation_mode"])
        tm = ev["timing"]
        return {"evidence": ev, "trace": [_event("investigation", f"{len(ev['facts'])} facts | rules {', '.join(ev['rule_ids'][:6])} | gaps={ev['gaps'] or 'none'} "
                                                                  f"(db {tm['db_ms']} ms || rag {tm['rag_ms']} ms)", t0)]}

    def resolution(st: GraphState) -> dict:
        t0 = time.time()
        fb = st["verdict"]["feedback_for_resolution"] if st.get("verdict") and st["verdict"]["verdict"] == "fail" else None
        d = A.resolution.run(st["analysis"], st.get("evidence") or {}, feedback=fb, plan=st["plan"])
        amt = f" Rs {d['amount_inr']}" if d["amount_inr"] else ""
        return {"draft": d, "trace": [_event("resolution", f"{d['decision'].upper()}{amt} | human={d['needs_human']} | cites {', '.join(d['cited_rule_ids'])}"
                                                           f" | reply by {d['reply_source']}" + (f" | retry because: {fb}" if fb else ""), t0)]}

    def evaluator(st: GraphState) -> dict:
        t0 = time.time()
        v = A.evaluator.evaluate(st["analysis"], st.get("evidence") or {}, st["draft"], plan=st["plan"])
        lc = st.get("loop_count", 0) + (1 if v["verdict"] == "fail" else 0)
        msg = f"{v['verdict'].upper()} (score {v['score']}) | loops used: {lc}" + (f" | {v['feedback_for_resolution'][:120]}" if v["verdict"] == "fail" else "")
        return {"verdict": v, "loop_count": lc, "trace": [_event("evaluator", msg, t0)]}

    def request_approval(st: GraphState) -> dict:
        """Side effects BEFORE the pause: ticket, pending refund, 'received' email, pending approval row."""
        t0 = time.time()
        d, an, cid, run_id = st["draft"], st["analysis"], st["customer_id"], st["run_id"]
        tid = act.open_ticket(cid, an["intent"], st["raw_message"], an.get("sentiment"))
        refund_id = act.request_refund(cid, d["amount_inr"], tid, f"{run_id}:refund") if d["decision"] == "refund" else None
        proposed = {"kind": d["decision"], "customer_id": cid, "ticket_id": tid, "refund_id": refund_id, "amount_inr": d["amount_inr"],
                    "senior_required": d["needs_human"], "reasons": d["reasons"], "cited_rule_ids": d["cited_rule_ids"], "customer_reply": d["customer_reply"],
                    "evaluator_score": st["verdict"]["score"]}
        approval_id = appr.request_approval(run_id, proposed, A.db_path)
        act.send(cid, "acknowledgement", "We received your request", d["customer_reply"], f"{run_id}:ack", tid, None)
        act.log(cid, f"{d['decision']} of Rs {d['amount_inr']} prepared and sent for approval ({'senior' if d['needs_human'] else 'reviewer'}). Rules: {', '.join(d['cited_rule_ids'])}", run_id)
        return {"ticket_id": tid, "refund_id": refund_id, "approval_id": approval_id, "status": "awaiting_approval",
                "trace": [_event("approval", f"PENDING | approval {approval_id} | refund {refund_id} | ticket {tid} | {'senior' if d['needs_human'] else 'reviewer'} needed", t0)]}

    def wait_human(st: GraphState) -> dict:
        """ONLY the pause. Nothing else in this node, because it is re-run from its first line on resume."""
        decision = interrupt({"approval_id": st["approval_id"], "run_id": st["run_id"], "waiting_for": "human decision"})
        return {"approval": decision}

    def execute(st: GraphState) -> dict:
        t0 = time.time()
        row = next(r for r in appr.list_approvals(None, A.db_path) if r["approval_id"] == st["approval_id"])     # re-read the database, never trust the resume payload
        d, cid, run_id, tid = st["draft"], st["customer_id"], st["run_id"], st["ticket_id"]
        out: dict = {"approval_status": row["status"], "reviewer": row["reviewer"]}
        if row["status"] == "approved":
            if st.get("refund_id"):
                paid = act.execute_refund(st["refund_id"])
                out["refund"] = paid
                body = f"Good news: your refund of Rs {d['amount_inr']} has been approved and sent for payment. Reference {st['refund_id']}."
                kind, res = "refund_update", f"refund {st['refund_id']} of Rs {d['amount_inr']} executed"
            else:
                act.note(cid, f"Billing adjustment of Rs {d['amount_inr']} approved by {row['reviewer']}. Corrected invoice to be issued.")
                body = f"Your billing adjustment of Rs {d['amount_inr']} has been approved. A corrected invoice will be issued to you."
                kind, res = "resolution", f"billing adjustment Rs {d['amount_inr']} approved"
            act.move_ticket(tid, "closed", res)
            status = "executed"
        else:
            body = "We reviewed your request and could not approve the amount this time. Please reply if you have more details, and a team member will look again."
            kind, res, status = "resolution", "request reviewed and not approved", "rejected"
            act.move_ticket(tid, "closed", res)
        act.send(cid, kind, "Update on your request", body, f"{run_id}:final", tid, st.get("refund_id") if kind == "refund_update" else None)
        act.log(cid, f"{res} (decided by {row['reviewer']})", run_id)
        out["email_kind"] = kind
        return {"execution": out, "status": status, "trace": [_event("execution", f"{status.upper()} | {res} | CRM ok | email '{kind}' ok | ticket {tid} closed", t0)]}

    def auto_finish(st: GraphState) -> dict:
        """faq / troubleshoot / refund_blocked / merge_duplicate: no money moves, so no approval is needed."""
        t0 = time.time()
        d, an, cid, run_id = st["draft"], st["analysis"], st["customer_id"], st["run_id"]
        if d["decision"] == "merge_duplicate":
            tid, steps = an["duplicate_of"], "linked to the open ticket"
        else:
            tid = act.open_ticket(cid, an["intent"], st["raw_message"], an.get("sentiment"))
            if d["decision"] == "faq":
                act.move_ticket(tid, "closed", "Information given to the customer"); steps = "ticket closed"
            elif d["decision"] == "refund_blocked":
                act.move_ticket(tid, "resolved", "Refund not possible; customer informed"); steps = "ticket resolved"
            else:
                steps = "ticket in progress"
        act.send(cid, "resolution" if d["decision"] != "merge_duplicate" else "acknowledgement", "Update on your request", d["customer_reply"], f"{run_id}:final", tid)
        act.log(cid, f"{d['decision']}: {'; '.join(d['reasons'])[:300]}", run_id)
        return {"ticket_id": tid, "status": "auto_resolved", "execution": {"steps": steps},
                "trace": [_event("finish", f"AUTO-RESOLVED as {d['decision']} | {steps} | CRM ok | email ok", t0)]}

    def hand_off(st: GraphState) -> dict:
        """A human takes the case: escalate decision, or the Evaluator kept failing the draft."""
        t0 = time.time()
        d, an, run_id = st["draft"], st["analysis"], st["run_id"]
        cid = st.get("customer_id")
        failed = st.get("verdict", {}).get("verdict") == "fail"
        why = (f"Evaluator failed the draft {st.get('loop_count')} times" if failed else "; ".join(d["reasons"])[:200])
        tid = None
        if cid and "customer_id_mismatch" not in an.get("flags", []) and "customer_not_found" not in an.get("flags", []):
            tid = act.open_ticket(cid, an.get("intent", "general_inquiry"), st["raw_message"], an.get("sentiment"))
            act.send(cid, "escalation_notice", "Your case is with our team", "Thank you for your patience. Your case has been passed to a senior team member who will contact you shortly.", f"{run_id}:esc", tid)
            act.log(cid, f"handed to a human: {why}", run_id)
        return {"ticket_id": tid, "status": "handed_to_human", "execution": {"why": why},
                "trace": [_event("finish", f"HANDED TO A HUMAN | {why}", t0)]}

    def finish(st: GraphState) -> dict:
        t0 = time.time()
        if A.memory and st.get("verdict", {}).get("verdict") == "pass":
            A.memory.remember(st)                                  # memory is written only from a draft the Evaluator passed
        trace = st.get("trace", []) + [_event("run", f"status={st['status']}", t0)]
        d = st.get("draft") or {}
        finish_run(st["run_id"], st.get("ticket_id"), d.get("decision"), st.get("verdict", {}).get("score"), trace, A.db_path)
        return {}

    # ------------------------------------------------------------------ edges
    def after_supervisor(st: GraphState) -> str:
        return "investigation" if st["plan"]["investigation_mode"] != "none" else "resolution"

    def after_evaluator(st: GraphState) -> str:
        if st["verdict"]["verdict"] == "pass":
            d = st["draft"]
            if d["decision"] == "escalate":
                return "hand_off"
            return "request_approval" if d["decision"] in NEEDS_APPROVAL else "auto_finish"
        return "resolution" if st["loop_count"] <= MAX else "hand_off"          # the loop guard

    g = StateGraph(GraphState)
    for name, fn in (("understanding", understanding), ("supervisor", supervisor), ("investigation", investigation), ("resolution", resolution),
                     ("evaluator", evaluator), ("request_approval", request_approval), ("wait_human", wait_human), ("execute", execute),
                     ("auto_finish", auto_finish), ("hand_off", hand_off), ("finish", finish)):
        g.add_node(name, fn)
    g.add_edge(START, "understanding")
    g.add_edge("understanding", "supervisor")
    g.add_conditional_edges("supervisor", after_supervisor, ["investigation", "resolution"])
    g.add_edge("investigation", "resolution")
    g.add_edge("resolution", "evaluator")
    g.add_conditional_edges("evaluator", after_evaluator, ["resolution", "request_approval", "auto_finish", "hand_off"])
    g.add_edge("request_approval", "wait_human")
    g.add_edge("wait_human", "execute")
    for n in ("execute", "auto_finish", "hand_off"):
        g.add_edge(n, "finish")
    g.add_edge("finish", END)
    return g.compile(checkpointer=checkpointer)


class VoxGraph:
    """Friendly wrapper:  vg.run(message, customer_id)  ->  state (may be paused)   |   vg.decide(run_id, reviewer, role, decision)  ->  final state."""

    def __init__(self, agents: Agents | None = None, checkpoint_path=None, max_loops: int | None = None, use_llm: bool = True, db_path=None) -> None:
        s = get_settings()
        self.agents = agents or build_agents(use_llm=use_llm, db_path=db_path)
        path = checkpoint_path or s.abs_path(s.checkpoint_db)
        path.parent.mkdir(parents=True, exist_ok=True) if hasattr(path, "parent") else None
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.saver = SqliteSaver(self.conn)
        self.graph = build_graph(self.agents, self.saver, max_loops)

    @staticmethod
    def _cfg(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}}

    def run(self, message: str, customer_id: str | None = None, run_id: str | None = None) -> dict:
        run_id = run_id or "run-" + uuid.uuid4().hex[:10]
        existing = self.graph.get_state(self._cfg(run_id))
        if existing and existing.values:                       # same run_id twice = same run, never a second one (idempotent submit)
            return self.state(run_id)
        self.graph.invoke({"raw_message": message, "customer_id": customer_id, "run_id": run_id, "trace": []}, self._cfg(run_id))
        return self.state(run_id)

    def state(self, run_id: str) -> dict:
        snap = self.graph.get_state(self._cfg(run_id))
        vals = dict(snap.values or {})
        vals["paused"] = bool(snap.next)
        vals["next"] = list(snap.next)
        return vals

    def decide(self, run_id: str, reviewer: str, role: str, decision: str) -> dict:
        st = self.state(run_id)
        if not st.get("paused") or not st.get("approval_id"):
            raise appr.ApprovalError("NOT_WAITING", f"run {run_id} is not waiting for an approval")
        done = appr.decide_approval(st["approval_id"], reviewer, role, decision, self.agents.db_path)       # DB first (rules are checked here)
        self.graph.invoke(Command(resume={"decision": done["decision"], "reviewer": done["reviewer"]}), self._cfg(run_id))
        return self.state(run_id)

    def close(self) -> None:
        self.conn.close()

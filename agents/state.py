"""Step 17 - The shared "case file" that every agent reads from and writes to (LangGraph in Step 21 passes exactly this around).
Each agent fills ONE part and leaves the rest alone, so you can always see which agent produced what.
"""
from __future__ import annotations

from typing import Any, TypedDict


class GraphState(TypedDict, total=False):
    raw_message: str          # what the customer typed
    customer_id: str | None   # from the chat session or found in the message
    run_id: str               # unique id of this run (goes to agent_runs / traces)
    analysis: dict            # Understanding agent  -> intent, sentiment, urgency, entities, duplicate_of, flags, summary
    evidence: dict            # Investigation agent  -> facts from DB + rules from the knowledge base, each with a source id
    draft: dict               # Resolution agent     -> decision, amount_inr, needs_human, reasons, cited_rule_ids, customer_reply
    verdict: dict             # Evaluator agent      -> pass/fail, score, issues, feedback
    loop_count: int           # how many times Resolution was retried after an Evaluator fail
    approval: dict | None     # Step 22: human approval result
    trace: list[dict[str, Any]]   # one entry per agent step: who, what, how long (Step 24 shows this)

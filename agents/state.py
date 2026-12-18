"""Step 17 - The shared "case file" that every agent reads from and writes to (LangGraph in Step 21 passes exactly this around).
Each agent fills ONE part and leaves the rest alone, so you can always see which agent produced what.
"""
from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class GraphState(TypedDict, total=False):
    raw_message: str          # what the customer typed
    customer_id: str | None   # from the chat session or found in the message
    run_id: str               # unique id of this run (goes to agent_runs / traces)
    analysis: dict            # Understanding agent  -> intent, sentiment, urgency, entities, duplicate_of, flags, summary
    plan: dict                # Supervisor           -> route, agents, investigation_mode, reason, priority
    evidence: dict            # Investigation agent  -> facts from DB + rules from the knowledge base, each with a source id
    draft: dict               # Resolution agent     -> decision, amount_inr, needs_human, reasons, cited_rule_ids, customer_reply
    verdict: dict             # Evaluator agent      -> pass/fail, score, issues, feedback
    loop_count: int           # how many times Resolution was retried after an Evaluator fail
    approval: dict | None     # Step 22: human approval result
    trace: Annotated[list[dict[str, Any]], operator.add]   # one entry per step. `operator.add` = LangGraph APPENDS what each node returns
    status: str               # Step 22: auto_resolved | awaiting_approval | executed | rejected | handed_to_human
    ticket_id: str | None     # Step 22: the ticket this run created or linked to
    approval_id: str | None   # Step 22: the pending approval row
    refund_id: str | None     # Step 22: the refund request (pending until a human decides)
    execution: dict | None    # Step 22: what the execution step did (refund, CRM, email, ticket)

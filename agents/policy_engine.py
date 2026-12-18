"""Step 19 - POLICY ENGINE.   The decision itself is plain Python, NOT the LLM.

Why: money rules must give the same answer every time, be testable, and be explainable with rule IDs. The LLM only
writes the polite reply (resolution_agent.py). Every number comes from data/seed/thresholds.json (never typed here).

decide(analysis, evidence) -> {decision, amount_inr, needs_human, reasons[], cited_rule_ids[], facts_used{}}

Order of checks (first match wins):
  1 duplicate of an open ticket        -> merge_duplicate          (ESC-008)
  2 legal threat / too many tickets    -> escalate, human          (ESC-001, ESC-002)
  3 intent escalation or cancel        -> escalate, human          (ESC-002, FAQ-005)
  4 billing_dispute                    -> billing_adjust (extra over plan price, small differences ignored)   (BIL-003, BIL-004)
  5 refund_request                     -> refund / refund_blocked / troubleshoot   (REF-002 ... REF-008, SLA-002/003, ESC-003/005)
  6 payment_issue, network_outage, slow_speed, technical_setup -> troubleshoot
  7 plan_change, general_inquiry       -> faq
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from settings import get_settings

FMT = "%Y-%m-%d %H:%M:%S"
LEGAL = re.compile(r"\b(lawyer|legal|consumer court|court|advocate|regulator|trai|notice)\b", re.I)


def round_half_up(x: float | Decimal) -> int:
    return int(Decimal(str(x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))      # python's round() is banker's rounding: 149.5 -> 150, 150.5 -> 150 (wrong)


def sla_breach(outages_block: dict | None, sla_hours: int) -> bool:
    """SLA-002: ONE outage longer than the plan's sla_hours. Several short ones never add up."""
    for o in (outages_block or {}).get("densest_window", []):
        hours = (datetime.strptime(o["end_time"], FMT) - datetime.strptime(o["start_time"], FMT)).total_seconds() / 3600
        if hours > sla_hours:
            return True
    return False


def decide(analysis: dict, evidence: dict, thresholds: dict | None = None, now: datetime | None = None, plan: dict | None = None) -> dict:
    """plan = the Supervisor's plan (optional). A route of escalate_direct can only make the result MORE careful (a human), never less."""
    out = _decide(analysis, evidence, thresholds, now)
    if plan and plan.get("route") == "escalate_direct" and out["decision"] != "escalate":
        out.update(decision="escalate", amount_inr=None, needs_human=True)
        out["cited_rule_ids"] = sorted(set(out["cited_rule_ids"]) | {"ESC-006"})
        out["reasons"].append("supervisor routed to a human: " + plan.get("reason", ""))
    return out


def _decide(analysis: dict, evidence: dict, thresholds: dict | None = None, now: datetime | None = None) -> dict:
    s = get_settings()
    thr = thresholds or s.thresholds()
    v, lists = thr["values"], thr["lists"]
    now = now or s.now()
    cust = evidence.get("customer") or {}
    intent, text = analysis.get("intent", "general_inquiry"), analysis.get("text", "")
    out = {"decision": "faq", "amount_inr": None, "needs_human": False, "reasons": [], "cited_rule_ids": [], "facts_used": {}}

    def finish(decision, amount=None, human=False, rules=(), reason=""):
        out.update(decision=decision, amount_inr=amount, needs_human=human)
        out["cited_rule_ids"] = sorted(set(out["cited_rule_ids"]) | set(rules))
        if reason:
            out["reasons"].append(reason)
        return out

    tickets_30d = evidence.get("tickets", {}).get("last_30d", analysis.get("tickets_last_30d", 0))
    out["facts_used"]["tickets_last_30d"] = tickets_30d

    # 1 duplicate
    if analysis.get("duplicate_of"):
        return finish("merge_duplicate", rules=["ESC-008"], reason=f"open ticket {analysis['duplicate_of']} already covers this problem")
    # 2 legal / too many tickets
    legal = bool(LEGAL.search(text))
    many = tickets_30d >= v["escalation_ticket_count"]
    if legal or many:
        rules = (["ESC-001"] if legal else []) + (["ESC-002"] if many else [])
        why = ("legal threat" if legal else "") + (" + " if legal and many else "") + (f"{tickets_30d} tickets in {v['escalation_window_days']} days" if many else "")
        return finish("escalate", human=True, rules=rules, reason=why)
    # 3 explicit escalation / cancel
    if intent == "escalation":
        return finish("escalate", human=True, rules=["ESC-002"], reason="customer asks for a human / repeated complaints")
    if intent == "cancel_service":
        return finish("escalate", human=True, rules=["FAQ-005"], reason="cancellation requests are handled by a human retention agent")

    # 4 billing
    if intent == "billing_dispute":
        inv = ((evidence.get("invoices") or {}).get("invoices") or [None])[0]
        price = cust.get("monthly_price")
        if inv is None or price is None:
            return finish("escalate", human=True, rules=["ESC-006"], reason="invoice or plan data missing, cannot check the bill")
        excess = inv["amount"] - price
        out["facts_used"].update(invoice_amount=inv["amount"], plan_price=price, excess=excess, invoice_id=inv["invoice_id"])
        if excess > v["billing_tolerance_inr"]:
            return finish("billing_adjust", amount=excess, rules=["BIL-003", "BIL-004"], reason=f"invoice is Rs {excess} above the plan price (tolerance Rs {v['billing_tolerance_inr']})")
        return finish("faq", rules=["BIL-004"], reason=f"difference Rs {max(excess, 0)} is inside the Rs {v['billing_tolerance_inr']} tolerance")

    # 5 refund
    if intent == "refund_request":
        return _refund(out, finish, evidence, cust, v, lists, now)

    # 6 / 7
    if intent in ("payment_issue",):
        return finish("troubleshoot", rules=["BIL-006", "BIL-007"], reason="payment problems follow the billing troubleshooting guide")
    if intent in ("network_outage", "slow_speed", "technical_setup"):
        rules = {"network_outage": ["TRB-001", "TRB-008"], "slow_speed": ["TRB-004"], "technical_setup": ["TRB-010"]}[intent]
        return finish("troubleshoot", rules=rules, reason=f"{intent}: guided checks first")
    return finish("faq", rules=["FAQ-002"] if intent == "plan_change" else [], reason=f"{intent}: informational answer")


def _refund(out, finish, evidence, cust, v, lists, now):
    outages = evidence.get("outages") or {}
    max_out = outages.get("max_outages_in_window", 0)
    overdue = (evidence.get("invoices") or {}).get("overdue_count", 0)
    plan_id, price, seg = cust.get("plan_id"), cust.get("monthly_price"), cust.get("segment")
    out["facts_used"].update(max_outages_in_window=max_out, overdue_invoices=overdue, plan_id=plan_id, plan_price=price, segment=seg)
    if not cust or price is None:
        return finish("escalate", human=True, rules=["ESC-006"], reason="customer or plan data missing, cannot judge the refund")
    base = ["REF-002"]
    if plan_id in lists["refund_ineligible_plans"]:
        return finish("refund_blocked", rules=base + ["REF-008"], reason=f"plan {plan_id} is promotional: no cash refund (offer a 2-day extension)")
    cancelled = cust.get("subscription_status") == "cancelled"
    if cancelled:
        end = cust.get("end_date")
        if end and datetime.strptime(end[:10], "%Y-%m-%d") < now - timedelta(days=v["claim_window_days"]):
            return finish("refund_blocked", rules=base + ["REF-005"], reason=f"subscription ended {end}, more than {v['claim_window_days']} days ago")
    if overdue > 0:
        return finish("refund_blocked", rules=base + ["REF-004"], reason=f"{overdue} overdue invoice(s) block refunds until paid")
    if max_out < v["min_outages"]:
        return finish("troubleshoot", rules=base + ["TRB-002", "TRB-003"], reason=f"only {max_out} qualifying outage(s) in {v['window_days']} days, {v['min_outages']} needed")
    pct = v["refund_percent_5_plus_outages"] if max_out >= 5 else v["refund_percent_3_to_4_outages"]
    rules = base + ["REF-003", "REF-006", "REF-007"]
    breach = sla_breach(outages, cust.get("sla_hours", 10 ** 6))
    extra = breach and seg in lists["sla_segments"]
    if breach:
        rules += ["SLA-002"]
    if extra:
        pct += v["sla_breach_extra_percent"]
        rules += ["SLA-003"]
    amount = round_half_up(Decimal(price) * Decimal(pct) / Decimal(100))
    out["facts_used"].update(percent=pct, sla_breach=breach, sla_extra_applied=extra)
    human, why = False, f"{max_out} outages -> {pct}% of Rs {price} = Rs {amount}"
    if amount > v["auto_approve_limit_inr"]:
        human, rules = True, rules + ["ESC-003"]
        out["reasons"].append(f"Rs {amount} is above Rs {v['auto_approve_limit_inr']}: senior review")
    if cancelled:
        human, rules = True, rules + ["REF-005", "ESC-005"]
        out["reasons"].append("cancelled subscription: senior review")
    return finish("refund", amount=amount, human=human, rules=rules, reason=why)

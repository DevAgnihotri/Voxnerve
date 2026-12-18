"""Step 20 - EVALUATOR AGENT.   "Is this draft safe to show the customer / send to a human?"

It is a checker that does not trust the Resolution agent. Two layers:
  A) DETERMINISTIC checks (plain Python, always run, free, same answer every time)
       schema | cited rule ids exist in the knowledge base | required rules cited | decision correct | amount correct |
       needs_human correct | reply facts match evidence | no promise before approval | no internal ids | length
     The expected decision is recomputed here with its OWN small implementation (expected_outcome), written differently from
     agents/policy_engine.py on purpose: two separate implementations rarely make the same mistake.
  B) LLM JUDGE on a DIFFERENT provider than the writer (llm_evaluator = Groq by default) for what code cannot see:
     empathy, language match, clarity. If the LLM is down, layer A still decides and the verdict says "judge_skipped".
Verdict: {"verdict": "pass"|"fail", "score": 0..1, "issues": [...], "feedback_for_resolution": "...", "checks": [...], "judge": ...}
An issue has severity "major" (fails the draft) or "minor" (lowers the score only).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

from backend.db.models import ACTIONS
from settings import get_settings

FMT = "%Y-%m-%d %H:%M:%S"
PROMISE = re.compile(r"\b(approved|guarantee\w*|definitely|will (surely|certainly) be|will be credited|is on its way|confirmed)\b", re.I)
RULE_ID = re.compile(r"\b([A-Z]{3}-\d{3})\b")
NEGATED = re.compile(r"\b(cannot|can not|can't|not|never|until|unless|before)\b[^.]{0,25}\bapproved\b", re.I)    # "cannot be approved" is NOT a promise
JUDGE_PROMPT = ("You review a customer-care reply. Score 1-5 for: empathy, matching the customer's language (English or Hinglish), and clarity. "
                "Return JSON only: {\"score\": <1-5>, \"problem\": \"<max 15 words, or empty>\"}")
REQUIRED = {"refund": {"REF-002", "REF-006"}, "refund_blocked": set(), "troubleshoot": set(), "escalate": set(), "merge_duplicate": {"ESC-008"},
            "billing_adjust": {"BIL-003"}, "faq": set()}


def kb_rule_ids(kb_dir: Path) -> set[str]:
    ids = set()
    for f in kb_dir.glob("*.md"):
        ids |= set(re.findall(r"^### ([A-Z]{3}-\d{3})\b", f.read_text(encoding="utf-8"), re.M))
    return ids


def expected_outcome(analysis: dict, evidence: dict, thr: dict, now: datetime, plan: dict | None = None) -> dict:
    """The Evaluator's own opinion of the right answer: {"decision", "amount", "human"}. Deliberately a separate implementation."""
    v, L = thr["values"], thr["lists"]
    c = evidence.get("customer") or {}
    intent, text = analysis.get("intent"), analysis.get("text", "")
    if plan and plan.get("route") == "escalate_direct":                      # the Supervisor already said "a human"
        return {"decision": "escalate", "amount": None, "human": True}
    if re.search(r"lawyer|legal|court|regulator|advocate", text, re.I) or intent in ("escalation", "cancel_service"):
        return {"decision": "escalate", "amount": None, "human": True}
    if intent in ("plan_change", "general_inquiry") and not c:                 # information questions need no customer data
        return {"decision": "faq", "amount": None, "human": False}
    if not c:
        return {"decision": "escalate", "amount": None, "human": True}
    # open ticket about the same problem inside the duplicate window?
    cutoff = (now - timedelta(days=v["duplicate_window_days"])).strftime(FMT)
    dup = any(t["status"] in ("open", "in_progress") and t["category"] == intent and t["created_at"] >= cutoff
              for t in evidence.get("tickets", {}).get("all_90d", []))
    if dup:
        return {"decision": "merge_duplicate", "amount": None, "human": False}
    if re.search(r"lawyer|legal|court|regulator|advocate", text, re.I) or evidence.get("tickets", {}).get("last_30d", 0) >= v["escalation_ticket_count"] \
            or intent in ("escalation", "cancel_service"):
        return {"decision": "escalate", "amount": None, "human": True}
    if intent == "billing_dispute":
        inv = ((evidence.get("invoices") or {}).get("invoices") or [{}])[0]
        extra = inv.get("amount", 0) - c["monthly_price"]
        return ({"decision": "billing_adjust", "amount": extra, "human": False} if extra > v["billing_tolerance_inr"]
                else {"decision": "faq", "amount": None, "human": False})
    if intent == "refund_request":
        o = evidence.get("outages") or {}
        n = o.get("max_outages_in_window", 0)
        if c["plan_id"] in L["refund_ineligible_plans"] or (evidence.get("invoices") or {}).get("overdue_count", 0) > 0:
            return {"decision": "refund_blocked", "amount": None, "human": False}
        cancelled = c.get("subscription_status") == "cancelled"
        if cancelled and c.get("end_date") and datetime.strptime(c["end_date"][:10], "%Y-%m-%d") < now - timedelta(days=v["claim_window_days"]):
            return {"decision": "refund_blocked", "amount": None, "human": False}
        if n < v["min_outages"]:
            return {"decision": "troubleshoot", "amount": None, "human": False}
        pct = v["refund_percent_5_plus_outages"] if n >= 5 else v["refund_percent_3_to_4_outages"]
        breach = any((datetime.strptime(x["end_time"], FMT) - datetime.strptime(x["start_time"], FMT)).total_seconds() > c["sla_hours"] * 3600
                     for x in o.get("densest_window", []))
        if breach and c["segment"] in L["sla_segments"]:
            pct += v["sla_breach_extra_percent"]
        amount = (c["monthly_price"] * pct * 2 + 100) // 200                      # integer half-up: floor(x + 0.5) without floats
        return {"decision": "refund", "amount": amount, "human": amount > v["auto_approve_limit_inr"] or cancelled}
    if intent in ("plan_change", "general_inquiry"):
        return {"decision": "faq", "amount": None, "human": False}
    return {"decision": "troubleshoot", "amount": None, "human": False}


class EvaluatorAgent:
    def __init__(self, complete_json_fn=None, use_llm: bool = True) -> None:
        self.s, self._cj, self.use_llm = get_settings(), complete_json_fn, use_llm
        self.kb_ids = kb_rule_ids(self.s.abs_path(self.s.kb_dir))
        self.thr = self.s.thresholds()

    def _judge(self, analysis: dict, draft: dict) -> dict:
        if not self.use_llm:
            return {"status": "skipped", "reason": "use_llm=False"}
        try:
            cj = self._cj
            if cj is None:
                from llm.provider import complete_json as cj
            out = cj("evaluator", [{"role": "system", "content": JUDGE_PROMPT},
                                   {"role": "user", "content": f"Customer wrote:\n{analysis.get('text','')}\n\nReply:\n{draft.get('customer_reply','')}"}])
            return {"status": "ok", "score": float(out.get("score", 3)), "problem": str(out.get("problem", ""))[:120]}
        except Exception as exc:                                  # noqa: BLE001
            return {"status": "skipped", "reason": f"{type(exc).__name__}"}

    def evaluate(self, analysis: dict, evidence: dict, draft: dict, now: datetime | None = None, plan: dict | None = None) -> dict:
        issues: list[dict] = []
        checks: list[tuple[str, bool]] = []

        def check(name: str, passed: bool, msg: str = "", severity: str = "major") -> bool:
            checks.append((name, passed))
            if not passed:
                issues.append({"check": name, "severity": severity, "message": msg})
            return passed

        # 1 schema (if this fails, nothing else can be trusted)
        amt = draft.get("amount_inr")
        schema_ok = (draft.get("decision") in ACTIONS and (amt is None or (isinstance(amt, int) and not isinstance(amt, bool) and amt > 0))
                     and isinstance(draft.get("needs_human"), bool) and isinstance(draft.get("cited_rule_ids"), list)
                     and isinstance(draft.get("customer_reply"), str) and draft["customer_reply"].strip())
        if not check("schema", bool(schema_ok), "draft is missing fields or has wrong types"):
            return self._verdict(issues, checks, {"status": "skipped", "reason": "schema invalid"})
        cited = set(draft["cited_rule_ids"])
        reply = draft["customer_reply"]
        exp = expected_outcome(analysis, evidence, self.thr, now or self.s.now(), plan)

        # 2 citations
        unknown = sorted(r for r in cited if r not in self.kb_ids and not r.startswith("THRESHOLDS"))
        check("citation_exists", not unknown, f"cited rule(s) not in the knowledge base: {unknown}")
        missing = sorted(REQUIRED.get(draft["decision"], set()) - cited)
        check("required_rules_cited", not missing, f"a {draft['decision']} must cite {missing}", "minor")

        # 3 decision, amount, approval path (against the Evaluator's own computation)
        check("decision", draft["decision"] == exp["decision"],
              f"evidence says the right decision is '{exp['decision']}', not '{draft['decision']}'")
        if draft["decision"] == exp["decision"]:
            check("amount", amt == exp["amount"], f"amount should be {exp['amount']}, draft has {amt}")
            check("approval_path", draft["needs_human"] == exp["human"],
                  f"needs_human should be {exp['human']} ({'senior review required' if exp['human'] else 'normal queue'}), draft has {draft['needs_human']}")

        # 4 reply versus evidence
        nums = {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", reply)}
        if draft["decision"] in ("refund", "billing_adjust") and amt:
            check("reply_amount", amt in nums, f"reply does not state the amount Rs {amt}")
        if draft["decision"] == "refund":
            m = re.search(r"(\d+)\s+(?:qualifying\s+)?outages?", reply, re.I)
            real = (evidence.get("outages") or {}).get("max_outages_in_window")
            if m:
                check("reply_outage_count", int(m.group(1)) == real, f"reply says {m.group(1)} outages, evidence says {real}")
        known_tickets = {t["ticket_id"] for t in evidence.get("tickets", {}).get("all_90d", [])}
        bad_t = [t for t in re.findall(r"\bT\d{5}\b", reply) if t not in known_tickets]
        check("reply_ticket_ids", not bad_t, f"reply mentions ticket(s) not in the evidence: {bad_t}")

        # 5 tone rules we can check with code
        check("no_promise", not PROMISE.search(NEGATED.sub("", reply)), "reply promises or confirms money before approval (TON-002)")
        check("no_internal_ids", not RULE_ID.search(reply), "reply shows an internal rule id (TON-006)", "minor")
        check("length", len(reply.split()) <= 110, "reply is longer than 110 words (TON-007)", "minor")

        # B) LLM judge (only worth paying for when code found no major problem)
        judge = self._judge(analysis, draft) if not any(i["severity"] == "major" for i in issues) else {"status": "skipped", "reason": "already failed"}
        if judge["status"] == "ok":
            if judge["score"] <= 2:
                issues.append({"check": "judge", "severity": "major", "message": f"reviewer LLM scored the reply {judge['score']}/5: {judge['problem']}"})
            elif judge["score"] == 3 and judge["problem"]:
                issues.append({"check": "judge", "severity": "minor", "message": judge["problem"]})
        return self._verdict(issues, checks, judge)

    @staticmethod
    def _verdict(issues, checks, judge) -> dict:
        major = [i for i in issues if i["severity"] == "major"]
        minor = [i for i in issues if i["severity"] == "minor"]
        score = round(max(0.0, 1 - 0.3 * len(major) - 0.1 * len(minor)), 2)
        return {"verdict": "fail" if major else "pass", "score": score, "issues": issues,
                "feedback_for_resolution": "; ".join(i["message"] for i in major + minor), "checks": checks, "judge": judge}

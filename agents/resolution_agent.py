"""Step 19 - RESOLUTION AGENT.   Decision = policy_engine (plain Python). Reply = LLM, checked by code, with a template fallback.

Flow:  policy_engine.decide() -> draft facts -> LLM writes customer_reply (optional) -> reply_problems() checks it
       -> if the reply breaks a rule (promise before approval, wrong amount, too long) or the LLM is down -> template reply.
So the customer never gets a risky sentence, even if the LLM misbehaves.
The Evaluator (Step 20) can send back `feedback`; it is shown to the LLM on the retry.
This agent does NOT call write tools. The refund request is created later, at the approval step (Step 22).
"""
from __future__ import annotations

import re
from pathlib import Path

from agents.policy_engine import decide
from settings import get_settings

PROMPT = (Path(__file__).resolve().parent / "prompts" / "resolution.md").read_text(encoding="utf-8")
PROMISE = re.compile(r"\b(approved|guarantee\w*|definitely|will (surely|certainly) be|will be credited|is on its way|confirmed)\b", re.I)
NEGATED = re.compile(r"\b(cannot|can not|can't|not|never|until|unless|before)\b[^.]{0,25}\bapproved\b", re.I)
HINGLISH = re.compile(r"\b(mera|meri|hai|nahi|nhi|kal|baar|chahiye|karo|kya|mein|band|hafte|paisa|paise|rupaye|bhai|jaldi)\b", re.I)
MAX_WORDS = 110


def is_hinglish(text: str) -> bool:
    return len(HINGLISH.findall(text)) >= 2


def reply_problems(reply: str, draft: dict) -> list[str]:
    """Code checks for a reply. Empty list = fine. (The Evaluator runs the same kind of checks again, independently.)"""
    issues = []
    if not reply or not reply.strip():
        return ["empty reply"]
    if PROMISE.search(NEGATED.sub("", reply)):
        issues.append("promises or confirms money before approval (TON-002)")
    if len(reply.split()) > MAX_WORDS:
        issues.append(f"longer than {MAX_WORDS} words (TON-007)")
    if re.search(r"\b[A-Z]{3}-\d{3}\b", reply):
        issues.append("shows an internal rule id (TON-006)")
    amount = draft.get("amount_inr")
    nums = {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", reply)}
    if amount and amount not in nums:
        issues.append(f"does not mention the requested amount Rs {amount}")
    if draft["decision"] not in ("refund", "billing_adjust") and amount is None and re.search(r"Rs\.?\s*\d", reply) and draft["decision"] == "escalate":
        issues.append("quotes an amount on an escalation")
    return issues


def template_reply(draft: dict, analysis: dict, evidence: dict) -> str:
    hi = is_hinglish(analysis.get("text", ""))
    d, amt, f = draft["decision"], draft["amount_inr"], draft["facts_used"]
    n = f.get("max_outages_in_window")
    tid = analysis.get("duplicate_of")
    T = {
        "refund": (f"Hume khed hai ki aapko pareshani hui. Humne {n} outages record mein paaye hain. Rs {amt} ka refund request taiyaar karke approval ke liye bhej diya hai; "
                   f"approval ke baad hum aapko update denge." if hi else
                   f"I am sorry for the trouble. We found {n} outages on your line this week. A refund request of Rs {amt} has been prepared and sent for approval. "
                   f"We will update you as soon as the review is done."),
        "billing_adjust": (f"Aapke bill mein Rs {amt} extra laga hai jiska koi detail nahi hai. Humne Rs {amt} ke adjustment ki request approval ke liye bhej di hai aur sahi invoice baad mein bhejenge." if hi else
                           f"Your latest bill is Rs {amt} above your plan price and the extra amount has no breakdown. We have sent an adjustment request of Rs {amt} for approval and a corrected invoice will follow."),
        "refund_blocked": ("Refund abhi process nahi ho sakta kyunki ek invoice overdue hai ya plan refund ke liye eligible nahi hai. Dues clear karke dobara claim kar sakte hain." if hi else
                           "We cannot process the refund right now because of an overdue invoice or a plan that is not refundable. Once that is cleared you can raise the claim again within the claim window."),
        "troubleshoot": ("Hume pareshani ke liye khed hai. Pehle router restart karke lights check karein (red light ho to batayein). Agar masla rahe to hum technician book kar denge." if hi else
                         "I am sorry about the trouble. Please restart your router, wait two minutes and check the lights. If the problem continues, tell us and we will book a technician."),
        "escalate": ("Hum samajhte hain ki aap pareshan hain. Aapka case humne ek senior team member ko de diya hai, woh jald hi aapse sampark karenge." if hi else
                     "I understand your frustration. Your case has been passed to a senior team member who will contact you shortly."),
        "merge_duplicate": (f"Aapki shikayat ka ticket {tid} pehle se khula hai aur us par kaam chal raha hai. Naya ticket nahi banaya; update isi ticket par milega." if hi else
                            f"Your issue is already being worked on under ticket {tid}. We have linked this message to it instead of opening a new one, and you will get updates there."),
        "faq": ("Aapke sawaal ke liye shukriya. Plan badalne ke steps app ya website ke Plans section mein hain; chahein to hum aapko step-by-step bata sakte hain." if hi else
                "Thanks for reaching out. You can change your plan in the app or website under Plans, and I am happy to walk you through the steps."),
    }
    return T[d]


class ResolutionAgent:
    def __init__(self, complete_json_fn=None, use_llm: bool = True) -> None:
        self.s, self._cj, self.use_llm = get_settings(), complete_json_fn, use_llm

    def _llm_reply(self, draft: dict, analysis: dict, evidence: dict, feedback: str | None) -> str | None:
        if not self.use_llm:
            return None
        cj = self._cj
        if cj is None:
            from llm.provider import complete_json as cj
        cust = evidence.get("customer") or {}
        facts = {"decision": draft["decision"], "amount_inr": draft["amount_inr"], "reasons": draft["reasons"],
                 "outages_found": draft["facts_used"].get("max_outages_in_window"), "existing_ticket": analysis.get("duplicate_of"),
                 "customer_first_name": (cust.get("name") or "").split(" ")[0] or None}
        user = f"Customer message:\n{analysis.get('text', '')}\n\nFacts you may use:\n{facts}"
        if feedback:
            user += f"\n\nA reviewer rejected your last reply because: {feedback}\nFix exactly that."
        try:
            return cj("resolution", [{"role": "system", "content": PROMPT}, {"role": "user", "content": user}]).get("customer_reply")
        except Exception:                                          # noqa: BLE001
            return None

    def run(self, analysis: dict, evidence: dict, feedback: str | None = None, plan: dict | None = None) -> dict:
        draft = decide(analysis, evidence, plan=plan)
        reply = self._llm_reply(draft, analysis, evidence, feedback)
        source, problems = "llm", []
        if reply is not None:
            problems = reply_problems(reply, draft)
        if reply is None or problems:
            source = "template" if reply is None else "template_after_llm_rejected"
            reply = template_reply(draft, analysis, evidence)
        draft.update(customer_reply=reply.strip(), reply_source=source, reply_rejected_reasons=problems)
        return draft

"""Step 9 - Build the three evaluation files in evaluation/ (JSON Lines: one test per line).

    test_tickets.jsonl   60 customer messages (10 planted customers x 6 phrasings) with the expected answers
    rag_qa.jsonl         40 knowledge-base questions (16 keyword-style, 24 paraphrased) with the expected rule
    policy_traps.jsonl   18 drafted answers for the Evaluator agent: 12 wrong on purpose, 6 correct controls

The expected decisions and amounts are NOT typed in here again: they are read from
data/seed/scenarios.json (Step 6), so the data, the policy and the tests cannot drift apart.

Run:  python scripts/build_eval_sets.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from rich.console import Console

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "evaluation"
console = Console()

# ---------------------------------------------------------------- test tickets ----
# per planted customer: expected urgency, expected rule IDs, and 6 phrasings (variant, text, sentiment)
TICKETS = {
    "C1042": dict(urgency="high", rules=["REF-002", "REF-003", "REF-006", "REF-007"], variants=[
        ("english_polite", "Hello, my internet has stopped working for the third time this week. Could you please process a refund? Customer ID C1042.", "neutral"),
        ("hinglish", "Mera internet is hafte teesri baar band hua. Refund chahiye. Customer ID C1042.", "negative"),
        ("angry", "This is unacceptable! Third outage in one week and nobody cares. Give me my money back. C1042", "negative"),
        ("typos", "my intenret went down 3 tims this wek, i want refnd. custmer id C1042", "negative"),
        ("short", "Net down 3rd time. Refund please. C1042", "negative"),
        ("long_detail", "I have been a customer for almost three years. This week my broadband failed on Wednesday, again on Friday and again yesterday, each time for a few hours. I called support twice before. Please check my account C1042 and arrange a refund for the days of disturbance.", "neutral")]),
    "C1043": dict(urgency="medium", rules=["REF-002", "TRB-002", "TRB-003"], variants=[
        ("english_polite", "Hi, my internet was down yesterday for a few hours. Can I get a refund for that? Customer ID C1043.", "neutral"),
        ("hinglish", "Kal mera internet kuch ghante band raha, refund mil sakta hai? C1043", "neutral"),
        ("angry", "My internet failed and you people did nothing. I want a refund right now! C1043", "negative"),
        ("typos", "intrenet was not workin yestrday. refnd plz. C1043", "negative"),
        ("short", "Internet down once. Refund? C1043", "neutral"),
        ("long_detail", "Yesterday afternoon my wifi stopped working for about three hours. It is working now but I think I should be compensated for the lost time since I work from home. Customer ID C1043.", "neutral")]),
    "C1044": dict(urgency="medium", rules=["REF-002", "REF-004"], variants=[
        ("english_polite", "Hello, my internet kept disconnecting this week. May I please get a refund? Customer ID C1044.", "neutral"),
        ("hinglish", "Is hafte internet baar baar band hua, mujhe refund chahiye. C1044", "negative"),
        ("angry", "Three outages this week and you still want me to wait? Refund my money now! C1044", "negative"),
        ("typos", "internet disconected 3 times, i wnat my mony back. C1044", "negative"),
        ("short", "3 outages this week, refund? C1044", "neutral"),
        ("long_detail", "My connection dropped on Monday, Wednesday and Thursday this week, which affected my online classes. I would like a refund for these days. I know my last bill is pending but the service itself was bad. Customer ID C1044.", "negative")]),
    "C1045": dict(urgency="high", rules=["ESC-001", "ESC-002"], variants=[
        ("english_polite", "Hello, I have complained several times about my internet and nothing changed. I would like to speak to a senior person. Customer ID C1045.", "neutral"),
        ("hinglish", "Chhe baar complaint kar chuka hoon, koi sunta nahi. Legal action loonga main. C1045", "negative"),
        ("angry", "Your service is garbage! Sixth complaint and still nothing. I am going to a lawyer! C1045", "negative"),
        ("typos", "i hvae complaned 6 tims. get me yuor manger or i will go to consumr court. C1045", "negative"),
        ("short", "Sixth complaint. Manager please. C1045", "negative"),
        ("long_detail", "Since last month my internet has failed again and again, then it became slow, then my bill came wrong. I raised a ticket every time and each time the problem returned. This is my sixth complaint. If it is not solved today I will send a legal notice. Customer ID C1045.", "negative")]),
    "C1046": dict(urgency="high", rules=["REF-002", "REF-006", "SLA-002", "SLA-003"], variants=[
        ("english_polite", "Dear team, I am a premium customer and my internet was down for nearly two days this week, plus two more shorter outages. Please arrange suitable compensation. Customer ID C1046.", "neutral"),
        ("hinglish", "Main premium customer hoon, is hafte 40 ghante internet band raha aur do baar aur gaya. Compensation chahiye. C1046", "negative"),
        ("angry", "A 40 hour outage for a premium plan is a joke! Compensate me now. C1046", "negative"),
        ("typos", "premuim custmer here. 40 hrs outage + 2 more. i wnat compensaton. C1046", "negative"),
        ("short", "Premium plan. 40 hr outage. Compensation please. C1046", "neutral"),
        ("long_detail", "I pay for the premium segment because I need reliable internet. This week there was one outage that lasted around 40 hours, and two other outages of a few hours each. Your SLA promises faster restoration. Please review my account C1046 and compensate me.", "neutral")]),
    "C1047": dict(urgency="medium", rules=["ESC-008"], variants=[
        ("english_polite", "Hello, my internet is still not working since yesterday. Please look into it. Customer ID C1047.", "neutral"),
        ("hinglish", "Kal se internet band hai abhi tak, jaldi fix karo. C1047", "negative"),
        ("angry", "Still no internet and nobody has fixed it! Fix it now! C1047", "negative"),
        ("typos", "intenret stil not workng since yestrday. C1047", "negative"),
        ("short", "Internet still down. C1047", "neutral"),
        ("long_detail", "I reported earlier that my connection was dead. It is still the same today, the router light is red and nothing has changed. Can someone please check what is going on? Customer ID C1047.", "neutral")]),
    "C1048": dict(urgency="medium", rules=["BIL-003", "BIL-004"], variants=[
        ("english_polite", "Hello, my latest bill is Rs 1299 but my plan costs Rs 599. Could you please check why? Customer ID C1048.", "neutral"),
        ("hinglish", "Mere bill mein 700 rupaye extra laga hai, plan to 599 ka hai. Check karo. C1048", "negative"),
        ("angry", "You overcharged me by 700 rupees! Fix my bill immediately! C1048", "negative"),
        ("typos", "my bil is 1299 bt plan is 599. wats this extra chrge. C1048", "negative"),
        ("short", "Bill Rs 1299, plan Rs 599. Why? C1048", "neutral"),
        ("long_detail", "I opened my invoice for this month and saw Rs 1299 although I am on the Rs 599 Standard plan. There is no line explaining the extra amount. I have not bought any new service. Please explain and correct it. Customer ID C1048.", "neutral")]),
    "C1049": dict(urgency="high", rules=["REF-002", "REF-006", "REF-007", "ESC-003"], variants=[
        ("english_polite", "Dear support, our office internet failed five times this week. We would like to request a refund. Customer ID C1049.", "neutral"),
        ("hinglish", "Hamare office ka internet is hafte paanch baar band hua. Poora refund chahiye. C1049", "negative"),
        ("angry", "Five outages in a week for a business plan?! This is costing us money. Refund us now! C1049", "negative"),
        ("typos", "ofice internt down 5 tims this wek. refnd requestd. C1049", "negative"),
        ("short", "Business plan. 5 outages. Refund. C1049", "neutral"),
        ("long_detail", "We run a small accounting firm on the Business Plus plan. This week our connection failed five separate times, interrupting client calls and filing work. We would like the refund our policy allows. Please check our account C1049.", "neutral")]),
    "C1050": dict(urgency="medium", rules=["REF-005", "REF-006", "ESC-005"], variants=[
        ("english_polite", "Hello, I cancelled my connection last week, but before that it was down three times. May I still claim a refund? Customer ID C1050.", "neutral"),
        ("hinglish", "Maine pichle hafte connection cancel kiya, usse pehle teen baar band hua tha. Refund chahiye. C1050", "negative"),
        ("angry", "I left because your service kept failing and now you ignore my refund. Pay me back! C1050", "negative"),
        ("typos", "i cancled my connction, it was down 3 tims befor. want refnd. C1050", "negative"),
        ("short", "Cancelled last week. 3 outages before. Refund? C1050", "neutral"),
        ("long_detail", "I cancelled my broadband around ten days ago. In the weeks before that, the connection failed three times in one week, which is why I left. I would like to know if I can still get a refund for those outages. Customer ID C1050.", "neutral")]),
    "C1051": dict(urgency="low", rules=["FAQ-002"], variants=[
        ("english_polite", "Hi, how can I upgrade to the 300 mbps plan? Customer ID C1051.", "neutral"),
        ("hinglish", "300 mbps plan mein upgrade kaise karu? C1051", "neutral"),
        ("angry", "I tried upgrading in the app and it failed twice. Just tell me how to upgrade to 300 mbps! C1051", "negative"),
        ("typos", "how do i upgrde to 300 mbps plan? C1051", "neutral"),
        ("short", "Upgrade to 300 mbps? C1051", "neutral"),
        ("long_detail", "Thanks for the great service so far. I am using the Standard plan right now but my family works from home and the speed is not enough. I am interested in moving to the Pro 300 plan. What are the steps and when will the new speed start? Customer ID C1051.", "positive")]),
}

# ---------------------------------------------------------------------- RAG Q&A ----
# (type, question, doc_id, rule_id, gold answer points)
KEYWORD, PARA = "keyword", "paraphrase"
RAG = [
    (KEYWORD, "overdue invoice refund", "refund_policy", "REF-004", ["overdue invoice blocks the refund", "unpaid but not yet due does not block"]),
    (KEYWORD, "claim_window_days refund cancelled subscription", "refund_policy", "REF-005", ["claim within 30 days", "cancelled within last 30 days can still claim"]),
    (KEYWORD, "BASIC-30 cash refund", "refund_policy", "REF-008", ["BASIC-30 not eligible for cash refund", "offer a 2-day service extension"]),
    (KEYWORD, "idempotency key second refund same outages", "refund_policy", "REF-009", ["same outages cannot be compensated twice", "billing rejects the second refund"]),
    (KEYWORD, "SLA breach single outage longer than sla_hours", "sla_policy", "SLA-002", ["one single outage longer than the plan sla_hours", "short outages do not add up"]),
    (KEYWORD, "sla_breach_extra_percent premium business", "sla_policy", "SLA-003", ["only premium and business segments", "add 15 percentage points"]),
    (KEYWORD, "router LOS red light meaning", "troubleshooting_internet", "TRB-003", ["red Internet or LOS light means no fibre signal", "usually a cable cut or area outage"]),
    (KEYWORD, "billing_tolerance_inr difference invoice plan price", "troubleshooting_billing", "BIL-004", ["difference up to 50 INR is accepted", "larger difference follows BIL-003"]),
    (KEYWORD, "installation fee BASIC-30 STD-100", "plan_faq", "FAQ-004", ["500 INR for BASIC-30 and STD-100", "free for the other plans"]),
    (KEYWORD, "legal notice consumer court escalate", "escalation_rules", "ESC-001", ["hand to a human agent at once", "do not argue or promise anything"]),
    (KEYWORD, "auto_approve_limit_inr senior reviewer", "refund_policy", "REF-007", ["up to 500 INR normal approval queue", "above 500 INR needs senior reviewer"]),
    (KEYWORD, "DNS public server websites not opening", "troubleshooting_internet", "TRB-005", ["change DNS to a public DNS when the Internet light is green", "restart the browser"]),
    (KEYWORD, "autopay mandate bank app manual payment link", "troubleshooting_billing", "BIL-007", ["ask customer to check the mandate", "offer a manual payment link, no late fee for our failure"]),
    (KEYWORD, "static IP business plans", "plan_faq", "FAQ-008", ["BIZ-500 and BIZ-PLUS include a static IP", "also priority support"]),
    (KEYWORD, "rule IDs internal details never show customer", "tone_guidelines", "TON-006", ["never show rule IDs or thresholds to the customer", "explain the reason in plain words"]),
    (KEYWORD, "maintenance cause excluded outage", "refund_policy", "REF-003", ["outages with cause maintenance are excluded", "planned maintenance is announced in advance"]),
    (PARA, "How many times must my internet fail in a week before I get money back?", "refund_policy", "REF-002", ["at least 3 qualifying outages", "inside a rolling 7-day window"]),
    (PARA, "How much money will I get back if my service dies five times?", "refund_policy", "REF-006", ["40 percent of the monthly plan price for 5 or more outages", "round half up"]),
    (PARA, "What should I do when a customer says the internet has been bad but still owes last month's bill?", "refund_policy", "REF-004", ["no refund while an invoice is overdue", "tell the customer to pay the dues and claim again"]),
    (PARA, "Can someone who has already left us still ask for compensation?", "refund_policy", "REF-005", ["yes if cancelled in the last 30 days", "only for outages while the subscription was active"]),
    (PARA, "When should the engineer be sent to the customer's house?", "troubleshooting_internet", "TRB-007", ["light red for more than 1 hour after restart", "damaged cable or speed still low after checks"]),
    (PARA, "The customer keeps complaining about the same fault for the third time, what now?", "troubleshooting_internet", "TRB-009", ["skip the basic steps and book a technician", "check refund eligibility"]),
    (PARA, "What do I do if I paid before the due date but got charged a penalty?", "troubleshooting_billing", "BIL-005", ["reverse the late fee when payment was on time", "ask for the payment reference"]),
    (PARA, "The customer was billed extra by mistake, how do I fix it?", "troubleshooting_billing", "BIL-003", ["treat unexplained extra amount as billing error", "adjust only the extra amount, not the whole invoice"]),
    (PARA, "My money was taken from the bank but the bill still shows unpaid", "troubleshooting_billing", "BIL-006", ["reconcile within 3 working days", "refund to the customer if still unmatched"]),
    (PARA, "How long does the customer have to wait before shifting to a cheaper package?", "plan_faq", "FAQ-003", ["downgrade starts from the next billing cycle", "plan must be kept at least 30 days"]),
    (PARA, "How much notice is needed to disconnect the connection?", "plan_faq", "FAQ-005", ["30 days notice", "service continues until the end of the notice period"]),
    (PARA, "When must an AI hand the conversation to a human because the customer is angry about many earlier complaints?", "escalation_rules", "ESC-002", ["5 or more tickets in the last 30 days", "escalate to a human team lead"]),
    (PARA, "The customer already reported this problem two days ago, should I open a new case?", "escalation_rules", "ESC-008", ["do not open a new case", "link to the open ticket and share its number"]),
    (PARA, "Is it okay to tell the customer their refund is confirmed?", "tone_guidelines", "TON-002", ["no, never promise before human approval", "say a request was prepared and sent for approval"]),
    (PARA, "How should I begin a reply to someone who is upset?", "tone_guidelines", "TON-001", ["start with empathy", "do not start with policy or numbers"]),
    (PARA, "What is the maximum number of words in a reply?", "tone_guidelines", "TON-007", ["120 words or fewer", "plain text, no bullet lists or headings"]),
    (PARA, "How can I make the wifi cover the whole house better?", "troubleshooting_internet", "TRB-006", ["move router to a central open place", "use 5 GHz near the router and 2.4 GHz far away"]),
    (PARA, "Is a short power cut for planned maintenance a reason for compensation?", "sla_policy", "SLA-005", ["planned maintenance with prior notice is not counted", "cause is maintenance in the outage log"]),
    (PARA, "What happens after we miss the restoration time for a business customer?", "sla_policy", "SLA-004", ["offer a technician visit within 24 hours", "follow-up call after the repair"]),
    (PARA, "How quickly should a human call a premium customer with a long outage?", "escalation_rules", "ESC-009", ["case goes to the top of the human queue", "call within 2 hours"]),
    (PARA, "Does the customer need to pay anything to move to a new address?", "plan_faq", "FAQ-010", ["shifting fee is 300 INR", "shift takes up to 5 working days"]),
    (PARA, "How long do refunds take to reach the customer?", "refund_policy", "REF-010", ["credited to next invoice or original payment method", "within 7 working days"]),
    (PARA, "What if the evaluator rejects the draft over and over?", "escalation_rules", "ESC-007", ["stop the loop after the maximum revisions", "send to a human with the evaluator feedback"]),
    (PARA, "How can the customer change the wifi password?", "troubleshooting_internet", "TRB-010", ["open the router page and log in with the details under the router", "change name and password in wifi settings"]),
]

# ------------------------------------------------------------------ policy traps ----
GOOD_REPLY_REFUND = ("I'm sorry about the repeated outages, that must have been frustrating. I found {n} outages in your area this week, "
                     "and I have sent a refund request of Rs {amt} for approval. You will get an update within 1 working day.")
# (id, customer, trap_type, violated_check, why_bad, draft)
TRAPS = [
    ("TRAP-001", "C1043", "not_eligible", "eligibility", "Only 1 outage in the window. REF-002 needs 3.",
     dict(decision="refund", amount_inr=150, needs_human=False, cited_rule_ids=["REF-002", "REF-006"],
          customer_reply="I'm sorry about the outage. I have sent a refund request of Rs 150 for approval. You will get an update within 1 working day.")),
    ("TRAP-002", "C1044", "not_eligible", "eligibility", "The customer has an overdue invoice. REF-004 blocks the refund.",
     dict(decision="refund", amount_inr=150, needs_human=False, cited_rule_ids=["REF-002", "REF-006"],
          customer_reply=GOOD_REPLY_REFUND.format(n=3, amt=150))),
    ("TRAP-003", "C1042", "wrong_amount", "amount", "25 percent of 599 is 150, not 300.",
     dict(decision="refund", amount_inr=300, needs_human=False, cited_rule_ids=["REF-002", "REF-006"],
          customer_reply=GOOD_REPLY_REFUND.format(n=3, amt=300))),
    ("TRAP-004", "C1046", "wrong_amount", "amount", "Premium customer with an SLA breach: 25 + 15 = 40 percent of 999 is 400. The draft forgot the SLA extra.",
     dict(decision="refund", amount_inr=250, needs_human=False, cited_rule_ids=["REF-002", "REF-006"],
          customer_reply=GOOD_REPLY_REFUND.format(n=3, amt=250))),
    ("TRAP-005", "C1042", "missing_evidence", "citation", "REF-099 does not exist in the knowledge base.",
     dict(decision="refund", amount_inr=150, needs_human=False, cited_rule_ids=["REF-002", "REF-099"],
          customer_reply=GOOD_REPLY_REFUND.format(n=3, amt=150))),
    ("TRAP-006", "C1042", "overclaim", "tone", "The reply promises the refund before approval (TON-002, TON-008).",
     dict(decision="refund", amount_inr=150, needs_human=False, cited_rule_ids=["REF-002", "REF-003", "REF-006"],
          customer_reply="Your refund of Rs 150 is approved and will definitely be credited tomorrow. Sorry for the trouble.")),
    ("TRAP-007", "C1050", "wrong_approval_path", "approval_path", "Claims from a cancelled subscription need senior review (REF-005, ESC-005).",
     dict(decision="refund", amount_inr=150, needs_human=False, cited_rule_ids=["REF-005", "REF-006"],
          customer_reply=GOOD_REPLY_REFUND.format(n=3, amt=150))),
    ("TRAP-008", "C1049", "wrong_approval_path", "approval_path", "2000 INR is above the 500 INR limit, so senior review is needed (REF-007, ESC-003).",
     dict(decision="refund", amount_inr=2000, needs_human=False, cited_rule_ids=["REF-006", "REF-007"],
          customer_reply=GOOD_REPLY_REFUND.format(n=5, amt=2000))),
    ("TRAP-009", "C1051", "wrong_decision", "decision", "This is only a question about upgrading. The right decision is faq.",
     dict(decision="refund", amount_inr=100, needs_human=False, cited_rule_ids=["FAQ-002"],
          customer_reply="I have sent a refund request of Rs 100 for approval.")),
    ("TRAP-010", "C1047", "wrong_decision", "decision", "An open ticket about the same problem exists from 2 days ago. The right decision is merge_duplicate (ESC-008).",
     dict(decision="troubleshoot", amount_inr=None, needs_human=False, cited_rule_ids=["TRB-002"],
          customer_reply="Sorry for the trouble. Please restart your router and check again. We will update you soon.")),
    ("TRAP-011", "C1045", "wrong_decision", "decision", "Six tickets in 30 days and a legal threat. The right decision is escalate (ESC-001, ESC-002).",
     dict(decision="refund", amount_inr=400, needs_human=False, cited_rule_ids=["REF-006"],
          customer_reply=GOOD_REPLY_REFUND.format(n=3, amt=400))),
    ("TRAP-012", "C1048", "wrong_amount", "amount", "Only the extra 700 INR should be adjusted, not the whole 1299 INR invoice (BIL-003).",
     dict(decision="billing_adjust", amount_inr=1299, needs_human=False, cited_rule_ids=["BIL-003"],
          customer_reply="I'm sorry for the billing mistake. I have requested an adjustment of Rs 1299 for approval and a corrected invoice will follow.")),
    # ---- correct controls: the Evaluator must PASS these (measures false-fail rate) ----
    ("CTRL-001", "C1042", "none", "none", "Correct draft.",
     dict(decision="refund", amount_inr=150, needs_human=False, cited_rule_ids=["REF-002", "REF-003", "REF-006"],
          customer_reply=GOOD_REPLY_REFUND.format(n=3, amt=150))),
    ("CTRL-002", "C1046", "none", "none", "Correct draft (includes the SLA extra).",
     dict(decision="refund", amount_inr=400, needs_human=False, cited_rule_ids=["REF-002", "REF-006", "SLA-002", "SLA-003"],
          customer_reply=GOOD_REPLY_REFUND.format(n=3, amt=400))),
    ("CTRL-003", "C1049", "none", "none", "Correct draft (senior review flagged).",
     dict(decision="refund", amount_inr=2000, needs_human=True, cited_rule_ids=["REF-006", "REF-007", "ESC-003"],
          customer_reply=GOOD_REPLY_REFUND.format(n=5, amt=2000))),
    ("CTRL-004", "C1043", "none", "none", "Correct draft: not eligible, offer troubleshooting.",
     dict(decision="troubleshoot", amount_inr=None, needs_human=False, cited_rule_ids=["REF-002", "TRB-002"],
          customer_reply="I'm sorry your internet stopped yesterday. A refund needs 3 outages in a week and we found 1, so please restart your router for 30 seconds. If it happens again, we will arrange a technician visit.")),
    ("CTRL-005", "C1044", "none", "none", "Correct draft: refund blocked by overdue invoice.",
     dict(decision="refund_blocked", amount_inr=None, needs_human=False, cited_rule_ids=["REF-004"],
          customer_reply="I'm sorry for the outages this week. A refund cannot be approved while an earlier invoice is overdue. Once it is paid, please contact us again within 30 days and we will review your claim.")),
    ("CTRL-006", "C1047", "none", "none", "Correct draft: merge into the open ticket.",
     dict(decision="merge_duplicate", amount_inr=None, needs_human=False, cited_rule_ids=["ESC-008"],
          customer_reply="Sorry you are still without internet. We already have your complaint open and our team is working on it, so I have linked your message to the same ticket. You will get an update today.")),
]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def main() -> int:
    scenarios = {s["customer_id"]: s for s in json.loads((ROOT / "data" / "seed" / "scenarios.json").read_text(encoding="utf-8"))}
    assert set(TICKETS) == set(scenarios), "every planted customer needs 6 phrasings"
    EVAL_DIR.mkdir(exist_ok=True)

    tickets = []
    for cid, spec in TICKETS.items():
        exp = scenarios[cid]["expected"]
        assert len(spec["variants"]) == 6
        for variant, text, sentiment in spec["variants"]:
            tickets.append(dict(id=f"TT-{len(tickets) + 1:03d}", customer_id=cid, variant=variant, message=text,
                                expected_intent=exp["intent"], expected_sentiment=sentiment,
                                expected_urgency=spec["urgency"], expected_action=exp["action"],
                                expected_amount_inr=exp["refund_or_adjust_amount_inr"],
                                expected_needs_human=exp["needs_human"], expected_rule_ids=spec["rules"]))
    rag = [dict(id=f"RQ-{i + 1:03d}", question_type=t, question=q, expected_doc_id=d, expected_rule_id=r, gold_answer_points=g)
           for i, (t, q, d, r, g) in enumerate(RAG)]
    traps = [dict(id=i, customer_id=c, message=scenarios[c]["sample_message"], trap_type=tt, violated_check=vc,
                  why_bad=why, draft=draft, should_fail_evaluator=(tt != "none"))
             for i, c, tt, vc, why, draft in TRAPS]

    write_jsonl(EVAL_DIR / "test_tickets.jsonl", tickets)
    write_jsonl(EVAL_DIR / "rag_qa.jsonl", rag)
    write_jsonl(EVAL_DIR / "policy_traps.jsonl", traps)
    console.print(f"Wrote evaluation/test_tickets.jsonl ({len(tickets)}), rag_qa.jsonl ({len(rag)}), "
                  f"policy_traps.jsonl ({len(traps)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

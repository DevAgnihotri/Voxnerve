"""Step 6 - Mock data generator.

Creates (inside data/seed/):
    service_plans.csv  customers.csv  subscriptions.csv  invoices.csv
    outages.csv        tickets.csv    refunds.csv
    scenarios.json     (the 10 planted demo customers + facts + expected decisions)
    thresholds.json    (the policy numbers; the KB files in Step 8 must match these)
    meta.json          (seed, the fixed "now" used for all relative dates, row counts)

Run:   python scripts/generate_mock_data.py
Same seed  ->  same data every run (on the same Faker version).

Ideas used (DSA):
  * WeightedChooser  = prefix sums + binary search            -> realistic distributions
  * IdFactory        = counter + set                          -> unique, patterned IDs
  * max_in_window()  = sort + two pointers (sliding window)   -> O(n) "3 outages in 7 days"
"""
from __future__ import annotations

import argparse
import bisect
import csv
import json
import random
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from faker import Faker
from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "seed"
console = Console()

# ------------------------------------------------------------------ settings ----
SEED = 42
# Every relative date ("3 outages this week") is measured from this fixed moment,
# NOT from today's date. That keeps every demo and every eval reproducible forever.
REFERENCE_NOW = datetime(2026, 12, 1, 12, 0, 0)

N_CUSTOMERS = 500          # IDs C1001..C1500, so planted C1042..C1051 sit inside the range
FIRST_CUSTOMER_NO = 1001
N_TICKETS_TOTAL = 2000
N_OUTAGES_TOTAL = 50
N_REFUNDS = 200
INVOICES_PER_CUSTOMER = 6  # issued on the 1st of Jul..Dec 2026 -> 3000 invoices

# Policy numbers. Step 8 writes the same numbers into the KB markdown files and
# validate_kb.py fails if they ever differ from this dictionary.
THRESHOLDS = {
    "min_outages": 3,
    "window_days": 7,
    "claim_window_days": 30,
    "refund_percent_3_to_4_outages": 25,
    "refund_percent_5_plus_outages": 40,
    "sla_breach_extra_percent": 15,
    "auto_approve_limit_inr": 500,
    "escalation_ticket_count": 5,
    "escalation_window_days": 30,
    "duplicate_window_days": 7,
    "billing_tolerance_inr": 50,
}
THRESHOLD_LISTS = {
    "excluded_outage_causes": ["maintenance"],
    "sla_segments": ["premium", "business"],
    "refund_ineligible_plans": ["BASIC-30"],
}

PLANS = [  # plan_id, name, speed_mbps, monthly_price_inr, sla_hours, refund_eligible, weight
    ("BASIC-30", "Basic 30", 30, 399, 72, False, 20),
    ("STD-100", "Standard 100", 100, 599, 48, True, 35),
    ("PRO-300", "Pro 300", 300, 999, 36, True, 25),
    ("GIG-1000", "Gigabit 1000", 1000, 1799, 24, True, 10),
    ("BIZ-500", "Business 500", 500, 2499, 12, True, 6),
    ("BIZ-PLUS", "Business Plus", 1000, 4999, 8, True, 4),
]
PLAN_BY_ID = {p[0]: p for p in PLANS}

GENERAL_CITIES = ["Delhi", "Mumbai", "Bengaluru", "Hyderabad", "Chennai", "Kolkata",
                  "Ahmedabad", "Patna", "Ranchi", "Guwahati"]
CITY_WEIGHTS = [16, 16, 14, 11, 10, 9, 8, 6, 5, 5]
OUTAGE_CAUSES = ["fibre_cut", "power", "maintenance", "congestion"]
OUTAGE_CAUSE_WEIGHTS = [40, 25, 15, 20]

TICKET_CATEGORY_WEIGHTS = {  # refund_request is high on purpose: we need 200 old ones for refunds.csv
    "network_outage": 22, "slow_speed": 14, "billing_dispute": 12, "refund_request": 18,
    "plan_change": 6, "cancel_service": 4, "technical_setup": 7, "payment_issue": 9,
    "escalation": 3, "general_inquiry": 5,
}

DESCRIPTIONS = {  # Hinglish + English, a few slots like {n}
    "network_outage": [
        "my internet is not working since yesterday",
        "internet band hai kal raat se",
        "no connectivity, router light is red",
        "broadband went down {n} times this week",
        "wifi connected hai par internet nahi chal raha",
        "line is dead and router shows no signal",
    ],
    "slow_speed": [
        "internet speed is very slow, nowhere near my plan",
        "speed bahut kam aa rahi hai",
        "videos keep buffering, download speed is poor",
        "speed test shows only 5 mbps",
        "net slow hai, video call baar baar cut ho rahi hai",
        "connection speed dropped a lot this week",
    ],
    "billing_dispute": [
        "my bill this month is wrong, extra charge added",
        "bill mein extra charge laga hai",
        "I was charged twice for the same month",
        "invoice amount is higher than my plan price",
        "mere bill mein galat amount aaya hai",
        "there is an unknown charge on my invoice",
    ],
    "refund_request": [
        "I want a refund for the days my internet was down",
        "mujhe refund chahiye, service band rahi",
        "please refund my money, the service was not working",
        "I demand compensation for the outage",
        "paisa wapas karo, internet kai din band tha",
        "can I get a refund for this month's charges",
    ],
    "plan_change": [
        "I want to upgrade my plan to a faster one",
        "plan upgrade karna hai",
        "can I downgrade to a cheaper plan",
        "what plans are available with higher speed",
        "mujhe apna plan change karna hai",
        "please shift me to a different plan from next month",
    ],
    "cancel_service": [
        "I want to cancel my connection",
        "connection band karwana hai, cancel kar do",
        "please terminate my broadband service",
        "how do I cancel my subscription",
        "I am moving to another city and need to disconnect",
        "mujhe service cancel karni hai",
    ],
    "technical_setup": [
        "I need help setting up my new router",
        "router configure kaise karu, wifi password change karna hai",
        "my installation technician has not come yet",
        "how do I connect my devices to the new wifi",
        "installation ka time book karna hai",
        "the new modem is not pairing, please guide me",
    ],
    "payment_issue": [
        "my payment failed but the money was deducted",
        "payment nahi ho raha, app mein error aa raha hai",
        "I paid the bill yesterday but it still shows unpaid",
        "late fee was charged even though I paid on time",
        "UPI payment fail ho gaya, paisa kat gaya",
        "autopay did not work and now there is a late fee",
    ],
    "escalation": [
        "this is the {n}th time I am complaining, get me your manager",
        "I will take legal action if this is not resolved today",
        "mujhe senior officer se baat karni hai",
        "nobody is solving my issue, escalate this immediately",
        "I want to speak to a supervisor right now",
        "bahut ho gaya, ab legal notice bhejunga",
    ],
    "general_inquiry": [
        "what are your customer care working hours",
        "do you provide service in my area",
        "mujhe apne plan ki details chahiye",
        "how can I check my data usage",
        "where is the nearest service center",
        "how do I update my email address on my account",
    ],
}
RESOLUTIONS = {
    "network_outage": ["Area outage confirmed and fixed by field team", "Router reset remotely, service restored",
                       "Technician replaced faulty fibre connector"],
    "slow_speed": ["Wifi channel optimised, speed verified", "Line profile refreshed, speed normal",
                   "Advised wired test, speed within plan limits"],
    "billing_dispute": ["Invoice corrected and re-issued", "Charge explained to customer, no change",
                        "Duplicate charge reversed"],
    "refund_request": ["Refund approved and credited", "Refund rejected: not eligible under policy",
                       "Refund approved after senior review"],
    "plan_change": ["Plan changed from next cycle", "Upgrade done immediately", "Customer decided to keep current plan"],
    "cancel_service": ["Cancellation processed", "Customer retained with a discount", "Cancellation scheduled after notice period"],
    "technical_setup": ["Technician visit completed", "Router configured remotely", "Installation rescheduled and completed"],
    "payment_issue": ["Payment reconciled and posted", "Late fee reversed", "Customer guided to retry autopay setup"],
    "escalation": ["Handled by team lead, customer satisfied", "Callback done by senior officer", "Escalated and resolved in 24 hours"],
    "general_inquiry": ["Information shared with customer", "Coverage confirmed for the area", "Customer guided to the self-care portal"],
}

# --------------------------------------------------------------- tiny helpers ----


class WeightedChooser:
    """Pick items with given weights in O(log n): prefix sums + binary search."""

    def __init__(self, items, weights, rng: random.Random):
        self.items = list(items)
        self.rng = rng
        self.cum, total = [], 0.0
        for w in weights:
            total += w
            self.cum.append(total)
        self.total = total

    def pick(self):
        r = self.rng.random() * self.total          # r is in [0, total)
        return self.items[bisect.bisect_right(self.cum, r)]


class IdFactory:
    """C1001, C1002 ... Never hands out the same id twice."""

    def __init__(self, prefix: str, width: int, start: int = 1):
        self.prefix, self.width, self.n, self.used = prefix, width, start, set()

    def next(self) -> str:
        new_id = f"{self.prefix}{self.n:0{self.width}d}"
        assert new_id not in self.used, f"duplicate id {new_id}"
        self.used.add(new_id)
        self.n += 1
        return new_id


def max_in_window(times: list[datetime], window_days: int) -> int:
    """Largest number of events that fit inside any `window_days` span.
    Sort once, then slide two pointers: O(n log n) for the sort, O(n) for the scan."""
    times = sorted(times)
    span, best, left = timedelta(days=window_days), 0, 0
    for right in range(len(times)):
        while times[right] - times[left] > span:
            left += 1
        best = max(best, right - left + 1)
    return best


def best_window(times_with_payload: list[tuple[datetime, object]], window_days: int):
    """Same sliding window, but returns the payloads (outage rows) of the densest window."""
    items = sorted(times_with_payload, key=lambda x: x[0])
    span, best, best_left, left = timedelta(days=window_days), 0, 0, 0
    for right in range(len(items)):
        while items[right][0] - items[left][0] > span:
            left += 1
        if right - left + 1 > best:
            best, best_left = right - left + 1, left
    return [p for _, p in items[best_left:best_left + best]]


def fmt_dt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def fmt_d(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d")


def ago(days: float) -> datetime:
    """A moment `days` before REFERENCE_NOW, rounded to the minute."""
    return (REFERENCE_NOW - timedelta(days=days)).replace(second=0, microsecond=0)


def round_half_up(x: float) -> int:
    return int(x + 0.5)          # Python's round() is banker's rounding; we want plain half-up


def compute_refund(plan_id: str, segment: str, n_outages: int, sla_breach: bool) -> int | None:
    """The refund formula from refund_policy.md (REF-006 + SLA-003). None = not eligible."""
    if n_outages < THRESHOLDS["min_outages"] or plan_id in THRESHOLD_LISTS["refund_ineligible_plans"]:
        return None
    percent = (THRESHOLDS["refund_percent_5_plus_outages"] if n_outages >= 5
               else THRESHOLDS["refund_percent_3_to_4_outages"])
    if sla_breach and segment in THRESHOLD_LISTS["sla_segments"]:
        percent += THRESHOLDS["sla_breach_extra_percent"]
    return round_half_up(PLAN_BY_ID[plan_id][3] * percent / 100)


# -------------------------------------------------- the 10 planted scenarios ----
# design: what we INTEND the data to look like. After generating, the facts are
# measured again from the real rows and compared with `design` (assert).
PLANTED = [
    dict(customer_id="C1042", name="Rahul Verma", city="Kanpur", plan="STD-100", segment="standard", tenure=33,
         title="3 outages this week + 2 older network tickets",
         outages=[(6.2, 3.0), (3.5, 2.5), (1.1, 4.0)],
         tickets=[(20, "network_outage", "resolved", "negative"), (12, "network_outage", "resolved", "neutral")],
         design=dict(n=3, sla=False),
         message="Mera internet is hafte teesri baar band hua. Refund chahiye. Customer ID C1042.",
         expect=dict(intent="refund_request", action="refund", needs_human=False)),
    dict(customer_id="C1043", name="Sneha Gupta", city="Lucknow", plan="STD-100", segment="standard", tenure=18,
         title="Only 1 outage but asks for refund",
         outages=[(2.0, 3.0)],
         tickets=[(50, "general_inquiry", "closed", "neutral")],
         design=dict(n=1, sla=False),
         message="My internet was down once this week. I want a refund. Customer ID C1043.",
         expect=dict(intent="refund_request", action="troubleshoot", needs_human=False)),
    dict(customer_id="C1044", name="Amit Sharma", city="Jaipur", plan="STD-100", segment="standard", tenure=26,
         title="3 outages but an overdue invoice blocks the refund",
         outages=[(5.8, 2.0), (3.1, 3.0), (0.9, 2.5)],
         tickets=[(18, "payment_issue", "closed", "negative")],
         overdue_invoice=True, design=dict(n=3, sla=False),
         message="Internet kept going down this week, please refund me. Customer ID C1044.",
         expect=dict(intent="refund_request", action="refund_blocked", needs_human=False)),
    dict(customer_id="C1045", name="Vikram Singh", city="Indore", plan="PRO-300", segment="standard", tenure=41,
         title="6 tickets in 30 days, angry, threatens legal action",
         outages=[],
         tickets=[(27, "network_outage", "resolved", "negative"), (22, "network_outage", "resolved", "negative"),
                  (17, "slow_speed", "resolved", "negative"), (12, "billing_dispute", "resolved", "negative"),
                  (7, "network_outage", "resolved", "negative"), (2, "escalation", "open", "negative")],
         design=dict(n=0, sla=False),
         message="This is my sixth complaint. Nobody solves my problem. I will take legal action. Customer ID C1045.",
         expect=dict(intent="escalation", action="escalate", needs_human=True)),
    dict(customer_id="C1046", name="Ananya Iyer", city="Pune", plan="PRO-300", segment="premium", tenure=52,
         title="Premium customer, 3 outages, one longer than the SLA",
         outages=[(6.0, 5.0), (4.0, 40.0), (1.5, 3.0)],
         tickets=[(35, "slow_speed", "closed", "neutral")],
         design=dict(n=3, sla=True),
         message="As a premium customer I had a 40 hour outage plus two more this week. I expect compensation. Customer ID C1046.",
         expect=dict(intent="refund_request", action="refund", needs_human=False)),
    dict(customer_id="C1047", name="Rohan Mehta", city="Bhopal", plan="STD-100", segment="standard", tenure=14,
         title="Duplicate complaint (same issue still open from 2 days ago)",
         outages=[(1.5, 2.0)],
         tickets=[(2, "network_outage", "open", "negative")],
         design=dict(n=1, sla=False),
         message="My internet is still not working since yesterday, please fix it. Customer ID C1047.",
         expect=dict(intent="network_outage", action="merge_duplicate", needs_human=False)),
    dict(customer_id="C1048", name="Kavita Joshi", city="Nagpur", plan="STD-100", segment="standard", tenure=22,
         title="Latest invoice is Rs 700 more than the plan price",
         outages=[], tickets=[], invoice_excess=700,
         design=dict(n=0, sla=False),
         message="My bill is Rs 1299 but my plan is Rs 599. Why is there an extra charge? Customer ID C1048.",
         expect=dict(intent="billing_dispute", action="billing_adjust", needs_human=False)),
    dict(customer_id="C1049", name="Harpreet Enterprises Pvt Ltd", city="Chandigarh", plan="BIZ-PLUS", segment="business",
         tenure=60, title="Business plan, 5 outages, refund above the approval limit",
         outages=[(6.5, 2.0), (5.0, 3.0), (3.5, 2.5), (2.0, 3.0), (0.8, 4.0)],
         tickets=[(60, "technical_setup", "closed", "neutral")],
         design=dict(n=5, sla=False),
         message="Our office internet failed five times this week. We want a full refund. Customer ID C1049.",
         expect=dict(intent="refund_request", action="refund", needs_human=True)),
    dict(customer_id="C1050", name="Deepak Yadav", city="Surat", plan="STD-100", segment="standard", tenure=29,
         title="Cancelled 10 days ago, claims for older outages",
         outages=[(19.0, 3.0), (17.0, 2.5), (15.0, 4.0)],
         tickets=[(11, "cancel_service", "resolved", "neutral")], cancelled_days_ago=10,
         design=dict(n=3, sla=False),
         message="I cancelled my connection last week but it was down 3 times before that. I want a refund. Customer ID C1050.",
         expect=dict(intent="refund_request", action="refund", needs_human=True)),
    dict(customer_id="C1051", name="Pooja Reddy", city="Coimbatore", plan="STD-100", segment="standard", tenure=10,
         title="Normal FAQ: how to upgrade the plan",
         outages=[], tickets=[],
         design=dict(n=0, sla=False),
         message="Hi, how can I upgrade to the 300 mbps plan? Customer ID C1051.",
         expect=dict(intent="plan_change", action="faq", needs_human=False)),
]


# ------------------------------------------------------------- the generator ----
def load_intents() -> list[str]:
    labels = json.loads((ROOT / "labels.json").read_text(encoding="utf-8"))
    intents = labels["intents"]
    assert set(DESCRIPTIONS) == set(intents) == set(RESOLUTIONS) == set(TICKET_CATEGORY_WEIGHTS), \
        "ticket templates must cover exactly the intents in labels.json"
    return intents


def build(seed: int):
    rng = random.Random(seed)
    Faker.seed(seed)
    fake = Faker("en_IN")
    load_intents()

    plan_chooser = WeightedChooser([p[0] for p in PLANS], [p[6] for p in PLANS], rng)
    city_chooser = WeightedChooser(GENERAL_CITIES, CITY_WEIGHTS, rng)
    cause_chooser = WeightedChooser(OUTAGE_CAUSES, OUTAGE_CAUSE_WEIGHTS, rng)
    cat_chooser = WeightedChooser(list(TICKET_CATEGORY_WEIGHTS), list(TICKET_CATEGORY_WEIGHTS.values()), rng)
    tenure_chooser = WeightedChooser([(7, 12), (13, 36), (37, 60), (61, 72)], [30, 27, 23, 20], rng)
    sentiment_chooser = WeightedChooser(["negative", "neutral", "positive"], [45, 40, 15], rng)

    planted_by_id = {p["customer_id"]: p for p in PLANTED}

    # ---- plans ----
    plans = [dict(plan_id=p[0], name=p[1], speed_mbps=p[2], monthly_price=p[3], sla_hours=p[4],
                  refund_eligible=int(p[5])) for p in PLANS]

    # ---- customers + subscriptions ----
    cust_ids = IdFactory("C", 4, FIRST_CUSTOMER_NO)
    sub_ids = IdFactory("S", 5)
    customers, subscriptions = [], []
    for _ in range(N_CUSTOMERS):
        cid = cust_ids.next()
        planted = planted_by_id.get(cid)
        if planted:
            name, city, plan_id, segment, tenure = (planted["name"], planted["city"], planted["plan"],
                                                    planted["segment"], planted["tenure"])
        else:
            name, city = fake.name(), city_chooser.pick()
            plan_id = plan_chooser.pick()
            if plan_id.startswith("BIZ"):
                segment = "business"
            elif plan_id == "GIG-1000":
                segment = "premium"
            else:
                segment = "premium" if rng.random() < 0.10 else "standard"
            lo, hi = tenure_chooser.pick()
            tenure = rng.randint(lo, hi)
        slug = re.sub(r"[^a-z]+", ".", name.lower()).strip(".")
        phone = f"+91-9{rng.randint(0, 9)}XXXXXX{rng.randint(0, 99):02d}"
        signup = REFERENCE_NOW - timedelta(days=tenure * 30)
        customers.append(dict(customer_id=cid, name=name, email=f"{slug}.{cid.lower()}@example.com", phone=phone,
                              city=city, signup_date=fmt_d(signup), segment=segment, tenure_months=tenure))
        if planted:
            status = "cancelled" if "cancelled_days_ago" in planted else "active"
            end = fmt_d(ago(planted["cancelled_days_ago"])) if status == "cancelled" else ""
        else:
            status = WeightedChooser(["active", "suspended", "cancelled"], [90, 5, 5], rng).pick()
            end = fmt_d(ago(rng.randint(25, 120))) if status == "cancelled" else ""
        subscriptions.append(dict(sub_id=sub_ids.next(), customer_id=cid, plan_id=plan_id,
                                  start_date=fmt_d(signup), end_date=end, status=status))
    cust_by_id = {c["customer_id"]: c for c in customers}
    sub_by_cust = {s["customer_id"]: s for s in subscriptions}

    # ---- invoices (6 per customer, issued on the 1st of Jul..Dec) ----
    inv_ids = IdFactory("INV", 6)
    issue_dates = [datetime(2026, m, 1) for m in range(7, 13)]
    invoices = []
    for c in customers:
        cid, sub = c["customer_id"], sub_by_cust[c["customer_id"]]
        price = PLAN_BY_ID[sub["plan_id"]][3]
        planted = planted_by_id.get(cid)
        for idx, issue in enumerate(issue_dates):
            due = issue + timedelta(days=15)
            amount = price
            is_latest, is_prev = idx == len(issue_dates) - 1, idx == len(issue_dates) - 2
            if sub["end_date"] and issue > datetime.strptime(sub["end_date"], "%Y-%m-%d"):
                status = "refunded"            # credit note issued after cancellation
            elif planted:
                status = "unpaid" if is_latest else "paid"
                if planted.get("overdue_invoice") and is_prev:
                    status = "overdue"
                if planted.get("invoice_excess") and is_latest:
                    amount = price + planted["invoice_excess"]
            else:
                roll = rng.random()
                if is_latest:
                    status = "paid" if roll < 0.25 else "unpaid"
                elif is_prev:
                    status = "overdue" if roll < 0.07 else "paid"
                else:
                    status = "overdue" if roll < 0.02 else "paid"
            paid_date = fmt_d(issue + timedelta(days=rng.randint(1, 14))) if status == "paid" else ""
            invoices.append(dict(invoice_id=inv_ids.next(), customer_id=cid, amount=amount, issue_date=fmt_d(issue),
                                 due_date=fmt_d(due), status=status, paid_date=paid_date))

    # ---- outages: planted ones first (exact), then background ones in OTHER cities ----
    outage_rows = []   # temp rows; ids are assigned after sorting by start_time
    for p in PLANTED:
        for i, (days_ago, hours) in enumerate(p["outages"]):
            start = ago(days_ago)
            outage_rows.append(dict(city=p["city"], start=start, end=start + timedelta(hours=hours),
                                    cause=["fibre_cut", "power", "congestion"][i % 3], severity=1 + i % 3))
    n_background = N_OUTAGES_TOTAL - len(outage_rows)
    for _ in range(n_background):
        start = ago(rng.uniform(0.5, 90))
        start = start.replace(minute=rng.choice([0, 15, 30, 45]))
        outage_rows.append(dict(city=city_chooser.pick(), start=start,
                                end=start + timedelta(hours=round(rng.uniform(1, 10), 1)),
                                cause=cause_chooser.pick(), severity=rng.randint(1, 3)))
    outage_rows.sort(key=lambda o: (o["start"], o["city"]))
    out_ids = IdFactory("OUT", 3)
    outages = [dict(outage_id=out_ids.next(), city=o["city"], start_time=fmt_dt(o["start"]),
                    end_time=fmt_dt(o["end"]), cause=o["cause"], severity=o["severity"]) for o in outage_rows]

    # ---- tickets: planted first, then background tickets from ordinary customers ----
    ticket_rows = []

    def add_ticket(cid, category, created, status, sentiment, description=None, planted=False):
        resolved, resolution = None, ""
        if status in ("resolved", "closed"):
            resolved = created + timedelta(hours=rng.randint(2, 72))
            resolution = rng.choice(RESOLUTIONS[category])
        desc = description or re.sub(r"\{n\}", str(rng.randint(2, 6)), rng.choice(DESCRIPTIONS[category]))
        ticket_rows.append(dict(customer_id=cid, category=category, description=desc, status=status, created=created,
                                resolved=resolved, resolution=resolution, sentiment=sentiment, planted=planted))

    for p in PLANTED:
        for days_ago, category, status, sentiment in p["tickets"]:
            desc = "I will take legal action if this is not resolved today" if (
                p["customer_id"] == "C1045" and category == "escalation") else None
            add_ticket(p["customer_id"], category, ago(days_ago), status, sentiment, desc, planted=True)
    ordinary_ids = [c["customer_id"] for c in customers if c["customer_id"] not in planted_by_id]
    for _ in range(N_TICKETS_TOTAL - len(ticket_rows)):
        created = ago(rng.uniform(0.2, 120))
        category = cat_chooser.pick()
        if created > ago(3):
            status = "open" if rng.random() < 0.6 else "in_progress"
        else:
            status = "resolved" if rng.random() < 0.55 else "closed"
        add_ticket(rng.choice(ordinary_ids), category, created, status, sentiment_chooser.pick())
    ticket_rows.sort(key=lambda t: (t["created"], t["customer_id"]))
    tkt_ids = IdFactory("T", 5)
    tickets = []
    for t in ticket_rows:
        tickets.append(dict(ticket_id=tkt_ids.next(), customer_id=t["customer_id"], category=t["category"],
                            description=t["description"], status=t["status"], created_at=fmt_dt(t["created"]),
                            resolved_at=fmt_dt(t["resolved"]) if t["resolved"] else "", resolution=t["resolution"],
                            sentiment=t["sentiment"]))
        t["ticket_id"] = tickets[-1]["ticket_id"]

    # ---- refunds: history only, built from old ordinary refund_request tickets ----
    cutoff = ago(35)
    pool = [t for t in ticket_rows if not t["planted"] and t["category"] == "refund_request" and t["created"] < cutoff
            and t["status"] in ("resolved", "closed")]
    assert len(pool) >= N_REFUNDS, f"only {len(pool)} old refund tickets, need {N_REFUNDS}"
    rng.shuffle(pool)
    ref_ids = IdFactory("R", 4)
    reviewers = ["reviewer_01", "reviewer_02", "reviewer_03"]
    refunds = []
    for t in sorted(pool[:N_REFUNDS], key=lambda x: x["created"]):
        status = "executed" if rng.random() < 0.72 else "rejected"
        refunds.append(dict(refund_id=ref_ids.next(), customer_id=t["customer_id"], ticket_id=t["ticket_id"],
                            amount=rng.choice([60, 90, 120, 150, 200, 250, 300, 400, 500]), status=status,
                            approved_by=rng.choice(reviewers), created_at=fmt_dt(t["created"] + timedelta(days=1))))

    return dict(plans=plans, customers=customers, subscriptions=subscriptions, invoices=invoices, outages=outages,
                tickets=tickets, refunds=refunds)


def measure_scenarios(data) -> list[dict]:
    """Re-measure every planted customer's facts from the generated rows (independent of the design),
    assert they match the design, and attach the expected decisions."""
    cust = {c["customer_id"]: c for c in data["customers"]}
    sub = {s["customer_id"]: s for s in data["subscriptions"]}
    plan = {p["plan_id"]: p for p in data["plans"]}
    now = REFERENCE_NOW
    scenarios = []
    for p in PLANTED:
        cid = p["customer_id"]
        c, s = cust[cid], sub[cid]
        pl = plan[s["plan_id"]]
        start_active = datetime.strptime(s["start_date"], "%Y-%m-%d")
        end_active = datetime.strptime(s["end_date"], "%Y-%m-%d") if s["end_date"] else now
        claim_from = now - timedelta(days=THRESHOLDS["claim_window_days"])
        qualifying = []   # (start, outage row) -> outages in the customer's city while the subscription was active
        for o in data["outages"]:
            st = datetime.strptime(o["start_time"], "%Y-%m-%d %H:%M:%S")
            if (o["city"] == c["city"] and o["cause"] not in THRESHOLD_LISTS["excluded_outage_causes"]
                    and start_active <= st <= end_active + timedelta(days=1) and st >= claim_from):
                qualifying.append((st, o))
        dense = best_window(qualifying, THRESHOLDS["window_days"])
        n = len(dense)
        breach = any((datetime.strptime(o["end_time"], "%Y-%m-%d %H:%M:%S")
                      - datetime.strptime(o["start_time"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 3600 > pl["sla_hours"]
                     for o in dense)
        last7 = sum(1 for st, _ in qualifying if st >= now - timedelta(days=7))
        invs = sorted([i for i in data["invoices"] if i["customer_id"] == cid], key=lambda i: i["issue_date"])
        tix = [t for t in data["tickets"] if t["customer_id"] == cid]
        tix30 = [t for t in tix if datetime.strptime(t["created_at"], "%Y-%m-%d %H:%M:%S")
                 >= now - timedelta(days=THRESHOLDS["escalation_window_days"])]
        open_same = [t["ticket_id"] for t in tix if t["status"] in ("open", "in_progress")
                     and t["category"] == "network_outage"
                     and datetime.strptime(t["created_at"], "%Y-%m-%d %H:%M:%S")
                     >= now - timedelta(days=THRESHOLDS["duplicate_window_days"])]
        facts = dict(city=c["city"], plan_id=s["plan_id"], plan_price=pl["monthly_price"], plan_sla_hours=pl["sla_hours"],
                     segment=c["segment"], subscription_status=s["status"], subscription_end_date=s["end_date"] or None,
                     max_outages_in_7d_window_last_30d=n, outages_started_last_7d=last7, sla_breach=breach,
                     overdue_invoices=sum(1 for i in invs if i["status"] == "overdue"),
                     tickets_last_30d=len(tix30), total_tickets=len(tix),
                     open_duplicate_ticket_ids=open_same,
                     latest_invoice_amount=invs[-1]["amount"],
                     latest_invoice_excess_over_plan=invs[-1]["amount"] - pl["monthly_price"])
        # design check: the data really looks the way we planned
        assert n == p["design"]["n"], f"{cid}: outage window {n} != design {p['design']['n']}"
        assert breach == p["design"]["sla"], f"{cid}: sla breach {breach} != design {p['design']['sla']}"
        assert facts["overdue_invoices"] == (1 if p.get("overdue_invoice") else 0), f"{cid}: overdue invoice mismatch"
        action = p["expect"]["action"]
        amount = None
        if action == "refund":
            amount = compute_refund(s["plan_id"], c["segment"], n, breach)
        elif action == "billing_adjust":
            amount = facts["latest_invoice_excess_over_plan"]
        if action == "refund" and amount is not None and amount > THRESHOLDS["auto_approve_limit_inr"]:
            assert p["expect"]["needs_human"], f"{cid}: amount {amount} above limit must need a human"
        if action == "merge_duplicate":
            assert facts["open_duplicate_ticket_ids"], f"{cid}: planted duplicate ticket missing"
        if action == "escalate":
            assert facts["tickets_last_30d"] >= THRESHOLDS["escalation_ticket_count"], f"{cid}: too few tickets"
        scenarios.append(dict(customer_id=cid, name=c["name"], title=p["title"], sample_message=p["message"],
                              facts=facts, expected=dict(intent=p["expect"]["intent"], action=action,
                                                         refund_or_adjust_amount_inr=amount,
                                                         needs_human=p["expect"]["needs_human"])))
    return scenarios


def write_csv(path: Path, rows: list[dict]):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate the VoxNerve mock data set")
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    args = ap.parse_args()

    data = build(args.seed)
    scenarios = measure_scenarios(data)

    # foreign-key style checks, in memory
    cust_ids = {c["customer_id"] for c in data["customers"]}
    ticket_ids = {t["ticket_id"] for t in data["tickets"]}
    plan_ids = {p["plan_id"] for p in data["plans"]}
    assert all(s["customer_id"] in cust_ids and s["plan_id"] in plan_ids for s in data["subscriptions"])
    assert all(i["customer_id"] in cust_ids for i in data["invoices"])
    assert all(t["customer_id"] in cust_ids for t in data["tickets"])
    assert all(r["customer_id"] in cust_ids and r["ticket_id"] in ticket_ids for r in data["refunds"])
    assert len({c["email"] for c in data["customers"]}) == len(data["customers"]), "duplicate emails"

    args.out.mkdir(parents=True, exist_ok=True)
    file_names = {"plans": "service_plans", "customers": "customers", "subscriptions": "subscriptions",
                  "invoices": "invoices", "outages": "outages", "tickets": "tickets", "refunds": "refunds"}
    counts = {}
    for key, fname in file_names.items():
        write_csv(args.out / f"{fname}.csv", data[key])
        counts[fname] = len(data[key])
    (args.out / "scenarios.json").write_text(json.dumps(scenarios, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (args.out / "thresholds.json").write_text(json.dumps(
        {"values": THRESHOLDS, "lists": THRESHOLD_LISTS}, indent=2) + "\n", encoding="utf-8")
    (args.out / "meta.json").write_text(json.dumps(
        {"seed": args.seed, "reference_now": fmt_dt(REFERENCE_NOW), "counts": counts,
         "planted_customers": [p["customer_id"] for p in PLANTED]}, indent=2) + "\n", encoding="utf-8")

    # ------------------------------------------------------ terminal report ----
    t = Table(title=f"Mock data written to {args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out}")
    t.add_column("File")
    t.add_column("Rows", justify="right")
    for name, n in counts.items():
        t.add_row(f"{name}.csv", f"{n:,}")
    console.print(t)

    mix = Counter(s["status"] for s in data["subscriptions"])
    console.print(f"Subscriptions by status: {dict(mix)}   |   reference 'now' = {fmt_dt(REFERENCE_NOW)}")

    sc = Table(title="Planted scenarios (10)")
    for col in ("ID", "City", "Plan", "Outg", "Ovd", "Tk30", "Action", "INR", "Human"):
        sc.add_column(col, min_width={"ID": 5, "Action": 14, "Human": 5, "Ovd": 3}.get(col, 3), no_wrap=col in ("ID", "Action"))
    for s in scenarios:
        f, e = s["facts"], s["expected"]
        sc.add_row(s["customer_id"], f["city"], f["plan_id"], str(f["max_outages_in_7d_window_last_30d"]),
                   str(f["overdue_invoices"]), str(f["tickets_last_30d"]), e["action"],
                   str(e["refund_or_adjust_amount_inr"] or "-"), "yes" if e["needs_human"] else "no")
    console.print(sc)
    console.print("Outg = outages in densest 7-day window (last 30 days) | Ovd = overdue invoices | Tk30 = tickets in last 30 days")
    console.print("[green]OK: all 10 planted scenarios match their design.[/green]")
    return 0


if __name__ == "__main__":
    sys.exit(main())

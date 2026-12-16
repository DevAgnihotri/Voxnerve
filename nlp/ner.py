"""Step 12 - Entity extraction ("NER"): pull customer id, ticket id, city, plan, amount, dates, durations out of text.

Three tools, each used where it is the best fit:
  1) REGEX            for things with a fixed shape      (C1042, T01973, Rs 500, 3 din se, 12/11/2026)
  2) AHO-CORASICK     for a known LIST of words          (all city names, all plan names) in ONE pass over the text
  3) NER MODEL        (optional, off by default)         for names / organisations we have no list for

Why Aho-Corasick and not "for city in cities: if city in text"?
  The loop costs (number of cities x text length). Aho-Corasick builds a trie of all the words once, adds "failure
  links" (where to jump after a mismatch, like KMP), and then reads the text a single time: O(text length + matches),
  no matter whether the list has 10 or 10,000 words.
"""
from __future__ import annotations

import csv
import re
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class AhoCorasick:
    """Multi-pattern string search. Usage: ac = AhoCorasick(); ac.add("pune", "Pune"); ac.build(); ac.search(text)."""

    def __init__(self) -> None:
        # trie stored as parallel lists: goto[node] = {char: next_node}, fail[node] = fallback node, out[node] = payloads
        self.goto: list[dict[str, int]] = [{}]
        self.fail: list[int] = [0]
        self.out: list[list[tuple[int, object]]] = [[]]      # (pattern length, payload)
        self._built = False

    def add(self, pattern: str, payload: object) -> None:
        node = 0
        for ch in pattern.lower():
            if ch not in self.goto[node]:
                self.goto.append({})
                self.fail.append(0)
                self.out.append([])
                self.goto[node][ch] = len(self.goto) - 1
            node = self.goto[node][ch]
        self.out[node].append((len(pattern), payload))
        self._built = False

    def build(self) -> None:
        """Breadth-first walk to fill the failure links (the 'where do I jump on a mismatch' table)."""
        queue = deque(self.goto[0].values())
        while queue:
            node = queue.popleft()
            for ch, child in self.goto[node].items():
                f = self.fail[node]
                while f and ch not in self.goto[f]:
                    f = self.fail[f]
                self.fail[child] = self.goto[f].get(ch, 0) if self.goto[f].get(ch, 0) != child else 0
                self.out[child] = self.out[child] + self.out[self.fail[child]]    # inherit matches of the fallback node
                queue.append(child)
        self._built = True

    def search(self, text: str) -> list[tuple[int, int, object]]:
        """Return (start, end, payload) for every match, using ONE pass over the text."""
        if not self._built:
            self.build()
        text, node, found = text.lower(), 0, []
        for i, ch in enumerate(text):
            while node and ch not in self.goto[node]:
                node = self.fail[node]
            node = self.goto[node].get(ch, 0)
            for length, payload in self.out[node]:
                found.append((i - length + 1, i + 1, payload))
        return found


def _word_boundary_ok(text: str, start: int, end: int) -> bool:
    """A match only counts if it is a whole word ('pune' inside 'opuned' must not match)."""
    before = text[start - 1] if start > 0 else " "
    after = text[end] if end < len(text) else " "
    return not before.isalnum() and not after.isalnum()


def _read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


# ---------- regexes (compiled once) ----------
RE_CUSTOMER = re.compile(r"\bC\d{4,6}\b", re.I)
RE_TICKET = re.compile(r"\bT\d{4,7}\b", re.I)
RE_AMOUNT = re.compile(r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)|([\d,]+(?:\.\d+)?)\s*(?:rupees|rupaye|rupay|rs\b|inr\b)", re.I)
RE_DATE_NUM = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\b|\b(\d{4})-(\d{2})-(\d{2})\b")
RE_DATE_WORD = re.compile(r"\b(today|yesterday|tonight|kal|aaj|parso|last night|last week|this week|this morning|"
                          r"since (?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:mon|tues|wednes|thurs|fri|satur|sun)day|"
                          r"pichle hafte|is hafte|kal raat|subah se)\b", re.I)
RE_DURATION = re.compile(r"\b(\d+|one|two|three|four|five|six|do|teen|char|paanch)\s*(hours?|hrs?|ghante|ghanta|days?|din|weeks?|hafte|hafta|months?|mahine)\b", re.I)
NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "do": 2, "teen": 3, "char": 4, "paanch": 5}
UNIT_DAYS = {"hour": 1 / 24, "hours": 1 / 24, "hr": 1 / 24, "hrs": 1 / 24, "ghante": 1 / 24, "ghanta": 1 / 24, "day": 1, "days": 1,
             "din": 1, "week": 7, "weeks": 7, "hafte": 7, "hafta": 7, "month": 30, "months": 30, "mahine": 30}


class EntityExtractor:
    """Build once (loads cities + plans from the seed CSVs), then call extract(text) as often as you like."""

    def __init__(self, seed_dir: Path | None = None, ner_model: str = "") -> None:
        seed = Path(seed_dir) if seed_dir else ROOT / "data" / "seed"
        self.ac = AhoCorasick()
        cities = sorted({r["city"] for r in _read_csv(seed / "customers.csv")})
        for city in cities:
            self.ac.add(city, ("city", city))
        for plan in _read_csv(seed / "service_plans.csv"):
            self.ac.add(plan["plan_id"], ("plan", plan["plan_id"]))
            self.ac.add(plan["name"], ("plan", plan["plan_id"]))
        # words people actually use for a plan (not in the CSV): speed phrases and tier words
        for phrase, tag in [("gigabit", "GIG-1000"), ("1 gbps", "GIG-1000"), ("1gbps", "GIG-1000"), ("1000 mbps", "GIG-1000"),
                            ("300 mbps", "PRO-300"), ("100 mbps", "STD-100"), ("30 mbps", "BASIC-30"), ("500 mbps", "BIZ-500"),
                            ("business plus", "BIZ-PLUS"), ("basic plan", "BASIC-30"), ("standard plan", "STD-100"),
                            ("premium plan", "PRO-300")]:
            self.ac.add(phrase, ("plan", tag))
        self.ac.build()
        self.n_cities, self.ner_pipe = len(cities), None
        if ner_model:
            try:
                from transformers import pipeline
                self.ner_pipe = pipeline("token-classification", model=ner_model, aggregation_strategy="simple", device=-1)
            except Exception as exc:                          # noqa: BLE001 - optional feature, never crash
                print(f"[ner] WARNING: NER model {ner_model!r} could not be loaded ({exc}); continuing without it.")

    def extract(self, text: str) -> dict:
        low = text.lower()
        cities, plans = [], []
        for start, end, (kind, value) in self.ac.search(text):
            if not _word_boundary_ok(low, start, end):
                continue
            target = cities if kind == "city" else plans
            if value not in target:
                target.append(value)
        amounts = []
        for m in RE_AMOUNT.finditer(text):
            raw = (m.group(1) or m.group(2)).replace(",", "")
            try:
                amounts.append(float(raw))
            except ValueError:
                pass
        durations = []
        for m in RE_DURATION.finditer(text):
            n = m.group(1).lower()
            n = NUM_WORDS.get(n) or (int(n) if n.isdigit() else None)
            if n:
                durations.append({"text": m.group(0), "days": round(n * UNIT_DAYS[m.group(2).lower()], 3)})
        dates = [m.group(0) for m in RE_DATE_WORD.finditer(text)] + [m.group(0) for m in RE_DATE_NUM.finditer(text)]
        out = {
            "customer_id": next((m.group(0).upper() for m in RE_CUSTOMER.finditer(text)), None),
            "ticket_ids": sorted({m.group(0).upper() for m in RE_TICKET.finditer(text)}),
            "cities": cities, "plans": plans, "amounts_inr": amounts, "dates": dates, "durations": durations,
            "other": [],
        }
        if self.ner_pipe is not None:
            for ent in self.ner_pipe(text):
                if ent["entity_group"] in ("PER", "ORG", "LOC", "MISC") and ent["score"] > 0.8:
                    out["other"].append({"text": ent["word"], "type": ent["entity_group"]})
        return out

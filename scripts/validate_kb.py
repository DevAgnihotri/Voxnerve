"""Step 8 - Validate the knowledge-base markdown files.

Checks:
  1. every file has valid front-matter (doc_id, title, category, version, effective_date, owner)
  2. every rule is a heading like  "### REF-003 Title"  with the right prefix, unique IDs, no gaps
  3. the 'Policy thresholds' tables match data/seed/thresholds.json exactly (both directions)
  4. the SLA table and the plans table match data/seed/service_plans.csv
  5. every rule has a body (so the chunker in Step 14 never creates an empty chunk)

Run:  python scripts/validate_kb.py
"""
from __future__ import annotations

import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
KB_DIR = ROOT / "data" / "knowledge_base"
SEED = ROOT / "data" / "seed"
console = Console()

EXPECTED_FILES = {            # file name -> (doc_id, rule prefix)
    "refund_policy.md": ("refund_policy", "REF"),
    "sla_policy.md": ("sla_policy", "SLA"),
    "troubleshooting_internet.md": ("troubleshooting_internet", "TRB"),
    "troubleshooting_billing.md": ("troubleshooting_billing", "BIL"),
    "plan_faq.md": ("plan_faq", "FAQ"),
    "escalation_rules.md": ("escalation_rules", "ESC"),
    "tone_guidelines.md": ("tone_guidelines", "TON"),
}
FRONT_KEYS = ["doc_id", "title", "category", "version", "effective_date", "owner"]
RULE_HEADING = re.compile(r"^###\s+([A-Z]{3})-(\d{3})\s+(.+?)\s*$", re.M)


def parse_front_matter(text: str) -> dict | None:
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None
    out = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def parse_tables(text: str) -> list[tuple[list[str], list[list[str]]]]:
    """Find every markdown table: returns (header cells, row cells) for each."""
    tables, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s\-:|]+\|\s*$", lines[i + 1]):
            header = [c.strip() for c in lines[i].strip().strip("|").split("|")]
            rows, j = [], i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            tables.append((header, rows))
            i = j
        else:
            i += 1
    return tables


def rule_sections(text: str):
    """Yield (rule_id, title, body) for each '### XXX-000 Title' section (body runs to the next heading)."""
    matches = list(RULE_HEADING.finditer(text))
    for idx, m in enumerate(matches):
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        nxt = re.search(r"^#{1,2}\s", text[m.end():end], re.M)       # a ## or # heading also ends the section
        body = text[m.end(): m.end() + nxt.start()] if nxt else text[m.end():end]
        yield f"{m.group(1)}-{m.group(2)}", m.group(3), body.strip()


def main() -> int:
    problems: list[str] = []
    thresholds = json.loads((SEED / "thresholds.json").read_text(encoding="utf-8"))["values"]
    plans = {r["plan_id"]: r for r in csv.DictReader((SEED / "service_plans.csv").open(encoding="utf-8"))}

    summary = Table(title="Knowledge base files")
    for col in ("File", "doc_id", "Rules", "Words/rule (min-max)", "Threshold rows", "Status"):
        summary.add_column(col)
    all_rule_ids: dict[str, str] = {}
    kb_thresholds: dict[str, str] = {}

    for fname, (doc_id, prefix) in EXPECTED_FILES.items():
        path = KB_DIR / fname
        file_problems: list[str] = []
        if not path.exists():
            problems.append(f"{fname}: file is missing")
            summary.add_row(fname, doc_id, "-", "-", "-", "[red]MISSING[/red]")
            continue
        text = path.read_text(encoding="utf-8")

        # 1) front-matter
        fm = parse_front_matter(text)
        if fm is None:
            file_problems.append("no front-matter block (--- ... ---) at the top")
        else:
            for k in FRONT_KEYS:
                if not fm.get(k):
                    file_problems.append(f"front-matter key missing: {k}")
            if fm.get("doc_id") and fm["doc_id"] != doc_id:
                file_problems.append(f"doc_id is {fm['doc_id']!r}, expected {doc_id!r}")
            try:
                datetime.strptime(fm.get("effective_date", ""), "%Y-%m-%d")
            except ValueError:
                file_problems.append("effective_date must look like 2026-01-01")

        # 2) rules
        rules = list(rule_sections(text))
        numbers = []
        words = []
        for rid, title, body in rules:
            if not rid.startswith(prefix + "-"):
                file_problems.append(f"{rid}: wrong prefix, this file must use {prefix}-")
            if rid in all_rule_ids:
                file_problems.append(f"{rid}: duplicate rule id (also in {all_rule_ids[rid]})")
            all_rule_ids[rid] = fname
            numbers.append(int(rid.split("-")[1]))
            n_words = len(re.findall(r"\w+", body))
            words.append(n_words)
            if n_words < 12:
                file_problems.append(f"{rid}: rule body is too short ({n_words} words)")
        if not rules:
            file_problems.append("no rules found (headings must look like '### REF-001 Title')")
        elif numbers != list(range(1, len(numbers) + 1)):
            file_problems.append(f"rule numbers must run 001, 002, 003 ... without gaps, found {numbers}")

        # 3) threshold tables
        n_thr = 0
        for header, rows in parse_tables(text):
            if header[:2] == ["key", "value"]:
                for r in rows:
                    key, value = r[0], r[1]
                    if key in kb_thresholds:
                        file_problems.append(f"threshold {key} appears twice in the knowledge base")
                    kb_thresholds[key] = value
                    n_thr += 1

            # 4) SLA table + plans table
            if header[:2] == ["plan_id", "sla_hours"]:
                for r in rows:
                    if r[0] not in plans or int(r[1]) != int(plans[r[0]]["sla_hours"]):
                        file_problems.append(f"SLA table row {r} does not match service_plans.csv")
                if {r[0] for r in rows} != set(plans):
                    file_problems.append("SLA table must list all 6 plans")
            if header == ["plan_id", "name", "speed_mbps", "monthly_price_inr", "sla_hours"]:
                for r in rows:
                    p = plans.get(r[0])
                    if not p or (r[1], int(r[2]), int(r[3]), int(r[4])) != (
                            p["name"], int(p["speed_mbps"]), int(p["monthly_price"]), int(p["sla_hours"])):
                        file_problems.append(f"plans table row {r} does not match service_plans.csv")
                if {r[0] for r in rows} != set(plans):
                    file_problems.append("plans table must list all 6 plans")

        problems += [f"{fname}: {p}" for p in file_problems]
        summary.add_row(fname, doc_id, str(len(rules)), f"{min(words, default=0)}-{max(words, default=0)}",
                        str(n_thr), "[green]OK[/green]" if not file_problems else f"[red]{len(file_problems)} problem(s)[/red]")
    console.print(summary)

    # 3b) thresholds: KB tables vs thresholds.json, both directions
    t = Table(title="Policy thresholds: knowledge base vs data/seed/thresholds.json")
    for col in ("key", "KB value", "data value", "match"):
        t.add_column(col)
    for key in sorted(set(thresholds) | set(kb_thresholds)):
        kb_v, data_v = kb_thresholds.get(key), thresholds.get(key)
        good = kb_v is not None and data_v is not None and str(data_v) == kb_v
        if not good:
            problems.append(f"threshold {key}: KB={kb_v!r} vs data={data_v!r}")
        t.add_row(key, str(kb_v), str(data_v), "[green]yes[/green]" if good else "[red]NO[/red]")
    console.print(t)

    console.print(f"Total rules: {len(all_rule_ids)}   |   unique rule IDs: {len(set(all_rule_ids))}")
    if problems:
        console.print("[bold red]Problems:[/bold red]")
        for p in problems:
            console.print(f"  [red]-[/red] {p}")
        return 1
    console.print("[bold green]Step 8 complete: knowledge base is valid and matches the data.[/bold green]")
    return 0


if __name__ == "__main__":
    sys.exit(main())

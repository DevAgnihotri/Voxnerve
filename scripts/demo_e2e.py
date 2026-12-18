"""Step 22 demo - the whole system, end to end.   Run:  python scripts/demo_e2e.py     (add --llm to use real LLMs)
Works on a COPY of the database and a temporary checkpoint file, so your real data is untouched.
  Part 1: C1042 full live trace -> PENDING approval -> you "approve" -> execution
  Part 2: a failing draft: the Evaluator sends it back (loop), then it passes. And a draft that never gets fixed -> human takes over
  Part 3: all 10 planted customers take the right path
Exit code 0 = everything as expected.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

from agents.graph import VoxGraph, build_agents      # noqa: E402
from agents.resolution_agent import ResolutionAgent  # noqa: E402
from backend import approvals as appr                # noqa: E402
from backend.db.session import db_path               # noqa: E402
from rag.hybrid_retriever import StaleIndex          # noqa: E402

console = Console()
USE_LLM = "--llm" in sys.argv
C1042 = "This is unacceptable! Third outage in one week and nobody cares. Give me my money back. C1042"
ARROWS = {"understanding": 1, "supervisor": 2, "investigation": 3, "resolution": 4, "evaluator": 5, "approval": 6, "execution": 7, "finish": 7}


class FlakyResolution(ResolutionAgent):
    """TEST DOUBLE: the first `bad_times` drafts are deliberately wrong (double amount + a promise), later ones are right."""

    def __init__(self, bad_times: int) -> None:
        super().__init__(use_llm=False)
        self.bad_times, self.calls = bad_times, 0

    def run(self, analysis, evidence, feedback=None, plan=None):
        d = super().run(analysis, evidence, feedback, plan)
        self.calls += 1
        if self.calls <= self.bad_times and d["amount_inr"]:
            d = {**d, "amount_inr": d["amount_inr"] * 2, "customer_reply": f"Your refund of Rs {d['amount_inr'] * 2} is approved and will definitely be credited tomorrow."}
        return d


def show_trace(st: dict) -> None:
    for i, e in enumerate(st["trace"], start=1):
        console.print(f"[bold][{i}][/bold] {e['agent'].capitalize():<14} -> {e['summary']}  [dim]({e['ms']:.0f} ms)[/dim]")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="voxnerve_e2e_"))
    db = tmp / "demo.db"
    shutil.copy(db_path(), db)
    checks: list[tuple[str, bool]] = []
    try:
        vg = VoxGraph(build_agents(use_llm=USE_LLM, db_path=db, outbox_dir=tmp / "outbox"), checkpoint_path=tmp / "ck.sqlite", db_path=db)
        vg.agents.investigation.retriever
    except (FileNotFoundError, StaleIndex) as exc:
        console.print(f"[red]{exc}[/red]")
        return 1

    # ---------------- Part 1 ----------------
    console.rule("[bold]Part 1: C1042, live trace")
    st = vg.run(C1042)
    show_trace(st)
    console.print(f"[bold]Graph is PAUSED[/bold] (waiting: {st['next']}). Status = {st['status']}. The state is saved in SQLite, you could restart Python now.\n")
    checks += [("C1042 pauses for approval", st["paused"] and st["status"] == "awaiting_approval"),
               ("pending refund exists but is NOT paid yet", vg.agents.actions.billing.conn.execute("SELECT status FROM refunds WHERE refund_id=?", [st["refund_id"]]).fetchone()[0] == "pending_approval")]
    console.print("[bold]You are the human now.[/bold] Approving as reviewer 'priya' ...")
    st = vg.decide(st["run_id"], "priya", "reviewer", "approved")
    console.print(f"[bold][7][/bold] Executed: refund {st['refund_id']} OK | CRM OK | Email OK | Ticket {st['ticket_id']} closed OK   -> status = {st['status']}\n")
    checks.append(("after approval: executed", st["status"] == "executed" and st["execution"]["refund"]["status"] == "executed"))
    same = vg.run(C1042, run_id=st["run_id"])
    checks.append(("submitting the same run_id again does not start a second run", same["status"] == "executed"))

    # ---------------- Part 2 ----------------
    console.rule("[bold]Part 2: failing draft and the loop guard")
    vg2 = VoxGraph(build_agents(use_llm=False, db_path=db, outbox_dir=tmp / "outbox2", resolution=FlakyResolution(bad_times=1)), checkpoint_path=tmp / "ck2.sqlite", db_path=db)
    st2 = vg2.run(C1042.replace("C1042", "C1046 premium customer"))
    for e in st2["trace"]:
        if e["agent"] in ("resolution", "evaluator"):
            console.print(f"  {e['agent']:<11} {e['summary'][:150]}")
    checks.append(("bad first draft -> Evaluator FAIL -> loop -> second draft PASS", st2["loop_count"] == 1 and st2["verdict"]["verdict"] == "pass" and st2["paused"]))
    vg3 = VoxGraph(build_agents(use_llm=False, db_path=db, outbox_dir=tmp / "outbox3", resolution=FlakyResolution(bad_times=99)), checkpoint_path=tmp / "ck3.sqlite", db_path=db, max_loops=2)
    st3 = vg3.run(C1042)
    console.print(f"  never-fixed draft: loops used = {st3['loop_count']}, final status = [bold]{st3['status']}[/bold] (max_loops=2)\n")
    checks.append(("draft that is never fixed -> human takes over after the loop limit", st3["status"] == "handed_to_human" and st3["loop_count"] == 3))
    for g in (vg2, vg3):
        g.close()

    # ---------------- Part 3 ----------------
    console.rule("[bold]Part 3: 10 planted scenarios")
    db3 = tmp / "fresh.db"                       # a CLEAN copy: Parts 1-2 left open tickets behind, and a second message about an open ticket is (correctly) a duplicate
    shutil.copy(db_path(), db3)
    scen = {m["customer_id"]: m for m in json.loads((ROOT / "data/seed/scenarios.json").read_text(encoding="utf-8"))}
    want = {"C1042": "awaiting_approval", "C1043": "auto_resolved", "C1044": "auto_resolved", "C1045": "handed_to_human", "C1046": "awaiting_approval",
            "C1047": "auto_resolved", "C1048": "awaiting_approval", "C1049": "awaiting_approval", "C1050": "awaiting_approval", "C1051": "auto_resolved"}
    t = Table(title="10 scenarios", show_lines=True)
    for col in ("Cust", "Route", "Decision", "Rs", "Evaluator", "Status", "Expected status", "OK"):
        t.add_column(col, overflow="fold")
    vg4 = VoxGraph(build_agents(use_llm=USE_LLM, db_path=db3, outbox_dir=tmp / "outbox4"), checkpoint_path=tmp / "ck4.sqlite", db_path=db3)
    allok, runs = True, {}
    for cid, m in scen.items():
        s4 = vg4.run(m["sample_message"], run_id=f"scn-{cid}")
        runs[cid] = s4
        d, x = s4["draft"], m["expected"]
        ok = (d["decision"], d["amount_inr"], d["needs_human"]) == (x["action"], x["refund_or_adjust_amount_inr"], x["needs_human"]) and s4["status"] == want[cid]
        allok &= ok
        t.add_row(cid, s4["plan"]["route"], d["decision"], str(d["amount_inr"] or "-"), f"{s4['verdict']['verdict']} {s4['verdict']['score']}", s4["status"], want[cid], "[green]yes[/]" if ok else "[red]NO[/]")
    console.print(t)
    checks.append(("all 10 scenarios: right decision AND right path", allok))
    # approval rules, live
    try:
        vg4.decide("scn-C1049", "priya", "reviewer", "approved")
        got = "approved?!"
    except appr.ApprovalError as exc:
        got = exc.code
    checks.append(("C1049 (Rs 2000): normal reviewer is refused", got == "SENIOR_REQUIRED"))
    s5 = vg4.decide("scn-C1049", "meera", "senior", "approved")
    checks.append(("C1049: senior approves -> executed", s5["status"] == "executed"))
    s6 = vg4.decide("scn-C1048", "priya", "reviewer", "rejected")
    checks.append(("C1048: reviewer rejects -> customer told, ticket closed, no money", s6["status"] == "rejected"))
    vg4.close()

    ct = Table(title="Checks")
    ct.add_column("Check"); ct.add_column("")
    for name, passed in checks:
        ct.add_row(name, "[green]PASS[/]" if passed else "[red]FAIL[/]")
    console.print(ct)
    bad = [c for c in checks if not c[1]]
    console.print("[bold green]Step 22 complete.[/]" if not bad else f"[bold red]{len(bad)} check(s) failed.[/]")
    shutil.rmtree(tmp, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

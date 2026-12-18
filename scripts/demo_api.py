"""Step 23 demo - the whole API flow WITHOUT starting a server (FastAPI's TestClient calls the app directly):
   submit -> run -> pending approval -> approve -> execute -> trace + cost summary.   Plus memory, double-submit, priority inbox, errors.
Run:  python scripts/demo_api.py              (no LLM keys needed)
      python scripts/demo_api.py --llm        (uses your real LLMs from .env)
      python scripts/demo_api.py --fake-llm   (goes through the real LLM provider code but with a pretend model, to show the cost tracker)
Works on a COPY of the database. Exit code 0 = all checks passed.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FAKE = "--fake-llm" in sys.argv
if FAKE:                                                    # a pretend LLM: real provider code (cache, limiter, log), fake network call
    for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "XAI_API_KEY"):
        os.environ[k] = "fake-key-for-demo"
    from llm import provider                                # noqa: E402

    def fake_call(model, messages, tools, response_format, temperature, max_tokens, timeout, api_key):
        system, user = messages[0]["content"], messages[-1]["content"]
        if "customer-facing reply" in system:
            amt = re.search(r"'amount_inr': (\d+)", user)
            n = re.search(r"'outages_found': (\d+)", user)
            text = (f"I am sorry for the trouble. We found {n.group(1) if n else 'several'} outages and prepared a refund request of Rs {amt.group(1)} for approval. We will update you after the review."
                    if amt else "I am sorry for the trouble. We are looking into it and will update you soon.")
            out = {"customer_reply": text}
        elif "review a customer-care reply" in system:
            out = {"score": 5, "problem": ""}
        else:
            out = {"route": "full", "reason": "fake"}
        return {"text": json.dumps(out), "tool_calls": [], "prompt_tokens": len(system + user) // 4, "completion_tokens": 60}
    provider._call_model = fake_call
    provider._get_cache = lambda s: type("NoCache", (), {"get": lambda self, k: None, "set": lambda self, k, v: None})()

from fastapi.testclient import TestClient   # noqa: E402
from rich.console import Console            # noqa: E402
from rich.table import Table                # noqa: E402

from backend.api import Service, create_app              # noqa: E402
from backend.db.session import db_path                   # noqa: E402
from observability.cost import one_line                  # noqa: E402

console = Console()
C1042 = "This is unacceptable! Third outage in one week and nobody cares. Give me my money back. C1042"


def tree(node: dict, depth: int = 0) -> None:
    extra = f" | {node['model']} {node['tokens_in']} in/{node['tokens_out']} out" if "model" in node else ""
    console.print("  " * depth + ("`- " if depth else "") + f"{node['name']}  {node['ms']} ms{extra}")
    for c in node.get("children", []):
        tree(c, depth + 1)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="voxnerve_api_"))
    db = tmp / "demo.db"
    shutil.copy(db_path(), db)
    use_llm = ("--llm" in sys.argv) or FAKE
    svc = Service(db_path=db, checkpoint_path=tmp / "ck.sqlite", outbox_dir=tmp / "outbox", use_llm=use_llm)
    try:
        svc.agents.investigation.retriever
    except Exception as exc:                                # noqa: BLE001
        console.print(f"[red]{exc}[/red]"); return 1
    checks: list[tuple[str, bool]] = []
    with TestClient(create_app(svc)) as c:
        assert c.get("/health").json()["ok"]
        # 1) submit
        r = c.post("/tickets/submit", json={"message": C1042, "session_id": "s1", "request_id": "demo-c1042-001"})
        run_id = r.json()["run_id"]
        console.print(f"[bold]POST /tickets/submit[/bold] -> {r.status_code} {r.json()}")
        checks.append(("submit returns 202 and a run id", r.status_code == 202))
        run = c.get(f"/runs/{run_id}").json()
        console.print(f"[bold]GET /runs/{run_id}[/bold] -> status = {run['status']}, decision = {run['decision']} Rs {run['amount_inr']}, evaluator = {run['evaluator']}")
        checks.append(("run is waiting for approval", run["status"] == "awaiting_approval"))
        # 2) double submit
        r2 = c.post("/tickets/submit", json={"message": C1042, "request_id": "demo-c1042-001"})
        checks.append(("same request_id again -> no second run", r2.json()["status"] == "already_submitted"))
        # 3) pending list and approve
        pend = c.get("/approvals", params={"status": "pending"}).json()
        console.print(f"[bold]GET /approvals?status=pending[/bold] -> {len(pend)} pending: {[(p['approval_id'], p['proposed_action']['kind'], p['proposed_action']['amount_inr']) for p in pend]}")
        checks.append(("one pending approval", len(pend) == 1))
        bad = c.post(f"/approvals/{pend[0]['approval_id']}/decision", json={"decision": "approved", "reviewer": "x", "role": "reviewer"})
        checks.append(("reviewer name too short -> 422 (schema check)", bad.status_code == 422))
        ok = c.post(f"/approvals/{pend[0]['approval_id']}/decision", json={"decision": "approved", "reviewer": "priya", "role": "reviewer"})
        console.print(f"[bold]POST /approvals/{pend[0]['approval_id']}/decision[/bold] -> {ok.status_code} status = {ok.json()['status']}")
        checks.append(("approve -> executed", ok.status_code == 200 and ok.json()["status"] == "executed"))
        again = c.post(f"/approvals/{pend[0]['approval_id']}/decision", json={"decision": "approved", "reviewer": "priya", "role": "reviewer"})
        checks.append(("deciding twice -> 409", again.status_code == 409))
        # 4) trace + cost
        run = c.get(f"/runs/{run_id}").json()
        console.print("\n[bold]Trace (span tree)[/bold]")
        tree(run["spans"])
        console.print(f"\n[bold]Cost summary:[/bold] {run['cost_line']}")
        for role, v in run["cost"]["per_role"].items():
            console.print(f"   {role:<14} {v['calls']} call(s), {v['tokens_in']} in / {v['tokens_out']} out, {v['latency_s']} s, models {v['models']}")
        checks.append(("trace has the 7 steps", [e["agent"] for e in run["trace"]][:3] == ["understanding", "supervisor", "investigation"] and run["trace"][-1]["agent"] == "execution"))
        # 5) senior rule over the API + memory
        c.post("/tickets/submit", json={"message": "Our office internet failed five times this week. We want a refund. C1049", "request_id": "demo-c1049-001"})
        p49 = c.get("/approvals", params={"status": "pending"}).json()[0]
        forbid = c.post(f"/approvals/{p49['approval_id']}/decision", json={"decision": "approved", "reviewer": "priya", "role": "reviewer"})
        console.print(f"C1049 (Rs 2000) approved by a normal reviewer -> HTTP {forbid.status_code} {forbid.json()['detail']['code']}")
        checks.append(("Rs 2000 by a normal reviewer -> 403", forbid.status_code == 403))
        facts = svc.memory.persistent.recall("C1042", "refund", 5)
        console.print(f"Persistent memory for C1042: {[f['fact'][:70] for f in facts]}")
        checks.append(("memory saved a fact after the passed run", len(facts) >= 1))
        conv = svc.memory.conversation.get("s1")
        checks.append(("conversation memory has the 2 turns", len(conv["turns"]) == 2))
        # 6) inbox + analytics
        c.post("/tickets/submit", json={"message": "Hi, how can I upgrade to the 300 mbps plan? C1051", "request_id": "demo-c1051-001"})
        c.post("/tickets/submit", json={"message": "This is my sixth complaint. Nobody solves my problem. C1045", "request_id": "demo-c1045-001"})
        box = c.get("/inbox").json()
        t = Table(title="GET /inbox (priority queue: waiting-for-human first, then by priority)")
        for col in ("Run", "Cust", "Status", "Decision", "Priority"):
            t.add_column(col)
        for it in box:
            t.add_row(it["run_id"], it["customer_id"] or "-", it["status"], it["decision"] or "-", str(it["priority"]))
        console.print(t)
        checks.append(("inbox: pending approvals come first", box[0]["status"] == "awaiting_approval"))
        an = c.get("/analytics/summary").json()
        console.print(f"[bold]GET /analytics/summary[/bold] -> {json.dumps({k: an[k] for k in ('runs', 'by_status', 'auto_resolve_rate', 'human_handoff_rate', 'pending_approvals', 'avg_evaluator_score')})}")
        checks.append(("analytics counts 4 runs", an["runs"] == 4))
        # 7) errors
        checks.append(("unknown run -> 404", c.get("/runs/nope").status_code == 404))
        checks.append(("bad customer id -> 422", c.post("/tickets/submit", json={"message": "hello there", "customer_id": "X1"}).status_code == 422))
    ct = Table(title="Checks")
    ct.add_column("Check"); ct.add_column("")
    for name, passed in checks:
        ct.add_row(name, "[green]PASS[/]" if passed else "[red]FAIL[/]")
    console.print(ct)
    bad = [x for x in checks if not x[1]]
    console.print("[bold green]Step 23 complete.[/]" if not bad else f"[bold red]{len(bad)} check(s) failed.[/]")
    shutil.rmtree(tmp, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
